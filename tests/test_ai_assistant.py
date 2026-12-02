"""Assistant boundary tests: never contact a real model or execute project code."""

import json
import subprocess
import sys
from unittest.mock import Mock

import httpx
import pytest
from filelock import FileLock
from typer.testing import CliRunner

from cli import config, main
from cli.ai import runner

cli = CliRunner()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project with spaces"
    folder.mkdir()
    (folder / "package.json").write_text(
        json.dumps({"dependencies": {"next": "*"}, "scripts": {"dev": "next dev"}})
    )
    return folder


def test_inspect_and_preview_without_provider(project, monkeypatch):
    monkeypatch.setattr(runner, "find_codex", Mock(side_effect=AssertionError("provider called")))
    (project / ".env").write_text("SECRET=do-not-read")
    assert runner.inspect_project(project)["stacks"] == ["Next.js"]
    for args in (["inspect", str(project)], ["start", str(project), "--dry-run"]):
        result = cli.invoke(main.app, ["ai", *args])
        assert result.exit_code == 0, result.output
        assert "do-not-read" not in result.output
    assert not runner.record_path(project).exists()


@pytest.mark.parametrize("content", ["[]", "{", '{"dependencies":null}'])
def test_bad_manifest(project, content):
    (project / "package.json").write_text(content)
    with pytest.raises(ValueError, match="invalid manifest"):
        runner.inspect_project(project)


def test_inspection_limits(tmp_path, project):
    with pytest.raises(ValueError, match="existing"):
        runner.inspect_project(tmp_path / "absent")
    (project / "package.json").write_text(" " * (runner.MAX_MANIFEST_BYTES + 1))
    with pytest.raises(ValueError, match="oversized"):
        runner.inspect_project(project)
    (tmp_path / "pyproject.toml").write_text('[project]\nname="example"')
    assert runner.inspect_project(tmp_path)["stacks"] == ["Python"]
    (tmp_path / "requirements.txt").write_text("fastapi")
    assert "requirements.txt" in runner.inspect_project(tmp_path)["manifests"]


def test_unsupported_and_no_terminal(tmp_path, project):
    result = cli.invoke(main.app, ["ai", "start", str(tmp_path), "--dry-run"])
    assert result.exit_code != 0
    assert "supports folders" in result.output
    result = cli.invoke(main.app, ["ai", "start", str(project)])
    assert result.exit_code != 0
    assert "interactive terminal" in result.output
    result = cli.invoke(main.app, ["ai", "start", str(project), "--goal", " ", "--dry-run"])
    assert result.exit_code != 0


def test_missing_codex(monkeypatch):
    monkeypatch.setattr(runner.shutil, "which", lambda _: None)
    with pytest.raises(ValueError, match="codex login"):
        runner.find_codex("codex")


def test_adapter_arguments_and_exit_status(project, monkeypatch):
    call = Mock(return_value=subprocess.CompletedProcess([], 7))
    monkeypatch.setattr(runner.subprocess, "run", call)
    assert runner.run_codex("codex", project, "goal; $(no shell)") == 7
    args = call.call_args.args[0]
    assert args[args.index("--cd") + 1] == str(project)
    assert args[args.index("--sandbox") + 1] == "workspace-write"
    assert args[args.index("--ask-for-approval") + 1] == "on-request"
    assert args[-1] == "goal; $(no shell)"
    assert "shell" not in call.call_args.kwargs


@pytest.mark.parametrize(
    "outcome,expected,exit_code",
    [
        (0, "session_finished", 0),
        (1, "failed", 1),
        (KeyboardInterrupt(), "cancelled", 130),
        (OSError("failed"), "failed", 2),
    ],
)
def test_session_lifecycle(project, monkeypatch, outcome, expected, exit_code):
    import typer

    from cli import ui
    from cli.ai import start

    ui.configure(set())
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(runner, "find_codex", lambda _: "codex")
    fake = (
        Mock(side_effect=outcome)
        if isinstance(outcome, BaseException)
        else Mock(return_value=outcome)
    )
    monkeypatch.setattr(runner, "run_codex", fake)
    if exit_code:
        with pytest.raises((typer.Exit, typer.BadParameter)):
            start(project, "Get running", False, "codex")
    else:
        start(project, "Get running", False, "codex")
    record = json.loads(runner.record_path(project).read_text())
    assert record["status"] == expected
    assert "finished_at" in record
    assert cli.invoke(main.app, ["ai", "status", str(project)]).exit_code == 0


def test_concurrent_session_blocked(project, monkeypatch):
    import typer

    from cli import ui
    from cli.ai import start

    ui.configure(set())
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(runner, "find_codex", lambda _: "codex")
    path = runner.record_path(project)
    path.parent.mkdir(parents=True)
    with FileLock(str(path.with_suffix(".lock"))):
        with pytest.raises(typer.BadParameter, match="already using"):
            start(project, "Run", False, "codex")


def test_status_and_help(tmp_path):
    assert "No saved session" in cli.invoke(main.app, ["ai", "status", str(tmp_path)]).output
    assert "ai start" in cli.invoke(main.app, ["ai"]).output
    runner.save_record(tmp_path, {"status": "test"}).write_text("broken json")
    assert cli.invoke(main.app, ["ai", "status", str(tmp_path)]).exit_code != 0


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost",
        "http://example.com",
        "file:///etc/passwd",
        "http://user:pass@localhost",
        "http://localhost/#fragment",
        "http://localhost:bad",
    ],
)
def test_check_rejects_nonlocal_and_invalid_urls(url):
    with pytest.raises(ValueError):
        runner.check_url(url)
    assert cli.invoke(main.app, ["ai", "check", url]).exit_code != 0


@pytest.mark.parametrize("code,responding", [(200, True), (302, True), (500, False)])
def test_check_response(code, responding, respx_mock):
    route = respx_mock.get("http://127.0.0.1:3000/?x=1").respond(
        code, headers={"Location": "https://example.com"}
    )
    result = runner.check_url("http://localhost:3000/?x=1")
    assert result["responding"] is responding
    assert len(route.calls) == 1
    assert route.calls[0].request.headers["host"] == "localhost:3000"


def test_check_connection_failure(respx_mock):
    respx_mock.get("http://127.0.0.1:3000/").mock(side_effect=httpx.ConnectError("offline"))
    assert not runner.check_url("http://127.0.0.1:3000/")["responding"]
    assert cli.invoke(main.app, ["ai", "check", "http://127.0.0.1:3000/"]).exit_code == 1


def test_check_success_cli(respx_mock):
    respx_mock.get("http://[::1]:3000/").respond(200)
    result = cli.invoke(main.app, ["ai", "check", "http://[::1]:3000/"])
    assert result.exit_code == 0
    assert "responding" in result.output
