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
