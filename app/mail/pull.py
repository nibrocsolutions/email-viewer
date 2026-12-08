"""Download new S3 objects and remember every key that has been handled."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.constants import (
    DEFAULT_INTERVAL_MINUTES,
    INTERVAL_MINUTES,
    MAX_IMPORTS_PER_RUN,
    MAX_OBJECT_BYTES,
    MAX_PULL_ATTEMPTS,
)
from app.db import new_id
from app.formatting import as_utc
from app.mail.parse import PermanentMailError, parse_email
from app.models import Attachment, Message, PulledKey, PullFailure, Setting

log = logging.getLogger("mail.pull")
UNCONFIGURED_ERROR = "No bucket is set. Enter it on the Admin page."
OLD_UNCONFIGURED_ERROR = "S3_BUCKET is not set. Add it to the environment and restart the app."


def is_unconfigured_error(message: str) -> bool:
    text = (message or "").strip()
    if text in {UNCONFIGURED_ERROR, OLD_UNCONFIGURED_ERROR}:
        return True
    lowered = text.lower()
    return "s3_bucket is not set" in lowered and "restart" in lowered


@dataclass
class PullResult:
    configured: bool
    found: int = 0
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    abandoned: int = 0
    remaining: int = 0
    error: str | None = None
    subjects: list[str] = field(default_factory=list)


@dataclass
class IngestResult:
    outcome: str
    message: Message | None = None


def get_setting(db: Session) -> Setting:
    row = db.get(Setting, 1)
    if row is None:
        row = Setting(id=1, pull_interval_minutes=DEFAULT_INTERVAL_MINUTES)
        db.add(row)
        db.flush()
    if row.pull_interval_minutes not in INTERVAL_MINUTES:
        row.pull_interval_minutes = DEFAULT_INTERVAL_MINUTES
    return row


def pull_once(db: Session, settings: Settings, store) -> PullResult:
    result = PullResult(configured=store is not None)
    now = datetime.now(timezone.utc)
    row = get_setting(db)
    row.pull_in_progress = True
    row.pull_requested = False
    row.last_pull_started_at = now
    row.last_pull_error = ""
    db.commit()
    try:
        if store is None:
            result.error = UNCONFIGURED_ERROR
        else:
            _pull_store(db, settings, store, result)
    except Exception as exc:
        log.exception("pull failed")
        db.rollback()
        result.error = clean_error(exc)
    finally:
        _finish(db, result)
    if result.imported > 0:
        _notify_new_mail(db, settings, result)
    return result


def ingest_bytes(
    db: Session,
    settings: Settings,
    *,
    bucket: str,
    key: str,
    raw: bytes,
    modified: datetime | None = None,
    sample: bool = False,
) -> IngestResult:
    existing = db.scalar(select(PulledKey).where(PulledKey.bucket == bucket, PulledKey.object_key == key))
    if existing is not None:
        return IngestResult("skipped")
    try:
        parsed = parse_email(raw)
    except PermanentMailError as exc:
        _remember(db, bucket=bucket, key=key, outcome="abandoned", note=str(exc)[:300])
        db.commit()
        return IngestResult("abandoned")

    if parsed.message_id:
        duplicate = db.scalar(select(Message.id).where(Message.message_id_header == parsed.message_id))
        if duplicate is not None:
            _remember(db, bucket=bucket, key=key, outcome="duplicate", message_id=duplicate, note="Same Message-ID")
            db.commit()
            return IngestResult("duplicate")

    message_id = new_id()
    sent_at = parsed.sent_at or (_as_modified(modified) if modified else None) or datetime.now(timezone.utc)
    raw_relative = f"raw/{message_id}.eml"
    written: list[Path] = []
    root = Path(settings.data_dir)
    try:
        message = Message(
            id=message_id,
            s3_bucket=bucket,
            s3_key=key,
            message_id_header=parsed.message_id,
            subject=parsed.subject,
            from_name=parsed.from_name,
            from_email=parsed.from_email,
            to_text=parsed.to_text,
            cc_text=parsed.cc_text,
            reply_to=parsed.reply_to,
            sent_at=sent_at,
            pulled_at=datetime.now(timezone.utc),
            snippet=parsed.snippet,
            text_body=parsed.text_body,
            html_body=parsed.html_body,
            has_attachments=bool(parsed.attachments),
            sample=sample,
            size_bytes=len(raw),
            raw_path=raw_relative,
        )
        db.add(message)
        raw_path = _data_path(root, raw_relative)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_bytes(raw)
        written.append(raw_path)
        for item in parsed.attachments:
            attachment_id = new_id()
            relative = f"attachments/{message_id}/{attachment_id}"
            path = _data_path(root, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(item.data)
            written.append(path)
            db.add(
                Attachment(
                    id=attachment_id,
                    message_id=message_id,
                    filename=item.filename,
                    content_type=item.content_type,
                    size_bytes=len(item.data),
                    content_id=item.content_id,
                    inline=item.inline,
                    storage_path=relative,
                )
            )
        _clear_failure(db, bucket, key)
        _remember(db, bucket=bucket, key=key, outcome="imported", message_id=message_id)
        db.commit()
        return IngestResult("imported", message)
    except IntegrityError:
        db.rollback()
        _delete_written(written)
        return IngestResult("skipped")
    except Exception:
        db.rollback()
        _delete_written(written)
        raise


def reschedule(last_finished: datetime | None, interval_minutes: int, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if last_finished is None:
        return current
    candidate = as_utc(last_finished) + timedelta(minutes=interval_minutes)
    if candidate < current:
        return current
    return candidate


def clean_error(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        err = response.get("Error") or {}
        code = str(err.get("Code") or "").strip()
        message = str(err.get("Message") or "").strip()
        text = ": ".join(part for part in (code, message) if part)
        if text:
            return text[:400]
    text = str(exc).strip() or type(exc).__name__
    return text[:400]


def data_file(settings: Settings, relative: str) -> Path:
    return _data_path(Path(settings.data_dir), relative)


def _pull_store(db: Session, settings: Settings, store, result: PullResult) -> None:
    listed = store.list_objects()
    known = set(
        db.scalars(select(PulledKey.object_key).where(PulledKey.bucket == store.bucket)).all()
    )
    fresh = [item for item in listed if item.key not in known]
    result.found = len(listed)
    result.skipped = len(listed) - len(fresh)
    batch = fresh[:MAX_IMPORTS_PER_RUN]
    result.remaining = max(0, len(fresh) - len(batch))
    for item in batch:
        if item.size > MAX_OBJECT_BYTES:
            _remember(
                db,
                bucket=store.bucket,
                key=item.key,
                outcome="abandoned",
                note="Larger than 40 MB",
            )
            db.commit()
            result.abandoned += 1
            continue
        if item.size <= 0:
            _remember(db, bucket=store.bucket, key=item.key, outcome="abandoned", note="Empty file")
            db.commit()
            result.abandoned += 1
            continue
        try:
            raw = store.get_object(item.key)
            if len(raw) > MAX_OBJECT_BYTES:
                raise PermanentMailError("The file is larger than 40 MB.")
            outcome = ingest_bytes(
                db,
                settings,
                bucket=store.bucket,
                key=item.key,
                raw=raw,
                modified=item.modified,
            )
        except PermanentMailError as exc:
            db.rollback()
            _remember(db, bucket=store.bucket, key=item.key, outcome="abandoned", note=str(exc)[:300])
            db.commit()
            result.abandoned += 1
            continue
        except Exception as exc:
            db.rollback()
            attempts = _note_failure(db, store.bucket, item.key, clean_error(exc))
            db.commit()
            if attempts >= MAX_PULL_ATTEMPTS:
                _remember(
                    db,
                    bucket=store.bucket,
                    key=item.key,
                    outcome="abandoned",
                    note="Gave up after repeated download errors",
                )
                _clear_failure(db, store.bucket, item.key)
                db.commit()
                result.abandoned += 1
            else:
                result.failed += 1
            continue
        if outcome.outcome == "imported":
            result.imported += 1
            if outcome.message is not None and len(result.subjects) < 20:
                result.subjects.append(_alert_line(outcome.message))
        elif outcome.outcome == "abandoned":
            result.abandoned += 1
        else:
            result.skipped += 1
    log.info(
        "pull found=%s imported=%s skipped=%s failed=%s abandoned=%s remaining=%s",
        result.found,
        result.imported,
        result.skipped,
        result.failed,
        result.abandoned,
        result.remaining,
    )


def _finish(db: Session, result: PullResult) -> None:
    try:
        db.rollback()
    except Exception:
        log.exception("could not reset the session after a pull")
        return
    now = datetime.now(timezone.utc)
    row = get_setting(db)
    db.refresh(row)
    interval = row.pull_interval_minutes if row.pull_interval_minutes in INTERVAL_MINUTES else DEFAULT_INTERVAL_MINUTES
    requested = row.pull_requested
    if result.error:
        # A bad credential or a missing bucket must wait out the schedule.
        # Keeping the old due time would pull again every few seconds.
        row.next_pull_at = now + timedelta(minutes=interval)
        row.pull_requested = False
    elif result.remaining > 0 or requested:
        row.next_pull_at = now
        if result.remaining == 0:
            row.pull_requested = False
    else:
        row.next_pull_at = now + timedelta(minutes=interval)
        row.pull_requested = False
    row.pull_in_progress = False
    row.last_pull_finished_at = now
    row.last_pull_error = result.error or ""
    row.last_found = result.found
    row.last_imported = result.imported
    row.last_skipped = result.skipped
    row.last_failed = result.failed
    row.last_abandoned = result.abandoned
    db.commit()


def _alert_line(message: Message) -> str:
    from app.formatting import sender_label

    who = sender_label(message.from_name, message.from_email).replace("\n", " ").strip() or "Unknown sender"
    subject = (message.subject or "(no subject)").replace("\n", " ").strip() or "(no subject)"
    return f"{who} — {subject}"[:180]


def _notify_new_mail(db: Session, settings: Settings, result: PullResult) -> None:
    from app.mail.notify import NotifyError, alert_text, inbox_click, send_ntfy

    try:
        row = get_setting(db)
        url = (row.alert_url or "").strip()
        if not url:
            return
        title, body = alert_text(result.imported, result.subjects)
        send_ntfy(url, row.alert_token or "", title, body, click=inbox_click(settings.app_base_url))
        row.last_alert_error = ""
        row.last_alert_at = datetime.now(timezone.utc)
        db.commit()
    except NotifyError as exc:
        log.warning("new mail alert failed")
        _record_alert_error(db, exc.message)
    except Exception:
        log.exception("new mail alert failed")
        _record_alert_error(db, "The alert could not be sent.")


def _record_alert_error(db: Session, message: str) -> None:
    try:
        db.rollback()
        row = get_setting(db)
        row.last_alert_error = message[:300]
        db.commit()
    except Exception:
        log.exception("could not record the alert error")


def _remember(db: Session, *, bucket: str, key: str, outcome: str, message_id: str | None = None, note: str = "") -> None:
    already = db.scalar(select(PulledKey.id).where(PulledKey.bucket == bucket, PulledKey.object_key == key))
    if already is not None:
        return
    db.add(
        PulledKey(
            id=new_id(),
            bucket=bucket,
            object_key=key,
            message_id=message_id,
            outcome=outcome,
            note=note[:300],
            pulled_at=datetime.now(timezone.utc),
        )
    )


def _note_failure(db: Session, bucket: str, key: str, message: str) -> int:
    row = db.scalar(select(PullFailure).where(PullFailure.bucket == bucket, PullFailure.object_key == key))
    now = datetime.now(timezone.utc)
    if row is None:
        row = PullFailure(
            id=new_id(),
            bucket=bucket,
            object_key=key,
            attempts=1,
            last_error=message[:400],
            updated_at=now,
        )
        db.add(row)
        return 1
    row.attempts += 1
    row.last_error = message[:400]
    row.updated_at = now
    return row.attempts


def _clear_failure(db: Session, bucket: str, key: str) -> None:
    row = db.scalar(select(PullFailure).where(PullFailure.bucket == bucket, PullFailure.object_key == key))
    if row is not None:
        db.delete(row)


def _as_modified(value: datetime) -> datetime:
    return as_utc(value)


def _data_path(root: Path, relative: str) -> Path:
    if not relative or relative.startswith(("/", "\\")) or ".." in Path(relative).parts:
        raise ValueError("refusing a path outside the data directory")
    base = root.resolve()
    path = (base / relative).resolve()
    if path != base and base not in path.parents:
        raise ValueError("refusing a path outside the data directory")
    return path


def _delete_written(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("could not remove %s", path.name)
