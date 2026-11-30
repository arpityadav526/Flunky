from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["dev", "test", "production"] = "dev"
    secret_key: str = "dev-secret-change-me"
    database_url: str = "sqlite+aiosqlite:///./flunky.db"
    database_password: SecretStr | None = None
    sql_echo: bool = False
    access_token_expire_minutes: int = 15
    sentry_dsn: str | None = None
    mail_delivery_enabled: bool = True
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_tls: Literal["starttls", "ssl"] = "starttls"
    redis_url: SecretStr | None = None

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        if self.environment == "production" and (
            self.secret_key == "dev-secret-change-me" or len(self.secret_key) < 32
        ):
            raise ValueError(
                "Set SECRET_KEY to a random secret of at least 32 characters in production"
            )
        if self.smtp_host and not self.smtp_from:
            raise ValueError("SMTP_FROM is required when SMTP_HOST is set")
        if self.environment == "production" and self.mail_delivery_enabled and not self.smtp_host:
            raise ValueError("Configure SMTP_HOST/SMTP_FROM or disable MAIL_DELIVERY_ENABLED")
        if self.database_url.startswith("sqlite://"):
            self.database_url = self.database_url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        elif self.database_url.startswith(("postgres://", "postgresql://")):
            self.database_url = "postgresql+asyncpg://" + self.database_url.split("://", 1)[1]
        if self.database_url.startswith("postgresql+asyncpg://"):
            url = make_url(self.database_url)
            if self.database_password is not None:
                url = url.set(password=self.database_password.get_secret_value())
            query = dict(url.query)
            if "sslmode" in query:
                query["ssl"] = query.pop("sslmode")
            # libpq-only option supplied by Neon; asyncpg negotiates TLS itself.
            query.pop("channel_binding", None)
            self.database_url = url.set(query=query).render_as_string(hide_password=False)
        return self


settings = Settings()
