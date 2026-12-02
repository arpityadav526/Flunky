"""Review text replacements before changing files in the selected project."""

import difflib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Any

from filelock import FileLock

from cli import config

MAX_FILE_BYTES = 32_000
MAX_FILES = 6
TICKET_LIFETIME = 1800
EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "before": {"type": "string"},
                    "after": {"type": "string"},
                },
                "required": ["path", "before", "after"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "changes"],
    "additionalProperties": False,
}
TEXT_SUFFIXES = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".json",
    ".toml",
    ".md",
    ".txt",
    ".css",
    ".html",
}


def state_dir() -> Path:
    path = config.CONFIG_DIR / "desktop"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def atomic_write(path: Path, content: bytes, mode: int = 0o600) -> None:
    fd, name = tempfile.mkstemp(prefix=".flunky-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content)
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def checked_changes(project: Path, changes: Any) -> list[tuple[Path, bytes, bytes, int]]:
    if not isinstance(changes, list) or len(changes) > MAX_FILES:
        raise ValueError(f"Preview supports up to {MAX_FILES} text files per request.")
    checked = []
    seen = set()
    for change in changes:
        name = change["path"]
        relative = Path(name)
        if (
            not relative.parts
            or bool(relative.anchor)
            or any(character in name for character in ("\\", ":"))
            or any(
                part.startswith(".") or part.casefold() in {"venv", "node_modules"}
                for part in relative.parts
            )
            or relative.suffix.lower() not in TEXT_SUFFIXES
        ):
            raise ValueError(f"Unsupported file in edit preview: {name}")
        path = project / relative
        if not path.is_relative_to(project) or path.resolve() != path or path in seen:
            raise ValueError(f"Preview rejected a linked or repeated path: {name}")
        seen.add(path)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES or info.st_nlink != 1:
            raise ValueError(f"Preview requires a small, regular text file: {name}")
        before = change["before"].encode("utf-8")
        after = change["after"].encode("utf-8")
        if len(before) > MAX_FILE_BYTES or len(after) > MAX_FILE_BYTES or b"\0" in before + after:
            raise ValueError(f"Preview exceeds the text file limit: {name}")
        if path.read_bytes() != before:
            raise ValueError(
                f"{name} changed or the proposal did not match. Request a new preview."
            )
        if before != after:
            checked.append((path, before, after, stat.S_IMODE(info.st_mode)))
    return checked


def preview(project: Path, answer: str, token: str) -> dict[str, Any]:
    response = json.loads(answer)
    changes = response["changes"]
    checked = checked_changes(project, changes)
    summary = response["summary"]
    if not checked:
        return {"ok": True, "text": summary}
    diff: list[str] = []
    for path, before, after, _ in checked:
        name = str(path.relative_to(project))
        lines = difflib.unified_diff(
            before.decode().splitlines(keepends=True),
            after.decode().splitlines(keepends=True),
            f"before/{name}",
            f"after/{name}",
        )
        diff.extend(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
            for line in lines
        )
    cutoff = time.time() - TICKET_LIFETIME
    for previous in state_dir().glob("preview-*.json"):
        try:
            if previous.stat().st_mtime < cutoff:
                previous.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    atomic_write(ticket(token), json.dumps({"folder": str(project), "changes": changes}).encode())
    return {"ok": True, "text": f"{summary}\n\n{''.join(diff)}", "preview": token}


def ticket(token: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid preview ID.")
    return state_dir() / f"preview-{token}.json"


def finish(project: Path, token: str, *, apply: bool) -> list[str]:
    path = ticket(token)
    with FileLock(str(state_dir() / "edit.lock"), timeout=3):
        if not path.exists() or time.time() - path.stat().st_mtime > TICKET_LIFETIME:
            path.unlink(missing_ok=True)
            raise ValueError("This preview has expired. Request a new one.")
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["folder"] != str(project):
            raise ValueError("This preview belongs to another project.")
        if not apply:
            path.unlink()
            return []
        checked = checked_changes(project, record["changes"])
        completed = []
        try:
            for target, before, after, mode in checked:
                atomic_write(target, after, mode)
                completed.append((target, before, after, mode))
        except OSError:
            for target, before, after, mode in reversed(completed):
                if target.read_bytes() == after:
                    atomic_write(target, before, mode)
            raise
        path.unlink()
        return [str(target.relative_to(project)) for target, _, _, _ in checked]
