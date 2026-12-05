"""In-process coverage for Cockpit's CLI routing and child cleanup."""

import json
import signal
import subprocess
import sys
from unittest.mock import Mock, call

import pytest

from cli import cockpit


@pytest.mark.parametrize(
    ("action", "value", "target", "extra"),
    [
        ("inspect", ".", "inspect", ()),
        ("check", "http://127.0.0.1:8000/", "check_url", ()),
        ("preset-start", ".", "launch", ("start",)),
        ("preset-stop", ".", "launch", ("stop",)),
    ],
)
def test_main_emits_json_for_each_query(
    tmp_path, monkeypatch, capsys, action, value, target, extra
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["cockpit", action, value])
    response = {"status": "ready"}
    handler = Mock(return_value=response)
    owner = cockpit.desktop_launch if target == "launch" else cockpit
    monkeypatch.setattr(owner, target, handler)

    cockpit.main()

    handler.assert_called_once_with(value if action == "check" else tmp_path.resolve(), *extra)
    captured = capsys.readouterr()
    assert json.loads(captured.out) == response
    assert not captured.err


def test_main_forwards_launch_exit_code(tmp_path, monkeypatch):
    handler = Mock(return_value=7)
    monkeypatch.setattr(cockpit, "run", handler)
    monkeypatch.setattr(sys, "argv", ["cockpit", "run", str(tmp_path), "--stack", "node"])

    with pytest.raises(SystemExit) as exc:
        cockpit.main()

    assert exc.value.code == 7
    handler.assert_called_once_with(tmp_path.resolve(), "node")


@pytest.mark.parametrize(
    ("action", "message"), [("run", "Choose a detected"), ("inspect", "denied")]
)
def test_main_reports_user_facing_errors(tmp_path, monkeypatch, capsys, action, message):
    monkeypatch.setattr(sys, "argv", ["cockpit", action, str(tmp_path)])
    monkeypatch.setattr(cockpit, "inspect", Mock(side_effect=OSError("denied")))

    with pytest.raises(SystemExit) as exc:
        cockpit.main()

    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert message in captured.err
    assert not captured.out


@pytest.fixture
def launch_fakes(tmp_path, monkeypatch):
    argv = ["npm", "run", "dev"]
    monkeypatch.setattr(
        cockpit,
        "plan",
        Mock(
            return_value={
                "folder": str(tmp_path),
                "commands": [{"action": "start", "stack": "node", "ready": True, "argv": argv}],
            }
        ),
    )
    child = Mock()
    spawn = Mock(return_value=child)
    register = Mock(return_value=signal.SIG_DFL)
    signal_child = Mock()
    monkeypatch.setattr(cockpit.subprocess, "Popen", spawn)
    monkeypatch.setattr(cockpit.signal, "signal", register)
    monkeypatch.setattr(cockpit, "signal_process", signal_child)
    return argv, child, spawn, register, signal_child


@pytest.mark.parametrize(("child_code", "bridge_code"), [(0, 0), (7, 7), (-9, 1)])
def test_run_reaps_process_group_after_child_exit(tmp_path, launch_fakes, child_code, bridge_code):
    argv, child, spawn, register, signal_child = launch_fakes
    child.wait.side_effect = [subprocess.TimeoutExpired(argv, 0.2), child_code, child_code]

    assert cockpit.run(tmp_path, "node") == bridge_code

    spawn.assert_called_once_with(
        argv, cwd=str(tmp_path), stdin=subprocess.DEVNULL, start_new_session=True
    )
    signal_child.assert_called_once_with(child, force=True)
    assert child.wait.call_args_list == [call(timeout=0.2), call(timeout=0.2), call()]
    assert register.call_args_list[-1] == call(signal.SIGTERM, signal.SIG_DFL)


def test_run_stops_child_when_interrupted_during_spawn(tmp_path, launch_fakes):
    argv, child, spawn, register, signal_child = launch_fakes

    def interrupt(*_args, **_kwargs):
        handler = register.call_args_list[0].args[1]
        handler(signal.SIGTERM, None)
        return child

    spawn.side_effect = interrupt
    child.wait.side_effect = [subprocess.TimeoutExpired(argv, 3), -9]

    assert cockpit.run(tmp_path, "node") == 130

    assert signal_child.call_args_list == [call(child), call(child, force=True)]
    assert child.wait.call_args_list == [call(timeout=3), call()]
    assert register.call_args_list[-1] == call(signal.SIGTERM, signal.SIG_DFL)
