"""Bounded local activity history. Request text and audio are never recorded here."""

import json
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

from cli.ai.desktop_edits import atomic_write, state_dir


def history() -> list[dict[str, str]]:
    path = state_dir() / "history.json"
    if not path.exists():
        return []
    entries: list[dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    return entries


def record(project: Path, action: str, status: str, files: list[str] | None = None) -> None:
    with FileLock(str(state_dir() / "history.lock"), timeout=3):
        entry = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "project": project.name,
            "action": action,
            "status": status,
            "files": ", ".join(files or []),
        }
        atomic_write(state_dir() / "history.json", json.dumps([entry, *history()][:100]).encode())


def render_history() -> str:
    return (
        "\n\n".join(
            f"{entry['time']}  ·  {entry['project']}\n"
            + f"{entry['action']}  ·  {entry['status']}"
            + (f"\n{entry['files']}" if entry["files"] else "")
            for entry in history()
        )
        or "No activity yet."
    )
