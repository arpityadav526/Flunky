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


def test_inspect_lists_vite_scripts_without_inventing_dev(tmp_path, monkeypatch):
    manifest = {
        "devDependencies": {"vite": "*"},
        "scripts": {"preview": "vite preview", "build": "vite build"},
    }
    (tmp_path / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    run = Mock(side_effect=AssertionError("executed a project script"))
    monkeypatch.setattr(subprocess, "run", run)
    args = ["project", "inspect", str(tmp_path)]
    result = runner.invoke(app, ["--json", *args])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["commands"] == []
    assert payload["node_scripts"] == [
        {"name": "build", "display": "npm run build"},
        {"name": "preview", "display": "npm run preview"},
    ]
    result = runner.invoke(app, args)
    assert result.exit_code == 0
    assert "npm run build" in result.stdout and "npm run preview" in result.stdout
    assert "npm run dev" not in result.stdout
    assert "vite build" not in result.stdout and "vite preview" not in result.stdout
    run.assert_not_called()


def test_script_inventory_uses_selected_manager_and_preserves_shortcuts(project, monkeypatch):
    monkeypatch.setattr("cli.project_workflow.shutil.which", lambda name: name)
    result = runner.invoke(app, ["--json", "project", "inspect", str(project)])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["node_scripts"] == [
        {"name": "dev", "display": "pnpm run dev"},
        {"name": "test", "display": "pnpm run test"},
    ]
    assert payload["commands"] == [
        {
            "action": action,
            "stack": "node",
            "argv": ["pnpm", "run", script],
            "display": f"pnpm run {script}",
            "ready": True,
        }
        for action, script in (("start", "dev"), ("test", "test"))
    ]


def test_script_inventory_omits_unsafe_previews_and_empty_commands(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"lint:fix": "eslint .", "build; unusual": "x", "empty": " "}}),
        encoding="utf-8",
    )
    assert plan(tmp_path)["node_scripts"] == [
        {"name": "build; unusual", "display": None},
        {"name": "lint:fix", "display": "npm run lint:fix"},
    ]
    (tmp_path / "pnpm-lock.yaml").touch()
    (tmp_path / "yarn.lock").touch()
    assert plan(tmp_path)["node_scripts"] == [
        {"name": "build; unusual", "display": None},
        {"name": "lint:fix", "display": None},
    ]
