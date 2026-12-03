"""Inbox list, message reading, stars, and files."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.constants import PAGE_SIZE
from app.mail.connection import effective_settings
from app.mail.images import ImageRefused, fetch_remote_image
from app.mail.pull import data_file
from app.mail.sanitize import html_has_remote_images, sanitize_html, url_hash
from app.models import Attachment, Message, RemoteImage
from app.security import safe_next
from app.web.deps import flash, get_db, posted, redirect, require_user
from app.web.query import (
    BOX_LABELS,
    clean_box,
    clean_page,
    clean_query,
    like_pattern,
    list_href,
    message_href,
)
from app.web.rendering import render

router = APIRouter()
_ID = re.compile(r"\A[a-f0-9]{32}\Z")
_INLINE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp"}


def _load_message(db: Session, message_id: str) -> Message:
    if not _ID.fullmatch(message_id or ""):
        raise HTTPException(status_code=404)
    message = db.scalar(
        select(Message).where(Message.id == message_id).options(selectinload(Message.attachments))
    )
    if message is None:
        raise HTTPException(status_code=404)
    return message


def _filtered(box: str, query: str):
    stmt = select(Message)
    if box == "unread":
        stmt = stmt.where(Message.is_read.is_(False))
    elif box == "starred":
        stmt = stmt.where(Message.is_starred.is_(True))
    if query:
        pattern = like_pattern(query)
        stmt = stmt.where(
            or_(
                Message.subject.ilike(pattern, escape="\\"),
                Message.from_name.ilike(pattern, escape="\\"),
                Message.from_email.ilike(pattern, escape="\\"),
                Message.to_text.ilike(pattern, escape="\\"),
                Message.snippet.ilike(pattern, escape="\\"),
            )
        )
    return stmt


@router.get("/")
def inbox(
    request: Request,
    box: str | None = None,
    q: str | None = None,
    page: str | None = None,
    db: Session = Depends(get_db),
):
    require_user(request, db)
    chosen = clean_box(box)
    query = clean_query(q)
    number = clean_page(page)
    stmt = _filtered(chosen, query)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    messages = list(
        db.scalars(
            stmt.order_by(Message.sent_at.desc().nulls_last(), Message.pulled_at.desc())
            .offset((number - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).all()
    )
    has_samples = bool(db.scalar(select(Message.id).where(Message.sample.is_(True)).limit(1)))
    configured = effective_settings(db, request.app.state.settings).bucket_configured
    return render(
        request,
        db,
        "mail.html",
        active=chosen,
        box_label=BOX_LABELS[chosen],
        box=chosen,
        q=query,
        page=number,
        messages=messages,
        total=int(total),
        has_more=number * PAGE_SIZE < int(total),
        message=None,
        list_href=list_href(chosen, query, number),
        clear_href=list_href(chosen, "", 1),
        older_href=list_href(chosen, query, number + 1),
        newer_href=list_href(chosen, query, number - 1),
        has_samples=has_samples and not configured,
        setting=None,
    )


@router.get("/m/{message_id}")
def read_message(
    message_id: str,
    request: Request,
    box: str | None = None,
    q: str | None = None,
    page: str | None = None,
    view: str | None = None,
    db: Session = Depends(get_db),
):
    require_user(request, db)
    message = _load_message(db, message_id)
    chosen = clean_box(box)
    query = clean_query(q)
    number = clean_page(page)
    plain = view == "text"
    purpose = (request.headers.get("sec-purpose") or request.headers.get("purpose") or "").lower()
    if "prefetch" not in purpose and not message.is_read:
        message.is_read = True
    stmt = _filtered(chosen, query)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    messages = list(
        db.scalars(
            stmt.order_by(Message.sent_at.desc().nulls_last(), Message.pulled_at.desc())
            .offset((number - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).all()
    )
    inline = {}
    for item in message.attachments:
        if item.content_id and item.content_type in _INLINE_TYPES:
            inline[item.content_id] = item.id
            inline[item.content_id.lower()] = item.id
    seen_remote: set[str] = set()

    def register_remote(url: str) -> str:
        digest = url_hash(url)
        if digest in seen_remote:
            return digest
        seen_remote.add(digest)
        return _register_remote(db, message, url)

    body_html = sanitize_html(
        message.html_body,
        message_id=message.id,
        inline=inline,
        show_images=message.show_images,
        register_remote=register_remote,
    )
    here = message_href(message.id, chosen, query, number, view="text" if plain else None)
    has_samples = bool(db.scalar(select(Message.id).where(Message.sample.is_(True)).limit(1)))
    configured = effective_settings(db, request.app.state.settings).bucket_configured
    return render(
        request,
        db,
        "mail.html",
        active=chosen,
        box_label=BOX_LABELS[chosen],
        box=chosen,
        q=query,
        page=number,
        messages=messages,
        total=int(total),
        has_more=number * PAGE_SIZE < int(total),
        message=message,
        body_html=body_html,
        plain=plain,
        here=here,
        html_href=message_href(message.id, chosen, query, number),
        text_href=message_href(message.id, chosen, query, number, view="text"),
        back_href=list_href(chosen, query, number),
        list_href=list_href(chosen, query, number),
        clear_href=list_href(chosen, "", 1),
        older_href=list_href(chosen, query, number + 1),
        newer_href=list_href(chosen, query, number - 1),
        has_remote=html_has_remote_images(message.html_body),
        has_samples=has_samples and not configured,
    )


@router.post("/m/{message_id}/star")
async def star(message_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    message = _load_message(db, message_id)
    form = await posted(request)
    message.is_starred = not message.is_starred
    wants_json = "application/json" in request.headers.get("accept", "")
    if wants_json:
        return JSONResponse({"starred": message.is_starred})
    return redirect(safe_next(str(form.get("return") or "/")))


@router.post("/m/{message_id}/unread")
async def mark_unread(message_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    message = _load_message(db, message_id)
    form = await posted(request)
    message.is_read = False
    return redirect(safe_next(str(form.get("return") or "/")))


@router.post("/m/{message_id}/images")
async def images(message_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    message = _load_message(db, message_id)
    form = await posted(request)
    message.show_images = str(form.get("show") or "") == "1"
    return redirect(safe_next(str(form.get("return") or f"/m/{message.id}")))


@router.get("/m/{message_id}/raw")
def raw_message(message_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    message = _load_message(db, message_id)
    path = data_file(request.app.state.settings, message.raw_path)
    if not path.is_file():
        raise HTTPException(status_code=404)
    filename = _download_name(message.subject or "message", ".eml")
    return Response(
        content=path.read_bytes(),
        media_type="message/rfc822",
        headers={
            "Content-Disposition": _disposition("attachment", filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/m/{message_id}/files/{attachment_id}")
def download(message_id: str, attachment_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    attachment = _attachment(db, message_id, attachment_id)
    path = data_file(request.app.state.settings, attachment.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404)
    return Response(
        content=path.read_bytes(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": _disposition("attachment", attachment.filename),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/m/{message_id}/inline/{attachment_id}")
def inline(message_id: str, attachment_id: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    attachment = _attachment(db, message_id, attachment_id)
    if attachment.content_type not in _INLINE_TYPES:
        raise HTTPException(status_code=404)
    path = data_file(request.app.state.settings, attachment.storage_path)
    if not path.is_file():
        raise HTTPException(status_code=404)
    return Response(
        content=path.read_bytes(),
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": "inline",
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/m/{message_id}/remote/{image_hash}")
def remote(message_id: str, image_hash: str, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    message = _load_message(db, message_id)
    if not message.show_images or not re.fullmatch(r"[a-f0-9]{32}", image_hash or ""):
        raise HTTPException(status_code=404)
    row = db.scalar(
        select(RemoteImage).where(RemoteImage.message_id == message.id, RemoteImage.url_hash == image_hash)
    )
    if row is None:
        raise HTTPException(status_code=404)
    cache = data_file(request.app.state.settings, "images")
    try:
        data, kind = fetch_remote_image(row.url, cache)
    except ImageRefused:
        raise HTTPException(status_code=404) from None
    return Response(
        content=data,
        media_type=kind,
        headers={
            "Content-Disposition": "inline",
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _register_remote(db: Session, message: Message, url: str) -> str:
    digest = url_hash(url)
    found = db.scalar(
        select(RemoteImage).where(RemoteImage.message_id == message.id, RemoteImage.url_hash == digest)
    )
    if found is None:
        from app.db import new_id

        db.add(RemoteImage(id=new_id(), message_id=message.id, url_hash=digest, url=url))
    return digest


def _attachment(db: Session, message_id: str, attachment_id: str) -> Attachment:
    if not _ID.fullmatch(message_id or "") or not _ID.fullmatch(attachment_id or ""):
        raise HTTPException(status_code=404)
    attachment = db.get(Attachment, attachment_id)
    if attachment is None or attachment.message_id != message_id:
        raise HTTPException(status_code=404)
    return attachment


def _download_name(subject: str, suffix: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._ -]", "", subject).strip()[:80] or "message"
    if not text.lower().endswith(suffix):
        text += suffix
    return text


def _disposition(kind: str, filename: str) -> str:
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode() or "file"
    ascii_name = ascii_name.replace('"', "")
    return f'{kind}; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'
