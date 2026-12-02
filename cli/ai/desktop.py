"""Private JSON bridge for the macOS voice app. No shell command interpolation."""

import json
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from cli.ai import desktop_edits, desktop_history, desktop_launch
from cli.ai.process_control import signal_process
from cli.ai.runner import find_codex, inspect_project
from cli.ai.voice import SpeechModel, load_model, transcribe


def scoped_config(folder: str, allow_edits: bool) -> list[str]:
    # CLI config values are TOML. JSON string escaping is compatible with TOML
    # for these keys, with Unicode kept literal for non-ASCII project paths.
    root = json.dumps(folder, ensure_ascii=False)
    access = "write" if allow_edits else "read"
    exclusions = (
        ".env",
        ".env.*",
        "**/.env",
        "**/.env.*",
        ".git",
        ".codex",
        ".agents",
        "**/*.pem",
        "**/*.key",
        "**/.ssh",
        "**/.aws",
    )
    deny = ", ".join(f'{json.dumps(path)} = "deny"' for path in exclusions)
    permissions = (
        '{ filesystem = { ":root" = "deny", ":minimal" = "read", '
        f'{root} = {{ "." = "{access}", {deny} }} }}, network = {{ enabled = false }} }}'
    )
    return [
        'default_permissions="flunky-project"',
        f"permissions.flunky-project={permissions}",
        'web_search="disabled"',
        "mcp_servers={}",
        "hooks={}",
        'shell_environment_policy.inherit="core"',
    ]


def execute(request: dict[str, Any]) -> dict[str, Any]:
    action = request.get("action")
    if action == "transcribe":
        language = request.get("language") if request.get("language") in {"en", "hi"} else None
        vocabulary = request.get("vocabulary", "")[:500]
        args = {"vocabulary": vocabulary} if vocabulary else {}
        text = transcribe(Path(request["audio"]), load_model(SpeechModel.base), language, **args)
        return {"ok": True, "text": text}
    if action == "history":
        return {"ok": True, "text": desktop_history.render_history()}
    if action not in {"run", "apply", "discard", "start", "stop"}:
        raise ValueError("Unknown desktop action.")
    folder = Path(request["folder"]).expanduser().resolve()
    home = Path.home().resolve()
    broad_folders = {home / name for name in ("Desktop", "Documents", "Downloads", "Library")}
    if folder == home or folder in home.parents or folder in broad_folders:
        raise ValueError("Choose the specific project folder, such as Desktop/ChurnGuard.")
    context = inspect_project(folder)
    if not context["stacks"]:
        raise ValueError("Choose a Python or Node.js project folder.")
    if action in {"start", "stop"}:
        service_result = desktop_launch.launch(folder, action)
        desktop_history.record(
            folder, f"{action.title()} services", "Finished" if service_result["ok"] else "Failed"
        )
        return service_result
    if action in {"apply", "discard"}:
        try:
            files = desktop_edits.finish(folder, request["token"], apply=action == "apply")
        except (OSError, ValueError):
            desktop_history.record(folder, action.title(), "Failed")
            raise
        desktop_history.record(
            folder, action.title(), "Approved" if action == "apply" else "Discarded", files
        )
        return {
            "ok": True,
            "text": f"Applied changes to {', '.join(files)}." if files else "Preview discarded.",
        }
    goal = request["goal"]
    if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 4000:
        raise ValueError("Use a request between 1 and 4000 characters.")
    proposal = request.get("access") == "preview"
    executable = find_codex(request["codex"])
    overrides = scoped_config(context["folder"], False)
    with tempfile.TemporaryDirectory(prefix="flunky-agent-") as directory:
        result = Path(directory) / "result.txt"
        output_options = []
        prompt = (
            "You are Flunky, a voice assistant for one selected local project. "
            "Follow only the approved request below. Keep all work in this folder. "
            "The environment is read-only with command network disabled. If blocked, say why. "
            "Never print credentials. Finish with a concise plain-language summary.\n"
            f"Approved request: {goal}\n"
        )
        if proposal:
            schema = Path(directory) / "schema.json"
            schema.write_text(json.dumps(desktop_edits.EDIT_SCHEMA), encoding="utf-8")
            output_options = ["--output-schema", str(schema)]
            prompt += (
                "Return a proposed edit preview. Include the exact complete current UTF-8 contents "
                "as before and complete replacement as after for each file. Use relative paths. "
                "Only propose existing source or text files under 32 KB and no more than six. "
                "Return an empty changes list with a reason when that is not possible."
            )
        desktop_history.record(folder, "Edit preview" if proposal else "Read-only request", "Sent")
        process = subprocess.Popen(
            [
                executable,
                "--no-daemon",
                "--ask-for-approval",
                "never",
                "exec",
                "--ignore-user-config",
                "--disable",
                "apps",
                "--disable",
                "plugins",
                "--disable",
                "hooks",
                "--disable",
                "browser_use",
                "--disable",
                "browser_use_external",
                "--disable",
                "in_app_browser",
                *[arg for value in overrides for arg in ("-c", value)],
                "--skip-git-repo-check",
                "--ephemeral",
                "--color",
                "never",
                "--cd",
                context["folder"],
                *output_options,
                "--output-last-message",
                str(result),
                "-",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            start_new_session=True,
        )

        def stop(signum: int, frame: Any) -> None:
            signal_process(process)
            raise InterruptedError("Task cancelled. Existing edits are not undone.")

        previous = signal.signal(signal.SIGTERM, stop)
        try:
            process.communicate(prompt, timeout=600)
        except (subprocess.TimeoutExpired, InterruptedError, KeyboardInterrupt):
            signal_process(process)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                signal_process(process, force=True)
                process.wait()
            raise ValueError("Task stopped or timed out. Existing edits are not undone.") from None
        finally:
            signal.signal(signal.SIGTERM, previous)
        text = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if process.returncode or not text:
            desktop_history.record(folder, "Codex request", "Failed")
            raise ValueError(
                "Codex could not finish. Check Codex sign-in and account limits, then retry."
            )
        if proposal:
            response = desktop_edits.preview(folder, text, request["token"])
            desktop_history.record(
                folder, "Edit preview", "Ready" if "preview" in response else "No edits"
            )
            return response
        desktop_history.record(folder, "Read-only request", "Finished")
        return {"ok": True, "text": text}


def main() -> None:
    try:
        request = json.loads(sys.stdin.read(32_000))
        result = execute(request)
    except Exception as exc:
        result = {"ok": False, "text": str(exc)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
