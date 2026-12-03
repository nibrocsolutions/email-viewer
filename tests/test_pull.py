"""A pull saves new mail and does not download a key twice."""

from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime

from sqlalchemy import func, select

from app.constants import MAX_OBJECT_BYTES, MAX_PULL_ATTEMPTS
from app.mail.pull import pull_once
from app.mail.store import MemoryStore
from app.models import Message, PulledKey


def _raw(subject: str, message_id: str, body: str = "Hello") -> bytes:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = "Ada <ada@example.com>"
    message["To"] = "Rob <rob@example.com>"
    message["Date"] = format_datetime(datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc))
    message["Message-ID"] = f"<{message_id}>"
    message.set_content(body)
    return message.as_bytes()


def test_second_pull_skips_saved_keys(app):
    store = MemoryStore(
        "mailbox",
        {
            "inbox/one.eml": _raw("First light", "one@example.com"),
            "inbox/two.eml": _raw("Second light", "two@example.com"),
        },
    )
    db = app.state.SessionLocal()
    try:
        assert db.scalar(select(func.count()).select_from(Message)) == 0
        first = pull_once(db, app.state.settings, store)
        second = pull_once(db, app.state.settings, store)
        saved = db.scalar(select(func.count()).select_from(Message))
    finally:
        db.close()
    assert first.imported == 2
    assert first.skipped == 0
    assert second.imported == 0
    assert second.skipped == 2
    assert saved == 2
    assert store.gets == 2


def test_same_message_id_is_kept_once(app):
    body = _raw("Shared", "same@example.com", "Only one copy")
    store = MemoryStore("mailbox", {"inbox/a.eml": body, "inbox/b.eml": body})
    db = app.state.SessionLocal()
    try:
        result = pull_once(db, app.state.settings, store)
        count = db.scalar(select(func.count()).select_from(Message))
        keys = db.scalar(select(func.count()).select_from(PulledKey))
    finally:
        db.close()
    assert result.imported == 1
    assert result.skipped == 1
    assert count == 1
    assert keys == 2


def test_oversized_and_empty_files_are_not_retried(app):
    store = MemoryStore(
        "mailbox",
        {"inbox/big.eml": b"Subject: big\r\n\r\nno", "inbox/empty.eml": b""},
        sizes={"inbox/big.eml": MAX_OBJECT_BYTES + 1, "inbox/empty.eml": 0},
    )
    db = app.state.SessionLocal()
    try:
        first = pull_once(db, app.state.settings, store)
        second = pull_once(db, app.state.settings, store)
        count = db.scalar(select(func.count()).select_from(Message))
    finally:
        db.close()
    assert first.abandoned == 2
    assert first.imported == 0
    assert second.skipped == 2
    assert count == 0
    assert store.gets == 0


def test_download_errors_retry_then_stop(app):
    store = MemoryStore(
        "mailbox",
        {"inbox/flaky.eml": _raw("Flaky", "flaky@example.com")},
        errors={"inbox/flaky.eml": RuntimeError("slow down")},
    )
    db = app.state.SessionLocal()
    try:
        for _ in range(MAX_PULL_ATTEMPTS):
            result = pull_once(db, app.state.settings, store)
            assert result.failed == 1 or result.abandoned == 1
        last = pull_once(db, app.state.settings, store)
        count = db.scalar(select(func.count()).select_from(Message))
    finally:
        db.close()
    assert store.gets == MAX_PULL_ATTEMPTS
    assert last.failed == 0
    assert last.skipped == 1
    assert count == 0


def test_unconfigured_bucket_does_not_invent_mail(app):
    db = app.state.SessionLocal()
    try:
        result = pull_once(db, app.state.settings, None)
        count = db.scalar(select(func.count()).select_from(Message))
    finally:
        db.close()
    assert result.configured is False
    assert result.error
    assert count == 0
