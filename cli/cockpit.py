"""Local process bridge for Flunky Cockpit. No shell interpolation."""

import argparse
import json
import signal
import subprocess
import sys
from pathlib import Path
from types import FrameType
from typing import Any

from cli.ai import desktop_launch
from cli.ai.process_control import signal_process
from cli.ai.runner import check_url
from cli.project_workflow import local_python, plan


def inspect(folder: Path) -> dict[str, Any]:
    result = plan(folder)
    root = Path(result["folder"])
    if desktop_launch.supported(root):
        result["preset"] = {
            "name": "ChurnGuard API + dashboard",
            "ready": local_python(root) is not None,
        }
    return result


def run(folder: Path, stack: str) -> int:
    result = plan(folder)
    match = [
        row for row in result["commands"] if row["action"] == "start" and row["stack"] == stack
    ]
    if len(match) != 1 or not match[0]["ready"]:
        raise ValueError("No ready launch command. Inspect the project again for setup details.")
    child: subprocess.Popen[bytes] | None = None
    interrupted = False

    def stop(_number: int, _frame: FrameType | None) -> None:
        nonlocal interrupted
        interrupted = True
        if child is not None:
            signal_process(child)

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        child = subprocess.Popen(
            match[0]["argv"], cwd=result["folder"], stdin=subprocess.DEVNULL, start_new_session=True
        )
        if interrupted:
            signal_process(child)
        while not interrupted:
            try:
                code = child.wait(timeout=0.2)
                return 130 if interrupted else max(1, code) if code else 0
            except subprocess.TimeoutExpired:
                continue
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        return 130
    finally:
        if child is not None:
            # A script's process group may still hold workers after its leader exits.
            signal_process(child, force=True)
            child.wait()
        signal.signal(signal.SIGTERM, previous)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("inspect", "run", "check", "preset-start", "preset-stop")
    )
    parser.add_argument("value")
    parser.add_argument("--stack", choices=("node", "python"))
    args = parser.parse_args()
    try:
        if args.action == "check":
            result = check_url(args.value)
        else:
            folder = Path(args.value).expanduser().resolve()
            if args.action == "run":
                if args.stack is None:
                    raise ValueError("Choose a detected Node or Python launcher.")
                raise SystemExit(run(folder, args.stack))
            if args.action == "inspect":
                result = inspect(folder)
            else:
                result = desktop_launch.launch(folder, args.action.removeprefix("preset-"))
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
