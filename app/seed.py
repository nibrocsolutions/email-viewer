"""Create the admin account and, when asked, a few sample messages."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db import new_id
from app.mail.pull import get_setting, ingest_bytes
from app.mail.samples import sample_objects
from app.mail.store import MemoryStore
from app.models import Message, User
from app.security import hash_password, password_matches

log = logging.getLogger("mail.seed")

SAMPLE_BUCKET = "sample-mail"


def seed(app) -> None:
    settings = app.state.settings
    db = app.state.SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == settings.admin_email))
        if user is None:
            user = User(
                id=new_id(),
                email=settings.admin_email,
                name=settings.admin_name,
                password_hash=hash_password(settings.admin_password),
                active=True,
            )
            db.add(user)
        else:
            user.active = True
            user.name = settings.admin_name
            if not password_matches(settings.admin_password, user.password_hash):
                user.password_hash = hash_password(settings.admin_password)
        for other in db.scalars(select(User).where(User.email != settings.admin_email)).all():
            other.active = False
        row = get_setting(db)
        if row.next_pull_at is None:
            row.next_pull_at = datetime.now(timezone.utc)
        if row.pull_in_progress:
            row.pull_in_progress = False
        db.commit()
        if settings.seed_demo and not settings.s3_bucket:
            count = db.scalar(select(func.count()).select_from(Message)) or 0
            if count == 0:
                _load_samples(db, settings)
    except Exception:
        db.rollback()
        log.exception("startup setup failed")
        raise
    finally:
        db.close()


def _load_samples(db, settings) -> None:
    store = MemoryStore(SAMPLE_BUCKET, sample_objects())
    for item in store.list_objects():
        raw = store.get_object(item.key)
        result = ingest_bytes(
            db,
            settings,
            bucket=store.bucket,
            key=item.key,
            raw=raw,
            modified=item.modified,
            sample=True,
        )
        if result.message is None:
            continue
        if result.message.message_id_header == "invoice.1842@harbor.example":
            result.message.is_read = True
        if result.message.message_id_header == "pier.sample@jonah.example":
            result.message.is_starred = True
        db.commit()
    log.info("sample messages loaded")
