"""Engine and session factory."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def new_id() -> str:
    return uuid.uuid4().hex


def make_engine(url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url:
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def make_session_factory(engine: Engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


_SETTINGS_COLUMNS = (
    ("s3_saved", "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("s3_bucket", "VARCHAR(255) NOT NULL DEFAULT ''", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ("s3_prefix", "VARCHAR(512) NOT NULL DEFAULT ''", "VARCHAR(512) NOT NULL DEFAULT ''"),
    ("aws_region", "VARCHAR(32) NOT NULL DEFAULT ''", "VARCHAR(32) NOT NULL DEFAULT ''"),
    ("aws_access_key_id", "VARCHAR(128) NOT NULL DEFAULT ''", "VARCHAR(128) NOT NULL DEFAULT ''"),
    ("aws_secret_access_key", "VARCHAR(256) NOT NULL DEFAULT ''", "VARCHAR(256) NOT NULL DEFAULT ''"),
    ("s3_endpoint_url", "VARCHAR(300) NOT NULL DEFAULT ''", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("alert_url", "VARCHAR(500) NOT NULL DEFAULT ''", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("alert_token", "VARCHAR(200) NOT NULL DEFAULT ''", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("last_alert_error", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
    ("last_alert_at", "DATETIME", "TIMESTAMP WITH TIME ZONE"),
)


def ensure_settings_columns(engine: Engine) -> None:
    """Add bucket columns on a database created before they existed."""

    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "settings" not in inspector.get_table_names():
        return
    present = {column["name"] for column in inspector.get_columns("settings")}
    sqlite = engine.dialect.name == "sqlite"
    with engine.begin() as connection:
        for name, sqlite_type, postgres_type in _SETTINGS_COLUMNS:
            if name in present:
                continue
            column_type = sqlite_type if sqlite else postgres_type
            connection.execute(text(f"ALTER TABLE settings ADD COLUMN {name} {column_type}"))
