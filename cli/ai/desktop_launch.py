"""Fixed local launch recipe for ChurnGuard with health checks and shutdown."""

import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from filelock import FileLock

from cli.ai.desktop_edits import atomic_write, state_dir
from cli.ai.runner import check_url


def supported(project: Path) -> bool:
    return project.name.casefold() == "churnguard" and all(
        (project / name).is_file() for name in ("main.py", "app/app.py", "src/dashboard/api.py")
    )


def port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def launch(project: Path, action: str) -> dict[str, Any]:
    if not supported(project):
        raise ValueError("The built-in launcher currently supports ChurnGuard.")
    key = hashlib.sha256(str(project).encode()).hexdigest()[:20]
    directory = state_dir() / f"launch-{key}"
    directory.mkdir(mode=0o700, exist_ok=True)
    status = directory / "status.json"
    stop = directory / "stop"
    with FileLock(str(directory / "request.lock"), timeout=2):
        if status.exists() and time.time() - status.stat().st_mtime > 45:
            status.unlink()
        if action == "stop":
            if not status.exists():
                return {"ok": True, "text": "ChurnGuard is already stopped."}
            stop.touch()
        elif not status.exists():
            stop.unlink(missing_ok=True)
            python = project / "venv/bin/python"
            if not python.is_file():
                python = project / ".venv/bin/python"
            if not python.is_file():
                raise ValueError("ChurnGuard needs its existing venv or .venv to start.")
            atomic_write(status, b'{"state":"starting"}')
            try:
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "cli.ai.desktop_launch",
                        str(project),
                        str(directory),
                        str(python),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError:
                status.unlink(missing_ok=True)
                raise

    def interrupted(signum: int, frame: Any) -> None:
        stop.touch()
        raise ValueError("ChurnGuard launch was cancelled.")

    previous = signal.signal(signal.SIGTERM, interrupted)
    try:
        return wait_for_services(status, stop, action)
    finally:
        signal.signal(signal.SIGTERM, previous)


def wait_for_services(status: Path, stop: Path, action: str) -> dict[str, Any]:
    for _ in range(90):
        if not status.exists():
            return {
                "ok": action == "stop",
                "text": "ChurnGuard stopped."
                if action == "stop"
                else "ChurnGuard could not start. Check its local dependencies and model files.",
            }
        try:
            current = json.loads(status.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        if action == "start" and current["state"] == "ready":
            if all(check_url(url)["responding"] for url in current["checks"]):
                return {
                    "ok": True,
                    "text": f"ChurnGuard is ready.\nAPI health: {current['checks'][0]}\nDashboard: {current['dashboard']}",
                    "url": current["dashboard"],
                }
            stop.touch()
            return {
                "ok": False,
                "text": "A ChurnGuard service stopped responding. Use Start ChurnGuard again after it stops.",
            }
        time.sleep(0.35)
    stop.touch()
    return {"ok": False, "text": "ChurnGuard timed out. Flunky requested a shutdown."}


def supervise(project: Path, directory: Path, python: str) -> None:
    status = directory / "status.json"
    stop = directory / "stop"
    children: list[subprocess.Popen[bytes]] = []
    api, dashboard = port(), port()
    while dashboard == api:
        dashboard = port()
    endpoint = f"http://127.0.0.1:{api}"
    ui = f"http://127.0.0.1:{dashboard}"
    env = {
        "PATH": os.defpath,
        "HOME": str(Path.home()),
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "BASE_URL": endpoint,
        "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
    }
    commands = [
        ["uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(api)],
        [
            "streamlit",
            "run",
            "app/app.py",
            "--server.address",
            "127.0.0.1",
            "--server.port",
            str(dashboard),
            "--server.headless",
            "true",
            "--server.fileWatcherType",
            "none",
        ],
    ]
    checks = [endpoint + "/health", ui + "/_stcore/health"]
    try:
        for command in commands:
            children.append(
                subprocess.Popen(
                    [python, "-m", *command],
                    cwd=project,
                    env=env,
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        for _ in range(75):
            if stop.exists() or any(child.poll() is not None for child in children):
                return
            if all(check_url(url)["responding"] for url in checks):
                atomic_write(
                    status,
                    json.dumps({"state": "ready", "checks": checks, "dashboard": ui}).encode(),
                )
                while not stop.exists() and all(child.poll() is None for child in children):
                    status.touch(exist_ok=True)
                    time.sleep(0.5)
                return
            time.sleep(0.25)
    finally:
        for child in children:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        for child in children:
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        status.unlink(missing_ok=True)
        stop.unlink(missing_ok=True)


if __name__ == "__main__":
    supervise(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
