"""A pull alerts only when it saved new mail."""

from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

from app.mail.notify import clean_alert_url, AlertFormError
from app.mail.pull import get_setting, pull_once
from app.mail.store import MemoryStore
from tests.conftest import submit
import pytest


def _raw(subject: str, message_id: str) -> bytes:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = "Ada <ada@example.com>"
    message["To"] = "Rob <rob@example.com>"
    message["Date"] = format_datetime(datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc))
    message["Message-ID"] = f"<{message_id}>"
    message.set_content("Hello")
    return message.as_bytes()


class _Catch(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        self.server.hits.append(
            {
                "path": self.path,
                "title": self.headers.get("Title"),
                "auth": self.headers.get("Authorization"),
                "body": body.decode(),
            }
        )
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, fmt, *args):
        return


@pytest.fixture
def catcher():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Catch)
    server.hits = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=3)


def test_new_mail_alerts_once_and_a_quiet_pull_does_not(app, catcher):
    port = catcher.server_address[1]
    db = app.state.SessionLocal()
    try:
        row = get_setting(db)
        row.alert_url = f"http://127.0.0.1:{port}/mail-topic"
        row.alert_token = "topic-token"
        db.commit()
        store = MemoryStore("mailbox", {"one.eml": _raw("First light", "one@example.com")})
        first = pull_once(db, app.state.settings, store)
        second = pull_once(db, app.state.settings, store)
    finally:
        db.close()
    assert first.imported == 1
    assert second.imported == 0
    assert len(catcher.hits) == 1
    hit = catcher.hits[0]
    assert hit["path"] == "/mail-topic"
    assert hit["title"] == "1 new message"
    assert hit["auth"] == "Bearer topic-token"
    assert "Ada" in hit["body"]
    assert "First light" in hit["body"]
    assert "topic-token" not in hit["body"]


def test_blank_topic_sends_nothing(app, catcher):
    db = app.state.SessionLocal()
    try:
        store = MemoryStore("mailbox", {"one.eml": _raw("Quiet", "quiet@example.com")})
        result = pull_once(db, app.state.settings, store)
    finally:
        db.close()
    assert result.imported == 1
    assert catcher.hits == []


def test_admin_saves_the_topic_and_hides_the_token(admin, app, catcher):
    port = catcher.server_address[1]
    url = f"http://127.0.0.1:{port}/mail-topic"
    page = admin.get("/admin")
    assert "New mail alert" in page.text
    assert "Send test" in page.text
    saved = submit(
        admin,
        "/admin/alert",
        {"alert_url": url, "alert_token": "topic-token"},
    )
    assert saved.status_code == 303
    shown = admin.get("/admin")
    assert "topic-token" not in shown.text
    assert url in shown.text
    assert "A token is saved" in shown.text
    assert "Alerts are on" in shown.text
    tested = submit(admin, "/admin/alert/test", {})
    assert tested.status_code == 303
    assert "Test alert sent" in admin.get("/admin").text
    assert len(catcher.hits) == 1
    assert catcher.hits[0]["body"].startswith("This is a test")
    assert catcher.hits[0]["auth"] == "Bearer topic-token"


def test_bad_topic_is_rejected(admin):
    rejected = submit(admin, "/admin/alert", {"alert_url": "javascript:alert(1)"})
    assert rejected.status_code == 303
    assert "must start with https://" in admin.get("/admin").text
    with pytest.raises(AlertFormError):
        clean_alert_url("http://169.254.169.254/latest")
