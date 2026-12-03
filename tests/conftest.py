"""Shared fixtures."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import clear_login_attempts

ADMIN_EMAIL = "owner@mail.test"
ADMIN_PASSWORD = "correct-horse-battery"
_CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


def make_settings(tmp_path, **overrides) -> Settings:
    values = dict(
        env="test",
        database_url=f"sqlite:///{tmp_path}/mail.db",
        data_dir=str(tmp_path / "data"),
        session_secret="test-session-secret-value-32chars",
        admin_email=ADMIN_EMAIL,
        admin_password=ADMIN_PASSWORD,
        admin_name="Avery Lang",
        seed_demo=False,
        app_base_url="http://testserver",
        timezone="America/New_York",
        secure_cookies=False,
        s3_bucket="",
        s3_prefix="",
        aws_region="us-east-1",
        aws_access_key_id="",
        aws_secret_access_key="",
        aws_session_token="",
        s3_endpoint_url="",
        schedule_pulls=False,
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture(autouse=True)
def _reset_login_attempts():
    clear_login_attempts()
    yield
    clear_login_attempts()


@pytest.fixture
def app(tmp_path):
    return create_app(make_settings(tmp_path))


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def csrf(html: str) -> str:
    match = _CSRF.search(html)
    assert match, "csrf token missing"
    return match.group(1)


def login(client, email=ADMIN_EMAIL, password=ADMIN_PASSWORD):
    page = client.get("/login")
    return client.post(
        "/login",
        data={"email": email, "password": password, "csrf_token": csrf(page.text), "next": "/"},
        follow_redirects=False,
    )


def submit(client, url, data, page="/admin"):
    source = client.get(page)
    payload = {"csrf_token": csrf(source.text)}
    payload.update(data)
    return client.post(url, data=payload, follow_redirects=False)


@pytest.fixture
def admin(client):
    response = login(client)
    assert response.status_code == 303
    return client
