"""Raw SES messages become subjects, bodies, and attachments."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.formatting import format_list_when, format_reader_when
from app.mail.parse import parse_email
from app.mail.pull import reschedule
from app.mail.samples import sample_objects


def test_encoded_headers_and_plain_body():
    raw = (
        b"Subject: =?utf-8?q?Caf=C3=A9_menu?=\r\n"
        b"From: =?utf-8?q?Jos=C3=A9?= <jose@example.com>\r\n"
        b"To: rob@example.com\r\n"
        b"Date: Thu, 03 Dec 2026 16:00:00 -0500\r\n"
        b"Message-ID: <cafe@example.com>\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n"
        b"\r\n"
        b"See you at 5.\r\n"
    )
    parsed = parse_email(raw)
    assert parsed.subject == "Café menu"
    assert parsed.from_name == "José"
    assert parsed.from_email == "jose@example.com"
    assert parsed.message_id == "cafe@example.com"
    assert "See you at 5." in parsed.text_body
    assert parsed.sent_at == datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)


def test_sample_messages_keep_html_attachment_and_inline_image():
    objects = sample_objects(datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc))
    invoice = parse_email(objects["sample/invoice.eml"])
    pier = parse_email(objects["sample/pier.eml"])
    assert invoice.subject == "Invoice 1842 from Harbor Supply"
    assert "Invoice" in invoice.html_body
    assert "<script>" in invoice.html_body
    assert invoice.attachments[0].filename == "invoice-1842.txt"
    assert any(item.content_id == "seal@sample" and item.inline for item in pier.attachments)
    assert pier.attachments[0].data.startswith(b"\x89PNG")


def test_hidden_remote_images_do_not_leave_a_broken_picture():
    from app.mail.sanitize import sanitize_html

    html = (
        '<p>Hi</p><img src="https://images.example/a.png" alt="Harbor Supply">'
        '<img src="cid:seal@sample" alt="Seal">'
    )
    shown = str(
        sanitize_html(
            html,
            message_id="abc",
            inline={"seal@sample": "a" * 32},
            show_images=False,
        )
    )
    assert "Harbor Supply" not in shown
    assert "images.example" not in shown
    assert f'/m/abc/inline/{"a" * 32}' in shown
    assert shown.count("<img") == 1


def test_json_blob_is_not_mail():
    from app.mail.parse import PermanentMailError

    try:
        parse_email(b'{"Type":"Notification","Message":"hello"}')
    except PermanentMailError as exc:
        assert "not an email" in str(exc)
    else:
        raise AssertionError("expected a permanent error")


def test_clock_uses_new_york():
    moment = datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)
    later = moment + timedelta(hours=2)
    assert format_reader_when(moment, "America/New_York") == "Thu, Dec 3, 2026, 4:00 PM EST"
    assert format_list_when(moment, "America/New_York", now=later) == "4:00 PM"
    assert format_list_when(datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc), "America/New_York", now=later) == "Nov 2"


def test_reschedule_pulls_soon_when_the_new_interval_already_passed():
    now = datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)
    last = now - timedelta(minutes=20)
    assert reschedule(last, 15, now) == now
    assert reschedule(last, 1440, now) == last + timedelta(days=1)
    assert reschedule(None, 60, now) == now
