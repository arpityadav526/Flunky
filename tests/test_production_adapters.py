from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from backend.core.config import Settings
from backend.core.mail import SMTPMailer


def test_smtp_tls_delivery_and_failure(monkeypatch):
    server = MagicMock()
    server.__enter__.return_value = server
    server.send_message.return_value = {}
    monkeypatch.setattr("backend.core.mail.smtplib.SMTP", lambda *a, **kw: server)
    settings = Settings(
        _env_file=None,
        smtp_host="smtp.example.com",
        smtp_from="support@example.com",
        smtp_username="user",
        smtp_password="secret",
    )
    SMTPMailer(settings).send("alice@example.com", "reset", "private-token")
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("user", "secret")
    message = server.send_message.call_args.args[0]
    assert message["To"] == "alice@example.com"
    assert "private-token" in message.get_content()
    server.send_message.side_effect = OSError("secret connection detail")
    with pytest.raises(HTTPException) as error:
        SMTPMailer(settings).send("alice@example.com", "reset", "private-token")
    assert error.value.status_code == 503
    assert "secret" not in error.value.detail


def test_production_email_requires_configuration():
    with pytest.raises(ValueError, match="SMTP_HOST"):
        Settings(
            _env_file=None,
            environment="production",
            secret_key="x" * 32,
            smtp_host=None,
            mail_delivery_enabled=True,
        )


def test_sync_rejects_concurrent_replay(monkeypatch, tmp_path):
    from filelock import FileLock

    from cli import offline

    monkeypatch.setattr(offline, "_credentials", lambda: ("token", "account"))
    monkeypatch.setenv("FLUNKY_DATA_DIR", str(tmp_path))
    with FileLock(tmp_path / "sync-account.lock"):
        with pytest.raises(ValueError, match="already running"):
            offline.sync()
