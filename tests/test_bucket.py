"""Bucket values saved on the admin page, including an older database."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import make_engine
from app.mail.connection import effective_settings
from app.mail.pull import get_setting
from app.main import create_app
from tests.conftest import csrf, login, make_settings


def test_environment_values_show_until_they_are_saved(tmp_path):
    secret = "env-secret-value"
    app = create_app(
        make_settings(
            tmp_path,
            s3_bucket="from-env",
            s3_prefix="raw/",
            aws_access_key_id="A" * 16,
            aws_secret_access_key=secret,
        )
    )
    with TestClient(app) as client:
        assert login(client).status_code == 303
        page = client.get("/admin")
        assert 'value="from-env"' in page.text
        assert "environment" in page.text
        assert secret not in page.text
        assert "A secret access key is saved" in page.text
        saved = client.post(
            "/admin/bucket",
            data={
                "csrf_token": csrf(page.text),
                "bucket": "from-env",
                "prefix": "raw/",
                "region": "us-east-1",
                "access_key_id": "A" * 16,
            },
            follow_redirects=False,
        )
        assert saved.status_code == 303
    db = app.state.SessionLocal()
    try:
        current = effective_settings(db, app.state.settings)
        assert current.s3_bucket == "from-env"
        assert current.aws_secret_access_key == secret
        assert get_setting(db).s3_saved is True
    finally:
        db.close()


def test_an_older_database_gains_bucket_columns(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    engine = make_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE settings (
                    id INTEGER PRIMARY KEY,
                    pull_interval_minutes INTEGER NOT NULL,
                    pull_in_progress BOOLEAN NOT NULL DEFAULT 0,
                    pull_requested BOOLEAN NOT NULL DEFAULT 0,
                    last_pull_started_at DATETIME,
                    last_pull_finished_at DATETIME,
                    last_pull_error TEXT NOT NULL DEFAULT '',
                    last_found INTEGER NOT NULL DEFAULT 0,
                    last_imported INTEGER NOT NULL DEFAULT 0,
                    last_skipped INTEGER NOT NULL DEFAULT 0,
                    last_failed INTEGER NOT NULL DEFAULT 0,
                    last_abandoned INTEGER NOT NULL DEFAULT 0,
                    next_pull_at DATETIME
                )
                """
            )
        )
        connection.execute(text("INSERT INTO settings (id, pull_interval_minutes) VALUES (1, 30)"))
    app = create_app(make_settings(tmp_path, database_url=url))
    db = app.state.SessionLocal()
    try:
        row = get_setting(db)
        assert row.pull_interval_minutes == 30
        assert not row.s3_saved
        assert row.s3_bucket == ""
    finally:
        db.close()
