"""The committed reference must be identical locally and in GitHub Actions."""

import os
import subprocess
import sys
from pathlib import Path


def test_command_reference_ignores_ci_terminal_settings(tmp_path):
    root = Path(__file__).resolve().parents[1]
    outputs = []
    for index, settings in enumerate(
        (
            {"GITHUB_ACTIONS": "", "FORCE_COLOR": "", "COLUMNS": "120"},
            {
                "GITHUB_ACTIONS": "true",
                "CI": "true",
                "FORCE_COLOR": "1",
                "TERMINAL_WIDTH": "40",
                "COLUMNS": "40",
            },
        )
    ):
        directory = tmp_path / str(index)
        (directory / "docs").mkdir(parents=True)
        subprocess.run(
            [sys.executable, "-m", "scripts.generate_docs"],
            cwd=directory,
            env={**os.environ, **settings, "PYTHONPATH": str(root)},
            check=True,
            capture_output=True,
            timeout=30,
        )
        outputs.append((directory / "docs" / "COMMANDS.md").read_bytes())
    assert outputs[0] == outputs[1]
    assert b"\x1b[" not in outputs[0]
    assert b"## flunky sync" in outputs[0]
