"""Read a raw RFC 5322 message, the form Amazon SES writes into S3."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime, parseaddr
from html import unescape


class PermanentMailError(Exception):
    """The object will never become a readable message. Do not retry it."""


@dataclass
class ParsedAttachment:
    filename: str
    content_type: str
    data: bytes
    content_id: str | None
    inline: bool


@dataclass
class ParsedMessage:
    message_id: str | None
    subject: str
    from_name: str
    from_email: str
    to_text: str
    cc_text: str
    reply_to: str
    sent_at: datetime | None
    text_body: str
    html_body: str
    snippet: str
    attachments: list[ParsedAttachment] = field(default_factory=list)


def parse_email(raw: bytes) -> ParsedMessage:
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    if not raw.strip():
        raise PermanentMailError("The file is empty.")
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
    except Exception as exc:
        raise PermanentMailError("The file could not be read as email.") from exc
    if not _looks_like_mail(message):
        raise PermanentMailError("The file is not an email.")

    text_body = ""
    html_body = ""
    attachments: list[ParsedAttachment] = []
    for index, part in enumerate(message.walk()):
        if index > 200:
            break
        if part.get_content_maintype() == "multipart":
            continue
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()
        content_id = _normalize_cid(part.get("Content-ID"))
        content_type = part.get_content_type()
        is_body = disposition != "attachment" and not filename and not content_id
        if is_body and content_type == "text/plain" and not text_body:
            text_body = _part_text(part)
            continue
        if is_body and content_type == "text/html" and not html_body:
            html_body = _part_text(part)
            continue
        if content_type.startswith("text/") and disposition != "attachment" and not filename and not content_id:
            continue
        data = _part_bytes(part)
        if not data and not filename and not content_id:
            continue
        subtype = part.get_content_subtype() or "bin"
        inline = bool(content_id) and (disposition == "inline" or content_type.startswith("image/"))
        attachments.append(
            ParsedAttachment(
                filename=_safe_filename(filename, f"attachment.{subtype}"),
                content_type=content_type[:200] or "application/octet-stream",
                data=data,
                content_id=content_id,
                inline=inline,
            )
        )

    text_body = text_body[:500_000]
    html_body = html_body[:1_000_000]
    if not text_body and html_body:
        text_body = _strip_html(html_body)[:500_000]
    name, email = parseaddr(str(message.get("from") or ""))
    subject = re.sub(r"\s+", " ", str(message.get("subject") or "")).strip()[:500] or "(no subject)"
    return ParsedMessage(
        message_id=_normalize_message_id(message.get("message-id")),
        subject=subject,
        from_name=(name or "").strip()[:500],
        from_email=(email or "").strip()[:500],
        to_text=_format_addresses(message.get_all("to"))[:4000],
        cc_text=_format_addresses(message.get_all("cc"))[:4000],
        reply_to=_format_addresses(message.get_all("reply-to"))[:1000],
        sent_at=_parse_date(message.get("date")),
        text_body=text_body,
        html_body=html_body,
        snippet=_snippet(text_body, html_body),
        attachments=attachments,
    )


def _looks_like_mail(message) -> bool:
    return any(message.get(name) for name in ("from", "subject", "date", "message-id", "received", "to"))


def _normalize_message_id(value) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1].strip()
    return text[:900] or None


def _normalize_cid(value) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if text.lower().startswith("cid:"):
        text = text[4:].strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1].strip()
    return text[:500] or None


def _parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(str(value))
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_addresses(headers) -> str:
    if not headers:
        return ""
    parts: list[str] = []
    for name, addr in getaddresses([str(item) for item in headers]):
        name = (name or "").strip()
        addr = (addr or "").strip()
        if name and addr:
            parts.append(f"{name} <{addr}>")
        elif addr:
            parts.append(addr)
        elif name:
            parts.append(name)
    return ", ".join(parts)


def _part_text(part) -> str:
    try:
        content = part.get_content()
    except Exception:
        content = part.get_payload(decode=True)
    if isinstance(content, str):
        return content
    if isinstance(content, bytes):
        charset = part.get_content_charset() or "utf-8"
        return content.decode(charset, errors="replace")
    return ""


def _part_bytes(part) -> bytes:
    try:
        content = part.get_content()
    except Exception:
        content = part.get_payload(decode=True)
    if isinstance(content, bytes):
        return content
    if isinstance(content, str):
        charset = part.get_content_charset() or "utf-8"
        return content.encode(charset, errors="replace")
    return b""


def _safe_filename(name: str | None, fallback: str) -> str:
    if not name:
        return fallback
    text = str(name).replace("\\", "/").split("/")[-1]
    text = re.sub(r"[^A-Za-z0-9._ -]", "_", text).strip("._ ")
    return (text[:180] or fallback)


def _strip_html(html: str) -> str:
    text = re.sub(r"(?is)<(script|style)\b.*?>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _snippet(text: str, html: str) -> str:
    source = text.strip() if text.strip() else _strip_html(html)
    source = re.sub(r"\s+", " ", source).strip()
    if len(source) > 180:
        return source[:179].rstrip() + "…"
    return source
