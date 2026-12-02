"""Desktop bridge contracts without spending model credits or starting an agent."""

import json
import signal
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from cli import config
from cli.ai import desktop


def test_transcribe_bridge(monkeypatch):
    monkeypatch.setattr(desktop, "load_model", lambda _: "model")
    transcribe = Mock(return_value="Run my tests")
    monkeypatch.setattr(desktop, "transcribe", transcribe)
    assert desktop.execute({"action": "transcribe", "audio": "/tmp/test.wav"}) == {
        "ok": True,
        "text": "Run my tests",
    }
    transcribe.assert_called_once_with(Path("/tmp/test.wav"), "model", None)


@pytest.fixture(autouse=True)
def isolate_desktop_state(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")


@pytest.fixture
def task_request(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("fastapi")
    monkeypatch.setattr(desktop, "find_codex", lambda _: "/tool/codex")
    return {
        "action": "run",
        "folder": str(tmp_path),
        "goal": "Run tests; $(do not execute shell)",
        "codex": "codex",
    }


def test_background_execution_uses_sandbox_and_stdin(task_request, monkeypatch):
    seen = {}

    def launch(args, **kwargs):
        seen.update(args=args, kwargs=kwargs)
        result = Path(args[args.index("--output-last-message") + 1])
        process = Mock(returncode=0)
        process.communicate.side_effect = lambda prompt, timeout: result.write_text("Tests passed.")
        seen["process"] = process
        return process

    monkeypatch.setattr(desktop.subprocess, "Popen", launch)
    assert desktop.execute(task_request) == {"ok": True, "text": "Tests passed."}
    assert 'default_permissions="flunky-project"' in seen["args"]
    profile = next(arg for arg in seen["args"] if arg.startswith("permissions.flunky-project="))
    assert '":root" = "deny"' in profile
    assert '"." = "read"' in profile
    assert '"**/.env" = "deny"' in profile
    assert "network = { enabled = false }" in profile
    assert 'web_search="disabled"' in seen["args"]
    assert "--ignore-user-config" in seen["args"]
    assert "--dangerously-bypass-approvals-and-sandbox" not in seen["args"]
    assert task_request["goal"] not in seen["args"]
    assert task_request["goal"] in seen["process"].communicate.call_args.args[0]
    assert seen["kwargs"]["start_new_session"] is True


@pytest.mark.parametrize("goal", ["", " " * 2, "x" * 4001, None])
def test_reject_invalid_goals(task_request, goal):
    task_request["goal"] = goal
    with pytest.raises(ValueError, match="request between"):
        desktop.execute(task_request)


def test_failed_agent_is_not_success(task_request, monkeypatch):
    monkeypatch.setattr(desktop.subprocess, "Popen", Mock(return_value=Mock(returncode=1)))
    with pytest.raises(ValueError, match="could not finish"):
        desktop.execute(task_request)


def test_timeout_stops_process_group(task_request, monkeypatch):
    process = Mock(pid=123)
    process.communicate.side_effect = subprocess.TimeoutExpired("codex", 600)
    monkeypatch.setattr(desktop.subprocess, "Popen", Mock(return_value=process))
    kill = Mock()
    monkeypatch.setattr(desktop.os, "killpg", kill, raising=False)
    with pytest.raises(ValueError, match="stopped or timed out"):
        desktop.execute(task_request)
    kill.assert_called_with(123, signal.SIGTERM)
    process.wait.assert_called_once_with(timeout=5)


def test_invalid_action_and_json_error(monkeypatch, capsys):
    import io

    with pytest.raises(ValueError, match="Unknown"):
        desktop.execute({"action": "other"})
    monkeypatch.setattr(desktop.sys, "stdin", io.StringIO("not json"))
    desktop.main()
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_preview_does_not_apply_until_approved_and_logs_filenames(task_request):
    folder = Path(task_request["folder"])
    source = folder / "code.py"
    source.write_text("answer = 1\n", encoding="utf-8")
    token = "a" * 32
    response = {
        "summary": "Update answer",
        "changes": [{"path": source.name, "before": "answer = 1\n", "after": "answer = 2\n"}],
    }
    preview = desktop.desktop_edits.preview(folder, json.dumps(response), token)
    assert "-answer = 1" in preview["text"]
    assert "+answer = 2" in preview["text"]
    assert source.read_text() == "answer = 1\n"
    assert desktop.execute({"action": "apply", "folder": str(folder), "token": token})["ok"]
    assert source.read_text() == "answer = 2\n"
    history = desktop.execute({"action": "history"})["text"]
    assert "Approved" in history and "code.py" in history
    assert "answer = 2" not in history
    with pytest.raises(ValueError, match="expired"):
        desktop.execute({"action": "apply", "folder": str(folder), "token": token})


def test_preview_rejects_stale_file_and_discard_leaves_it_alone(task_request):
    folder = Path(task_request["folder"])
    source = folder / "code.py"
    source.write_bytes(b"old\n")
    token = "b" * 32
    desktop.desktop_edits.preview(
        folder,
        json.dumps(
            {
                "summary": "Edit",
                "changes": [{"path": source.name, "before": "old\n", "after": "new\n"}],
            }
        ),
        token,
    )
    source.write_bytes(b"user edit\n")
    with pytest.raises(ValueError, match="changed"):
        desktop.execute({"action": "apply", "folder": str(folder), "token": token})
    desktop.execute({"action": "discard", "folder": str(folder), "token": token})
    assert source.read_bytes() == b"user edit\n"


@pytest.mark.parametrize("name", ["../outside.py", "/tmp/outside.py", ".env", ".git/config.txt"])
def test_preview_rejects_out_of_scope_paths(task_request, name):
    with pytest.raises(ValueError, match="Unsupported file"):
        desktop.desktop_edits.checked_changes(
            Path(task_request["folder"]), [{"path": name, "before": "", "after": "new"}]
        )


def test_desktop_passes_language_and_custom_vocabulary(monkeypatch):
    monkeypatch.setattr(desktop, "load_model", lambda _: "model")
    transcribe = Mock(return_value="ChurnGuard")
    monkeypatch.setattr(desktop, "transcribe", transcribe)
    desktop.execute(
        {
            "action": "transcribe",
            "audio": "/tmp/test.wav",
            "language": "hi",
            "vocabulary": "ChurnGuard",
        }
    )
    transcribe.assert_called_once_with(
        Path("/tmp/test.wav"), "model", "hi", vocabulary="ChurnGuard"
    )


def test_churnguard_supervisor_checks_both_services_and_stops_them(tmp_path, monkeypatch):
    launch = desktop.desktop_launch
    project = tmp_path / "ChurnGuard"
    directory = tmp_path / "runtime"
    directory.mkdir()
    project.mkdir()
    status = directory / "status.json"
    stop = directory / "stop"
    ports = iter([3001, 3002])
    monkeypatch.setattr(launch, "port", lambda: next(ports))
    api = Mock(pid=11)
    dashboard = Mock(pid=12)
    api.poll.return_value = dashboard.poll.return_value = None
    spawn = Mock(side_effect=[api, dashboard])
    monkeypatch.setattr(launch.subprocess, "Popen", spawn)
    check = Mock(return_value={"responding": True})
    monkeypatch.setattr(launch, "check_url", check)
    terminate = Mock()
    monkeypatch.setattr(launch.os, "killpg", terminate, raising=False)

    def stop_after_ready(_seconds):
        assert json.loads(status.read_text())["state"] == "ready"
        stop.touch()

    monkeypatch.setattr(launch.time, "sleep", stop_after_ready)
    launch.supervise(project, directory, "python")
    assert {call.args[0] for call in check.call_args_list} == {
        "http://127.0.0.1:3001/health",
        "http://127.0.0.1:3002/_stcore/health",
    }
    assert "127.0.0.1" in spawn.call_args_list[0].args[0]
    assert spawn.call_args_list[1].kwargs["env"]["BASE_URL"] == "http://127.0.0.1:3001"
    assert {call.args for call in terminate.call_args_list} == {
        (11, signal.SIGTERM),
        (12, signal.SIGTERM),
    }
    assert not status.exists() and not stop.exists()
