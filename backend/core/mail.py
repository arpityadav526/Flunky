"""Mail delivery boundary. The development console reports a private mailbox file."""

import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Protocol
from uuid import uuid4

import structlog
from fastapi import HTTPException
from platformdirs import user_data_path

from backend.core.config import Settings, settings


class Mailer(Protocol):
    def send(self, recipient: str, subject: str, token: str) -> None: ...


class ConsoleMailer:
    def send(self, recipient: str, subject: str, token: str) -> None:
        directory = Path(
            os.environ.get("FLUNKY_MAILBOX_DIR", str(user_data_path("flunky") / "mailbox"))
        )
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / f"{uuid4()}.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump({"to": recipient, "subject": subject, "token": token}, output)
        structlog.get_logger().info("development_email", mailbox=str(path))


class SMTPMailer:
    def __init__(self, config: Settings) -> None:
        self.config = config

    def send(self, recipient: str, subject: str, token: str) -> None:
        message = EmailMessage()
        message["From"] = self.config.smtp_from
        message["To"] = recipient
        message["Subject"] = f"Flunky: {subject}"
        message.set_content(
            f"Your Flunky {subject} token is:\n\n{token}\n\n"
            "Use this token with the Flunky account command. It expires in 30 minutes. "
            "If you did not request this, ignore this email."
        )
        host = self.config.smtp_host
        if not host:
            raise HTTPException(503, "Email delivery is not configured.")
        server: smtplib.SMTP
        context = ssl.create_default_context()
        try:
            if self.config.smtp_tls == "ssl":
                server = smtplib.SMTP_SSL(host, self.config.smtp_port, timeout=10, context=context)
            else:
                server = smtplib.SMTP(host, self.config.smtp_port, timeout=10)
            with server:
                if self.config.smtp_tls == "starttls":
                    server.starttls(context=context)
                if self.config.smtp_username:
                    password = self.config.smtp_password
                    server.login(
                        self.config.smtp_username, password.get_secret_value() if password else ""
                    )
                if server.send_message(message):
                    raise HTTPException(503, "Email delivery failed. Try again later.")
        except (OSError, smtplib.SMTPException):
            raise HTTPException(503, "Email delivery failed. Try again later.") from None


mailer: Mailer = SMTPMailer(settings) if settings.smtp_host else ConsoleMailer()
