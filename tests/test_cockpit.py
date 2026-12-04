"""Behavioral tests for the bridge behind Flunky Cockpit."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

from cli import cockpit


def test_inspect_is_read_only_and_returns_real_node_launcher(tmp_path, monkeypatch):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"dev": "echo do not run"}}), encoding="utf-8"
    )
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/" + name)

    def reject(*_args, **_kwargs):
        pytest.fail("Inspect must not spawn a process")

    monkeypatch.setattr(subprocess, "Popen", reject)
    result = cockpit.inspect(tmp_path)
    assert result["stacks"] == ["Node.js"]
    assert result["commands"][0]["display"] == "npm run dev"
    assert "preset" not in result
    assert "do not run" not in json.dumps(result)


def test_churnguard_offers_existing_two_service_preset(tmp_path):
    root = tmp_path / "ChurnGuard"
    for name in ("main.py", "app/app.py", "src/dashboard/api.py", "requirements.txt"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert cockpit.inspect(root)["preset"] == {
        "name": "ChurnGuard API + dashboard",
        "ready": False,
    }


def test_run_rejects_folders_without_a_ready_launcher(tmp_path):
    with pytest.raises(ValueError, match="No ready launch"):
        cockpit.run(tmp_path, "python")


@pytest.mark.skipif(os.name != "posix", reason="Cockpit requires a POSIX process group")
def test_bridge_stops_the_selected_process(tmp_path, monkeypatch):
    tool = tmp_path / "bin"
    tool.mkdir()
    npm = tool / "npm"
    npm.write_text(
        '#!/bin/sh\nprintf "%s\n" "$$" > started\nexec /bin/sleep 30\n',
        encoding="utf-8",
    )
    npm.chmod(0o755)
    monkeypatch.setenv("PATH", str(tool) + os.pathsep + os.environ["PATH"])
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"dev": "fixture"}}), encoding="utf-8"
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "cli.cockpit", "run", str(tmp_path), "--stack", "node"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    flag = tmp_path / "started"
    try:
        for _ in range(100):
            if flag.exists() and flag.stat().st_size:
                break
            if proc.poll() is not None:
                pytest.fail(proc.stderr.read().decode())
            time.sleep(0.05)
        pid = int(flag.read_text(encoding="utf-8"))
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=8) == 130
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=8)
        proc.communicate()


def test_bridge_reports_remote_url_as_invalid():
    result = subprocess.run(
        [sys.executable, "-m", "cli.cockpit", "check", "http://example.com:3000/"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "Use a local HTTP URL" in result.stderr
