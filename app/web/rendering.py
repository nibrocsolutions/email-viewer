"""HTML rendering and chrome."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import Request
from jinja2 import pass_context
from markupsafe import Markup, escape
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.templating import Jinja2Templates

from app.constants import BOXES, INTERVAL_CHOICES
from app.formatting import (
    avatar_index,
    format_bytes,
    format_list_when,
    format_reader_when,
    initials,
    linkify,
    sender_label,
)
from app.mail.connection import effective_settings
from app.models import Message
from app.security import ensure_csrf
from app.web.deps import current_user
from app.web.query import message_href

APP_DIR = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


def _asset_version() -> str:
    digest = hashlib.sha256()
    static = APP_DIR / "static"
    for relative in ("css/app.css", "js/app.js", "favicon.svg"):
        digest.update(relative.encode())
        digest.update((static / relative).read_bytes())
    return digest.hexdigest()[:12]


ASSET_VERSION = _asset_version()


@pass_context
def _csrf_field(context) -> Markup:
    token = context.get("csrf_token") or ""
    return Markup(f'<input type="hidden" name="csrf_token" value="{escape(token)}">')


def _list_when(value, tz_name: str = "America/New_York") -> str:
    return format_list_when(value, tz_name or "America/New_York")


def _reader_when(value, tz_name: str = "America/New_York") -> str:
    return format_reader_when(value, tz_name or "America/New_York")


templates.env.filters["list_when"] = _list_when
templates.env.filters["reader_when"] = _reader_when
templates.env.filters["bytes"] = format_bytes
templates.env.filters["linkify"] = linkify
templates.env.globals.update(
    {
        "csrf": _csrf_field,
        "asset_version": ASSET_VERSION,
        "BOXES": BOXES,
        "INTERVAL_CHOICES": INTERVAL_CHOICES,
        "sender_label": sender_label,
        "initials": initials,
        "avatar_index": avatar_index,
        "message_href": message_href,
    }
)


def pop_flash(request: Request) -> list[dict]:
    items = list(request.session.get("flash") or [])
    if "flash" in request.session:
        del request.session["flash"]
    return items


def mail_counts(db: Session) -> dict[str, int]:
    total = db.scalar(select(func.count()).select_from(Message)) or 0
    unread = db.scalar(select(func.count()).select_from(Message).where(Message.is_read.is_(False))) or 0
    starred = db.scalar(select(func.count()).select_from(Message).where(Message.is_starred.is_(True))) or 0
    return {"inbox": int(total), "unread": int(unread), "starred": int(starred)}


def render(request: Request, db: Session, name: str, status_code: int = 200, **context):
    user = current_user(request, db)
    settings = request.app.state.settings
    payload = {
        "request": request,
        "csrf_token": ensure_csrf(request),
        "user": user,
        "counts": mail_counts(db) if user is not None else {"inbox": 0, "unread": 0, "starred": 0},
        "timezone": settings.timezone,
        "flash": pop_flash(request),
        "bucket_configured": effective_settings(db, settings).bucket_configured,
    }
    payload.update(context)
    return templates.TemplateResponse(request, name, payload, status_code=status_code)
