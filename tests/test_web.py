"""Sign-in, the inbox, and the admin schedule."""

from __future__ import annotations

import re

import pytest

from app.config import Settings
from app.mail.store import MemoryStore
from app.mail.samples import sample_objects
from tests.conftest import csrf, make_settings, submit

_ID = re.compile(r'data-id="([a-f0-9]{32})"')


def test_mail_requires_sign_in(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True


def test_pages_are_built_for_a_phone(admin):
    page = admin.get("/")
    assert page.status_code == 200
    assert 'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"' in page.text
    assert "apple-mobile-web-app-capable" in page.text


def test_inbox_stays_empty_until_a_pull(admin, app):
    assert "No mail yet" in admin.get("/").text
    app.state.store_override = MemoryStore("mailbox", sample_objects())
    started = submit(admin, "/admin/pull", {})
    assert started.status_code == 303
    page = admin.get("/")
    assert "Thursday site walk" in page.text
    assert "Invoice 1842" in page.text
    assert "Photo from the pier" in page.text
    assert len(_ID.findall(page.text)) == 3
    again = submit(admin, "/admin/pull", {})
    assert again.status_code == 303
    admin_page = admin.get("/admin")
    assert "Imported 0" in admin_page.text
    assert len(_ID.findall(admin.get("/").text)) == 3


def test_reading_marks_mail_read_and_strips_scripts(admin, app):
    app.state.store_override = MemoryStore("mailbox", sample_objects())
    submit(admin, "/admin/pull", {})
    listing = admin.get("/?q=Invoice")
    message_id = _ID.search(listing.text).group(1)
    prefetched = admin.get(f"/m/{message_id}", headers={"Sec-Purpose": "prefetch"})
    assert prefetched.status_code == 200
    still = admin.get("/?box=unread")
    assert f'data-id="{message_id}"' in still.text
    opened = admin.get(f"/m/{message_id}")
    assert "Invoice 1842" in opened.text
    assert "<script>" not in opened.text
    assert "alert(" not in opened.text
    assert "Load images" in opened.text
    assert "images.example" not in opened.text
    unread = admin.get("/?box=unread")
    assert f'data-id="{message_id}"' not in unread.text


def test_remote_image_is_proxied_and_loopback_is_not(admin, app):
    app.state.store_override = MemoryStore("mailbox", {"sample/pier.eml": sample_objects()["sample/pier.eml"]})
    submit(admin, "/admin/pull", {})
    listing = admin.get("/")
    message_id = _ID.search(listing.text).group(1)
    opened = admin.get(f"/m/{message_id}")
    assert f"/m/{message_id}/inline/" in opened.text
    assert "127.0.0.1" not in opened.text
    assert "photos.example" not in opened.text
    form = submit(
        admin,
        f"/m/{message_id}/images",
        {"show": "1", "return": f"/m/{message_id}"},
        page=f"/m/{message_id}",
    )
    assert form.status_code == 303
    shown = admin.get(f"/m/{message_id}")
    assert f"/m/{message_id}/remote/" in shown.text
    assert "photos.example" not in shown.text
    assert "127.0.0.1" not in shown.text
    match = re.search(rf"/m/{message_id}/remote/([a-f0-9]{{32}})", shown.text)
    assert match
    blocked = admin.get(f"/m/{message_id}/remote/{match.group(1)}")
    assert blocked.status_code == 404


def test_star_search_and_attachment(admin, app):
    app.state.store_override = MemoryStore("mailbox", sample_objects())
    submit(admin, "/admin/pull", {})
    listing = admin.get("/")
    message_id = _ID.search(listing.text).group(1)
    starred = admin.post(
        f"/m/{message_id}/star",
        data={"csrf_token": csrf(listing.text), "return": "/"},
        headers={"Accept": "application/json"},
    )
    assert starred.status_code == 200
    assert starred.json()["starred"] is True
    found = admin.get("/?q=Harbor")
    assert "Invoice 1842" in found.text
    assert "Thursday site walk" not in found.text
    invoice = admin.get("/?q=Invoice")
    message = admin.get(f"/m/{_ID.search(invoice.text).group(1)}")
    download = re.search(r'href="(/m/[a-f0-9]{32}/files/[a-f0-9]{32})"', message.text)
    assert download
    file_response = admin.get(download.group(1))
    assert file_response.status_code == 200
    assert b"Invoice 1842" in file_response.content
    assert "attachment" in file_response.headers["content-disposition"]


def test_schedule_dropdown_saves_only_known_intervals(admin):
    page = admin.get("/admin")
    assert re.search(r'value="60"[^>]*selected', page.text)
    assert "Hourly" in page.text
    assert "Every 15 minutes" in page.text
    assert "Once a day" in page.text
    saved = submit(admin, "/admin/interval", {"interval": "15"})
    assert saved.status_code == 303
    updated = admin.get("/admin")
    assert re.search(r'value="15"[^>]*selected', updated.text)
    assert "every 15 minutes" in updated.text
    rejected = submit(admin, "/admin/interval", {"interval": "7"})
    assert rejected.status_code == 303
    stayed = admin.get("/admin")
    assert re.search(r'value="15"[^>]*selected', stayed.text)
    assert "Choose one of the schedules" in stayed.text


def test_remember_email_is_filled_in_on_the_next_visit(client):
    page = client.get("/login")
    assert "Remember email" in page.text
    assert 'name="remember"' in page.text
    signed = client.post(
        "/login",
        data={
            "email": "owner@mail.test",
            "password": "correct-horse-battery",
            "csrf_token": csrf(page.text),
            "next": "/",
            "remember": "1",
        },
        follow_redirects=False,
    )
    assert signed.status_code == 303
    assert 'mail_email="owner@mail.test"' in signed.headers["set-cookie"]
    home = client.get("/")
    client.post("/logout", data={"csrf_token": csrf(home.text)}, follow_redirects=False)
    remembered = client.get("/login")
    assert 'value="owner@mail.test"' in remembered.text
    assert 'name="remember" value="1" checked' in remembered.text
    cleared = client.post(
        "/login",
        data={
            "email": "owner@mail.test",
            "password": "correct-horse-battery",
            "csrf_token": csrf(remembered.text),
            "next": "/",
        },
        follow_redirects=False,
    )
    assert "mail_email=" in cleared.headers["set-cookie"]
    client.post("/logout", data={"csrf_token": csrf(client.get("/").text)}, follow_redirects=False)
    blank = client.get("/login")
    assert 'value="owner@mail.test"' not in blank.text
    assert 'name="remember" value="1" checked' not in blank.text


def test_remember_email_survives_a_wrong_password(client):
    page = client.get("/login")
    refused = client.post(
        "/login",
        data={
            "email": "owner@mail.test",
            "password": "nope",
            "csrf_token": csrf(page.text),
            "next": "/",
            "remember": "1",
        },
        follow_redirects=False,
    )
    assert refused.status_code == 303
    again = client.get("/login")
    assert 'value="owner@mail.test"' in again.text
    assert "not right" in again.text


def test_admin_saves_the_bucket_and_keeps_the_secret_off_the_page(admin, app, monkeypatch):
    secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
    key = "AKIAIOSFODNN7EXAMPLE"
    page = admin.get("/admin")
    assert "Save bucket" in page.text
    assert "Enter a bucket to start pulling" in page.text
    saved = submit(
        admin,
        "/admin/bucket",
        {
            "bucket": "ses-mail-inbox",
            "prefix": "incoming",
            "region": "us-east-1",
            "access_key_id": key,
            "secret_access_key": secret,
            "endpoint_url": "https://s3.example.test",
        },
    )
    assert saved.status_code == 303
    updated = admin.get("/admin")
    assert secret not in updated.text
    assert 'value="ses-mail-inbox"' in updated.text
    assert 'value="incoming/"' in updated.text
    assert f'value="{key}"' in updated.text
    assert 'value="https://s3.example.test"' in updated.text
    assert "A secret access key is saved" in updated.text
    assert "Saved on this device" in updated.text
    assert "Enter a bucket to start pulling" not in updated.text
    kept = submit(
        admin,
        "/admin/bucket",
        {
            "bucket": "ses-mail-inbox",
            "prefix": "incoming/",
            "region": "us-east-1",
            "access_key_id": key,
            "secret_access_key": "",
            "endpoint_url": "https://s3.example.test",
        },
    )
    assert kept.status_code == 303
    from app.mail.connection import effective_settings

    db = app.state.SessionLocal()
    try:
        current = effective_settings(db, app.state.settings)
    finally:
        db.close()
    assert current.s3_bucket == "ses-mail-inbox"
    assert current.s3_prefix == "incoming/"
    assert current.aws_secret_access_key == secret
    assert secret not in admin.get("/admin").text
    seen = {}

    def fake_open(settings):
        seen["bucket"] = settings.s3_bucket
        from app.mail.store import MemoryStore

        return MemoryStore(settings.s3_bucket, {})

    monkeypatch.setattr("app.web.routes.admin.open_store", fake_open)
    monkeypatch.setattr("app.main.open_store", fake_open)
    pulled = submit(admin, "/admin/pull", {})
    assert pulled.status_code == 303
    assert seen["bucket"] == "ses-mail-inbox"
    assert app.state.scheduler.store_resolver().bucket == "ses-mail-inbox"
    removed = submit(
        admin,
        "/admin/bucket",
        {
            "bucket": "ses-mail-inbox",
            "region": "us-east-1",
            "clear_key": "1",
        },
    )
    assert removed.status_code == 303
    db = app.state.SessionLocal()
    try:
        current = effective_settings(db, app.state.settings)
    finally:
        db.close()
    assert current.s3_bucket == "ses-mail-inbox"
    assert current.aws_access_key_id == ""
    assert current.aws_secret_access_key == ""
    cleared = admin.get("/admin")
    assert "A secret access key is saved" not in cleared.text
    assert key not in cleared.text


def test_old_restart_notice_is_replaced_and_then_cleared(admin, app):
    from datetime import datetime, timezone

    from app.mail.pull import OLD_UNCONFIGURED_ERROR, get_setting

    db = app.state.SessionLocal()
    try:
        row = get_setting(db)
        row.last_pull_error = OLD_UNCONFIGURED_ERROR
        row.last_pull_finished_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()
    before = admin.get("/admin")
    assert "restart the app" not in before.text
    assert "S3_BUCKET is not set" not in before.text
    assert "No bucket is set. Enter it on the Admin page." in before.text
    saved = submit(admin, "/admin/bucket", {"bucket": "ses-mail-inbox", "region": "us-east-1"})
    assert saved.status_code == 303
    after = admin.get("/admin")
    assert "restart the app" not in after.text
    assert "No bucket is set" not in after.text
    assert "No restart is needed" in after.text
    db = app.state.SessionLocal()
    try:
        row = get_setting(db)
        row.last_pull_error = OLD_UNCONFIGURED_ERROR
        db.commit()
    finally:
        db.close()
    cleared = admin.get("/admin")
    assert "restart the app" not in cleared.text
    assert "S3_BUCKET is not set" not in cleared.text
    db = app.state.SessionLocal()
    try:
        assert get_setting(db).last_pull_error == ""
    finally:
        db.close()


def test_saving_a_bucket_clears_the_missing_bucket_notice(admin):
    started = submit(admin, "/admin/pull", {})
    assert started.status_code == 303
    assert "No bucket is set" in admin.get("/admin").text
    saved = submit(admin, "/admin/bucket", {"bucket": "ses-mail-inbox", "region": "us-east-1"})
    assert saved.status_code == 303
    page = admin.get("/admin")
    assert "No bucket is set" not in page.text
    assert "Bucket settings saved" in page.text


def test_bad_bucket_values_are_rejected(admin):
    rejected = submit(admin, "/admin/bucket", {"bucket": "Not A Bucket", "region": "us-east-1"})
    assert rejected.status_code == 303
    page = admin.get("/admin")
    assert "lowercase" in page.text
    assert 'value="Not A Bucket"' not in page.text
    prefix = submit(admin, "/admin/bucket", {"bucket": "ses-mail-inbox", "prefix": "incoming/../secret"})
    assert prefix.status_code == 303
    assert "cannot contain" in admin.get("/admin").text


def test_wrong_password_and_production_rules(client, tmp_path):
    page = client.get("/login")
    refused = client.post(
        "/login",
        data={"email": "owner@mail.test", "password": "nope", "csrf_token": csrf(page.text), "next": "/"},
        follow_redirects=False,
    )
    assert refused.status_code == 303
    assert "not right" in client.get("/login").text
    settings = make_settings(
        tmp_path,
        env="production",
        session_secret="dev-only-session-secret",
        admin_password="changeme",
    )
    with pytest.raises(RuntimeError):
        settings.validate()
