"""Environment configuration.

The environment supplies the first values. Bucket settings saved on the
admin page then take their place. Nothing in this module has a production
credential of its own.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

WEAK_SECRETS = {
    "dev-only-session-secret",
    "change-me",
    "secret",
    "password",
}

WEAK_PASSWORDS = {
    "change-this-password",
    "password",
    "admin",
    "changeme",
}


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def normalize_prefix(prefix: str) -> str:
    text = prefix.strip().lstrip("/")
    if text and not text.endswith("/"):
        text += "/"
    return text


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    data_dir: str
    session_secret: str
    admin_email: str
    admin_password: str
    admin_name: str
    seed_demo: bool
    app_base_url: str
    timezone: str
    secure_cookies: bool
    s3_bucket: str
    s3_prefix: str
    aws_region: str
    aws_access_key_id: str
    aws_secret_access_key: str
    aws_session_token: str
    s3_endpoint_url: str
    schedule_pulls: bool

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get("ENV", "development").strip().lower() or "development"
        secret = os.environ.get("SESSION_SECRET", "").strip()
        if not secret and env != "production":
            secret = "dev-only-session-secret"
        base = os.environ.get("APP_BASE_URL", "http://localhost:8066").strip().rstrip("/")
        data_dir = os.environ.get("DATA_DIR", "./data").strip() or "./data"
        schedule = env_bool("SCHEDULE_PULLS", env != "test")
        return cls(
            env=env,
            database_url=os.environ.get("DATABASE_URL", "sqlite:///./mail.db").strip(),
            data_dir=str(Path(data_dir)),
            session_secret=secret,
            admin_email=os.environ.get("ADMIN_EMAIL", "admin@nibrocsolutions.com").strip().lower(),
            admin_password=os.environ.get("ADMIN_PASSWORD", "changeme"),
            admin_name=os.environ.get("ADMIN_NAME", "Rob").strip() or "Rob",
            seed_demo=env_bool("SEED_DEMO", False),
            app_base_url=base or "http://localhost:8066",
            timezone=os.environ.get("APP_TIMEZONE", "America/New_York").strip() or "America/New_York",
            secure_cookies=env == "production",
            s3_bucket=os.environ.get("S3_BUCKET", "").strip(),
            s3_prefix=normalize_prefix(os.environ.get("S3_PREFIX", "")),
            aws_region=os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1")).strip()
            or "us-east-1",
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "").strip(),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip(),
            aws_session_token=os.environ.get("AWS_SESSION_TOKEN", "").strip(),
            s3_endpoint_url=os.environ.get("S3_ENDPOINT_URL", "").strip(),
            schedule_pulls=schedule,
        )

    def validate(self) -> None:
        if self.env != "production":
            return
        if len(self.session_secret) < 32 or self.session_secret in WEAK_SECRETS:
            raise RuntimeError("Set SESSION_SECRET to a unique value of at least 32 characters.")
        if not self.admin_email or "@" not in self.admin_email:
            raise RuntimeError("Set ADMIN_EMAIL before the first launch.")
        if self.admin_password in WEAK_PASSWORDS or not 10 <= len(self.admin_password) <= 200:
            raise RuntimeError("Set ADMIN_PASSWORD to a unique password of at least 10 characters.")

    @property
    def bucket_configured(self) -> bool:
        return bool(self.s3_bucket)

    @property
    def access_key_set(self) -> bool:
        return bool(self.aws_access_key_id and self.aws_secret_access_key)
