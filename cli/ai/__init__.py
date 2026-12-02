"""Experimental project-launch assistant; no Flunky account or backend required."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import typer
from filelock import FileLock, Timeout

from cli import ui
from cli.ai import runner
from cli.ui.commands import FlunkyGroup

app = typer.Typer(
    cls=FlunkyGroup,
    help="Experimental assistant: get a local project running.",
    invoke_without_command=True,
)


@app.callback()
def assistant(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        ui.output(
            {"available": True}, "Try `flunky ai inspect FOLDER` or `flunky ai start FOLDER`."
        )


@app.command("inspect")
def inspect_command(folder: Path = typer.Argument(Path("."))) -> None:
    """Inspect project type locally without running code or contacting AI."""
    try:
        context = runner.inspect_project(folder)
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    ui.output(context, json.dumps(context, indent=2))


@app.command()
def start(
    folder: Path = typer.Argument(Path(".")),
    goal: str = typer.Option("Get this project running locally.", "--goal"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without contacting Codex."),
    codex: str = typer.Option("codex", "--codex", help="Codex executable name or path."),
) -> None:
    """Open Codex in this project with setup instructions and normal approval prompts."""
    try:
        context = runner.inspect_project(folder)
        if not context["stacks"]:
            raise ValueError(
                "First version supports folders with package.json, pyproject.toml, or requirements.txt."
            )
        if not goal.strip() or len(goal) > 4000:
            raise ValueError("Use a goal between 1 and 4000 characters.")
        prompt = runner.build_prompt(context, goal)
        if dry_run:
            ui.output({"project": context, "prompt": prompt}, prompt)
            return
        if ui.state.json or not sys.stdin.isatty() or not sys.stdout.isatty():
            raise ValueError(
                "Start needs an interactive terminal. Use --dry-run to preview in scripts."
            )
        executable = runner.find_codex(codex)
        root = Path(context["folder"])
        path = runner.record_path(root)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with FileLock(str(path.with_suffix(".lock")), timeout=0):
            record = {
                "folder": str(root),
                "started_at": datetime.now(timezone.utc).isoformat(),
                "status": "in_progress",
                "provider": "codex",
            }
            runner.save_record(root, record)
            ui.get_console().print(
                "Opening Codex. It may edit this project and use your Codex allowance. "
                "Answer its questions there; exit Codex to return to Flunky.",
                markup=False,
            )
            try:
                code = runner.run_codex(executable, root, prompt)
                record["status"] = "session_finished" if code == 0 else "failed"
                record["exit_code"] = str(code)
            except KeyboardInterrupt:
                code = 130
                record["status"] = "cancelled"
            except OSError:
                record["status"] = "failed"
                raise
            finally:
                record["finished_at"] = datetime.now(timezone.utc).isoformat()
                runner.save_record(root, record)
            ui.output(
                record,
                "Session ended. This does not confirm the app is running. "
                "Use `flunky ai check http://127.0.0.1:PORT` while the app is running.",
            )
            if code:
                raise typer.Exit(130 if code == 130 else 1)
    except Timeout:
        raise typer.BadParameter(
            "A Flunky assistant session is already using this folder."
        ) from None
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def status(folder: Path = typer.Argument(Path("."))) -> None:
    """Read the latest local session record (not a live process or app health check)."""
    try:
        path = runner.record_path(folder.expanduser())
        if not path.exists():
            ui.output({"status": "no_session"}, "No saved session for this folder.")
            return
        record = json.loads(path.read_text(encoding="utf-8"))
        ui.output(record, json.dumps(record, indent=2))
    except (ValueError, OSError) as exc:
        raise typer.BadParameter("Could not read the session record.") from exc


@app.command("check")
def check_command(url: str) -> None:
    """Check a local HTTP endpoint; this does not prove app identity or correctness."""
    try:
        result = runner.check_url(url)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    ui.output(
        result,
        (
            "Local endpoint is responding."
            if result["responding"]
            else "Local endpoint is not healthy or reachable."
        ),
    )
    if not result["responding"]:
        raise typer.Exit(1)


# Optional voice libraries load only when a speech command runs.
from cli.ai.voice import devices_command, setup_command, voice_command  # noqa: E402

app.command("voice")(voice_command)
app.command("voice-setup")(setup_command)
app.command("voice-devices")(devices_command)
