"""Inspect, run, and verify common local projects across operating systems."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import typer
from dotenv.parser import parse_stream

from cli import ui
from cli.ai.runner import check_url, inspect_project
from cli.ui.commands import FlunkyGroup, ReportedExit

app = typer.Typer(cls=FlunkyGroup, help="Inspect, start, and test an existing project.")
NODE_LOCKS = {
    "npm": ("package-lock.json", "npm-shrinkwrap.json"),
    "pnpm": ("pnpm-lock.yaml",),
    "yarn": ("yarn.lock",),
    "bun": ("bun.lock", "bun.lockb"),
}


def local_python(root: Path) -> str | None:
    relative = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    for name in (".venv", "venv"):
        path = root / name / relative
        if path.is_file():
            return str(path)
    return None


def node_manager(root: Path) -> str | None:
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    declared = manifest.get("packageManager")
    if declared is not None:
        match = re.fullmatch(r"(npm|pnpm|yarn|bun)@[^\s]+", str(declared))
        if not match:
            return None
        return match[1]
    found = [
        manager
        for manager, locks in NODE_LOCKS.items()
        if any((root / name).is_file() for name in locks)
    ]
    return found[0] if len(found) == 1 else "npm" if not found else None


def plan(folder: Path) -> dict[str, Any]:
    context = inspect_project(folder)
    root = Path(context["folder"])
    manifests = context["manifests"]
    suggestions: list[dict[str, Any]] = []
    notes = []
    if "package.json" in manifests:
        manager = node_manager(root)
        scripts = manifests["package.json"]["scripts"]
        if not isinstance(scripts, dict):
            raise ValueError("package.json scripts must be an object.")
        if manager is None:
            notes.append(
                "Choose a package manager in package.json or resolve the conflicting lockfiles."
            )
        else:
            available = shutil.which(manager)
            if not available:
                notes.append(f"Install {manager} to run this project's scripts.")
            for action, script in (
                ("start", "dev" if "dev" in scripts else "start"),
                ("test", "test"),
            ):
                if isinstance(scripts.get(script), str) and scripts[script].strip():
                    suggestions.append(
                        {
                            "stack": "node",
                            "action": action,
                            "argv": [available or manager, "run", script],
                            "display": f"{manager} run {script}",
                            "ready": bool(available),
                        }
                    )
    if "Python" in context["stacks"]:
        python = local_python(root)
        if not python:
            notes.append(
                "Create a project-local .venv or venv and install the project's dependencies."
            )
        requirements = root / "requirements.txt"
        dependencies = ""
        if requirements.is_file() and not requirements.is_symlink():
            dependencies = requirements.read_text(encoding="utf-8").lower()
        if "pyproject.toml" in manifests:
            data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
            dependencies += " " + str(data.get("project", {}).get("dependencies", [])).lower()
        if (root / "main.py").is_file() and "fastapi" in dependencies:
            suggestions.append(
                {
                    "stack": "python",
                    "action": "start",
                    "argv": [
                        python or "python",
                        "-m",
                        "uvicorn",
                        "main:app",
                        "--host",
                        "127.0.0.1",
                    ],
                    "display": "python -m uvicorn main:app --host 127.0.0.1",
                    "ready": bool(python),
                }
            )
        if (root / "tests").is_dir() or any(root.glob("test_*.py")):
            suggestions.append(
                {
                    "stack": "python",
                    "action": "test",
                    "argv": [python or "python", "-m", "pytest"],
                    "display": "python -m pytest",
                    "ready": bool(python),
                }
            )
    if not context["stacks"]:
        notes.append(
            "No supported root manifest found. Select the folder containing package.json, pyproject.toml, or requirements.txt."
        )
    if (root / ".env.example").is_file() and not (root / ".env").exists():
        notes.append("This repo has .env.example. Check the README for local configuration.")
    if not suggestions and context["stacks"]:
        notes.append(
            "No supported start or test entry point was detected. Check the project's README."
        )
    return {
        "folder": str(root),
        "stacks": context["stacks"],
        "commands": suggestions,
        "notes": notes,
    }


@app.command("inspect")
def inspect_command(folder: Path = typer.Argument(Path("."))) -> None:
    """Show project stacks, likely commands, and missing setup without running anything."""
    try:
        result = plan(folder)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    lines = [f"Project: {result['folder']}", f"Stack: {', '.join(result['stacks']) or 'Unknown'}"]
    for command in result["commands"]:
        status = "" if command["ready"] else " (setup needed)"
        lines.append(
            f"{command['action'].title()} [{command['stack']}]: {command['display']}{status}"
        )
    lines.extend(result["notes"])
    ui.output(result, "\n".join(lines))


@app.command("brief")
def brief_command(folder: Path = typer.Argument(Path("."))) -> None:
    """Print a brief you can paste into your preferred AI assistant."""
    try:
        result = plan(folder)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    name = Path(result["folder"]).name
    lines = [
        f"# Project brief: {name}",
        f"Detected stack: {', '.join(result['stacks']) or 'unknown'}",
        "",
        "Help me run or debug this project. Read the README and existing scripts first.",
        "Ask about missing settings, then explain what you ran and how you verified it.",
        "",
        "Likely commands:",
    ]
    lines.extend(
        f"- {command['action']} ({command['stack']}): {command['display']}"
        for command in result["commands"]
    )
    if not result["commands"]:
        lines.append("- Check the repo README for its launch and test commands.")
    if result["notes"]:
        lines.extend(["", "Setup notes:", *[f"- {note}" for note in result["notes"]]])
    brief = "\n".join(lines)
    ui.output({"brief": brief}, brief)


@app.command("run")
def run_command(
    action: str = typer.Argument(..., help="start or test"),
    folder: Path = typer.Argument(Path(".")),
    stack: str | None = typer.Option(None, help="Choose node or python when both match."),
    dry_run: bool = typer.Option(False, help="Show the exact command without running it."),
) -> None:
    """Start or test a trusted repository using its own local tools."""
    try:
        if action not in {"start", "test"} or stack not in {None, "node", "python"}:
            raise ValueError("Use start or test, with optional --stack node or --stack python.")
        info = plan(folder)
        matches = [
            c
            for c in info["commands"]
            if c["action"] == action and (stack is None or c["stack"] == stack)
        ]
        if len(matches) != 1:
            raise ValueError(
                "No unique command found. Use project inspect and choose --stack if needed."
            )
        command = matches[0]
        if dry_run:
            ui.output(command, command["display"])
            return
        if ui.state.json:
            raise ValueError(
                "Use --dry-run with --json. Running a project streams its terminal output."
            )
        if not command["ready"]:
            raise ValueError(
                "Set up the local runtime first. Run flunky project inspect for details."
            )
        if not ui.state.yes and (
            not sys.stdin.isatty()
            or not typer.confirm(
                f"Run {command['display']} in this trusted project?", default=False
            )
        ):
            raise ValueError("Run cancelled. Use --yes only for a repository you trust.")
        result = subprocess.run(command["argv"], cwd=info["folder"], check=False)
        if result.returncode:
            raise typer.Exit(result.returncode if result.returncode > 0 else 1)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    except KeyboardInterrupt:
        raise typer.Exit(130) from None


def dotenv_keys(path: Path) -> set[str]:
    """Read assignment names without evaluating or returning values."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file, not a symlink.")
    keys = set()
    with path.open(encoding="utf-8-sig") as stream:
        for binding in parse_stream(stream):
            if binding.error or (
                binding.key is not None and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", binding.key)
            ):
                raise ValueError(
                    f"{path.name}:{binding.original.line}: invalid environment declaration."
                )
            if binding.key is not None and binding.value is not None:
                keys.add(binding.key)
    return keys


@app.command("env")
def env_command(folder: Path = typer.Argument(Path("."))) -> None:
    """Compare .env.example and .env without displaying values or changing files."""
    try:
        if not folder.is_dir():
            raise ValueError("Choose an existing project folder.")
        example = folder / ".env.example"
        if not example.exists() and not example.is_symlink():
            raise ValueError(
                "No .env.example in this folder. Choose a project with an example file."
            )
        env = folder / ".env"
        expected = dotenv_keys(example)
        env_exists = env.exists() or env.is_symlink()
        configured = dotenv_keys(env) if env_exists else set()
    except (UnicodeError, OSError):
        raise typer.BadParameter("Could not read the environment files as UTF-8.") from None
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None

    missing = sorted(expected - configured)
    extra = sorted(configured - expected)
    lines = []
    if not env_exists:
        lines.append("No .env file in this folder.")
    if missing:
        lines.append(f"Missing from .env: {', '.join(missing)}")
    else:
        lines.append("No example keys are missing.")
    if extra:
        lines.append(f"Only in .env: {', '.join(extra)}")
    ui.output({"env_exists": env_exists, "missing": missing, "extra": extra}, "\n".join(lines))
    if missing:
        raise ReportedExit(1)


@app.command("check")
def check_command(url: str) -> None:
    """Check if a local HTTP endpoint responds."""
    try:
        result = check_url(url)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    ui.output(
        result,
        "Local endpoint is responding."
        if result["responding"]
        else "Local endpoint failed the check.",
    )
    if not result["responding"]:
        raise typer.Exit(1)
