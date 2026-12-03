"""Dates, names, and sizes shown in the mailbox."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

_URL = re.compile(r"https?://[^\s<>'\"]+")
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_AVATAR_COUNT = 6


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _local(value: datetime, tz_name: str) -> datetime:
    try:
        zone = ZoneInfo(tz_name)
    except Exception:
        zone = ZoneInfo("America/New_York")
    return as_utc(value).astimezone(zone)


def format_list_when(value: datetime | None, tz_name: str, now: datetime | None = None) -> str:
    if value is None:
        return ""
    local = _local(value, tz_name)
    current = _local(now or datetime.now(timezone.utc), tz_name)
    if local.date() == current.date():
        return _clock(local)
    if local.year == current.year:
        return f"{_MONTHS[local.month - 1]} {local.day}"
    return f"{_MONTHS[local.month - 1]} {local.day}, {local.year}"


def format_reader_when(value: datetime | None, tz_name: str) -> str:
    if value is None:
        return ""
    local = _local(value, tz_name)
    zone = local.tzname() or ""
    weekday = _WEEKDAYS[local.weekday()]
    clock = _clock(local)
    stamp = f"{weekday}, {_MONTHS[local.month - 1]} {local.day}, {local.year}, {clock}"
    return f"{stamp} {zone}".strip()


def _clock(local: datetime) -> str:
    hour = local.hour % 12 or 12
    suffix = "AM" if local.hour < 12 else "PM"
    return f"{hour}:{local.minute:02d} {suffix}"


def format_bytes(size: int) -> str:
    value = max(0, int(size))
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB".replace(".0 KB", " KB")
    return f"{value / (1024 * 1024):.1f} MB".replace(".0 MB", " MB")


def sender_label(name: str, email: str) -> str:
    text = (name or "").strip()
    if text:
        return text
    return (email or "").strip() or "Unknown sender"


def initials(name: str, email: str) -> str:
    source = (name or "").strip() or (email or "").strip() or "?"
    parts = [part for part in re.split(r"[\s@._-]+", source) if part]
    if name.strip() and len(parts) >= 2:
        return (parts[0][:1] + parts[1][:1]).upper()
    return source[:1].upper()


def avatar_index(email: str, name: str) -> int:
    seed = (email or name or "?").strip().lower().encode("utf-8")
    digest = hashlib.sha256(seed).digest()
    return digest[0] % _AVATAR_COUNT


def linkify(value: str | None) -> Markup:
    text = "" if value is None else str(value)
    parts: list[str] = []
    last = 0
    for match in _URL.finditer(text):
        parts.append(str(escape(text[last:match.start()])))
        raw = match.group(0)
        trimmed = raw.rstrip(".,);:")
        href = escape(trimmed)
        parts.append(
            f'<a href="{href}" rel="noopener noreferrer" target="_blank">{href}</a>'
        )
        last = match.start() + len(trimmed)
    parts.append(str(escape(text[last:])))
    return Markup("".join(parts))
