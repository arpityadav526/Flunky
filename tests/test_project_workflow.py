import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cli.main import app
from cli.project_workflow import plan

runner = CliRunner()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps(
            {"dependencies": {"next": "*"}, "scripts": {"dev": "next dev", "test": "test-run"}}
        ),
        encoding="utf-8",
    )
    (tmp_path / "pnpm-lock.yaml").touch()
    return tmp_path


def test_inspect_and_brief_do_not_run_scripts_or_read_env(project, monkeypatch):
    (project / ".env.example").write_text("MOCK_SECRET=do-not-show", encoding="utf-8")
    run = Mock(side_effect=AssertionError("executed project script"))
    monkeypatch.setattr(subprocess, "run", run)
    result = runner.invoke(app, ["--json", "project", "inspect", str(project)])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert [cmd["display"] for cmd in payload["commands"]] == ["pnpm run dev", "pnpm run test"]
    brief = runner.invoke(app, ["project", "brief", str(project)])
    assert brief.exit_code == 0 and "pnpm run dev" in brief.stdout
    assert "do-not-show" not in result.stdout + brief.stdout
    run.assert_not_called()


def test_ambiguous_lockfiles_require_an_explicit_project_manager(project):
    (project / "yarn.lock").touch()
    result = plan(project)
    assert not result["commands"]
    assert "conflicting lockfiles" in result["notes"][0]


def test_run_only_executes_supported_scripts_after_approval(project, monkeypatch):
    monkeypatch.setattr("cli.project_workflow.shutil.which", lambda name: name)
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(subprocess, "run", run)
    dry_run = runner.invoke(app, ["project", "run", "start", str(project), "--dry-run"])
    assert dry_run.exit_code == 0
    unapproved = runner.invoke(app, ["project", "run", "start", str(project)])
    assert unapproved.exit_code != 0
    run.assert_not_called()
    approved = runner.invoke(app, ["--yes", "project", "run", "test", str(project)])
    assert approved.exit_code == 0
    run.assert_called_once_with(["pnpm", "run", "test"], cwd=str(project.resolve()), check=False)


def test_python_uses_local_environment(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    (tmp_path / "main.py").touch()
    (tmp_path / "tests").mkdir()
    interpreter = str(Path("local") / "python")
    monkeypatch.setattr("cli.project_workflow.local_python", lambda _: interpreter)
    result = plan(tmp_path)
    assert [item["argv"][:3] for item in result["commands"]] == [
        [interpreter, "-m", "uvicorn"],
        [interpreter, "-m", "pytest"],
    ]


def test_project_check_reports_failed_endpoint(monkeypatch):
    monkeypatch.setattr(
        "cli.project_workflow.check_url",
        lambda url: {"url": url, "responding": False, "http_status": 500},
    )
    result = runner.invoke(app, ["project", "check", "http://127.0.0.1"])
    assert result.exit_code == 1
    assert "failed the check" in result.stdout


def test_project_env_reports_names_only_and_does_not_change_files(tmp_path, monkeypatch):
    example = "export SERVICE_TOKEN=placeholder\nHOST=\nMISSING=\n"
    local = 'SERVICE_TOKEN="sensitive\nMULTILINE=secret"\nHOST=\nLOCAL_ONLY=private\n'
    (tmp_path / ".env.example").write_text(example, encoding="utf-8")
    (tmp_path / ".env").write_text(local, encoding="utf-8")
    run = Mock(side_effect=AssertionError("executed a script"))
    monkeypatch.setattr(subprocess, "run", run)
    result = runner.invoke(app, ["--json", "project", "env", str(tmp_path)])
    assert result.exit_code == 1
    assert json.loads(result.stdout) == {
        "env_exists": True,
        "missing": ["MISSING"],
        "extra": ["LOCAL_ONLY"],
    }
    assert "sensitive" not in result.output and "private" not in result.output
    assert (tmp_path / ".env").read_text(encoding="utf-8") == local
    assert (tmp_path / ".env.example").read_text(encoding="utf-8") == example
    run.assert_not_called()


def test_project_env_handles_absent_file_and_complete_setup(tmp_path):
    (tmp_path / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
    args = ["project", "env", str(tmp_path)]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "No .env file" in result.output and "Missing from .env: API_KEY" in result.output
    assert not (tmp_path / ".env").exists()
    (tmp_path / ".env").write_text("API_KEY=\nEXTRA=1\n", encoding="utf-8")
    result = runner.invoke(app, args)
    assert result.exit_code == 0
    assert "Only in .env: EXTRA" in result.output


def test_project_env_requires_a_valid_example_without_echoing_invalid_values(tmp_path):
    args = ["--no-color", "project", "env", str(tmp_path)]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "No .env.example" in result.output
    (tmp_path / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
    (tmp_path / ".env").write_text('API_KEY="do-not-echo\n', encoding="utf-8")
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert "invalid environment declaration" in result.output
    assert "do-not-echo" not in result.output


def test_project_env_refuses_symlink(tmp_path):
    (tmp_path / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
    try:
        (tmp_path / ".env").symlink_to(tmp_path / "absent")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    result = runner.invoke(app, ["project", "env", str(tmp_path)])
    assert result.exit_code == 1
    assert "not a symlink" in result.output
