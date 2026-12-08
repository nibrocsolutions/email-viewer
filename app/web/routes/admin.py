"""Pull schedule and the last pull."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.constants import INTERVAL_MINUTES, interval_phrase
from app.formatting import as_utc
from app.mail.connection import (
    BucketFormError,
    connection_view,
    effective_settings,
    save_bucket,
    settle_pull_notice,
)
from app.mail.notify import AlertFormError, NotifyError, inbox_click, save_alert, send_ntfy
from app.mail.pull import get_setting, pull_once, reschedule
from app.mail.store import open_store
from app.web.deps import flash, get_db, posted, redirect, require_user
from app.web.rendering import render

router = APIRouter()


def resolve_store(request: Request, db):
    override = getattr(request.app.state, "store_override", None)
    if override is not None:
        return override
    return open_store(effective_settings(db, request.app.state.settings))


@router.get("/admin")
def admin_page(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    row = get_setting(db)
    connection = connection_view(db, request.app.state.settings)
    settle_pull_notice(row, connection["configured"])
    return render(
        request,
        db,
        "admin.html",
        active="admin",
        setting=row,
        phrase=interval_phrase(row.pull_interval_minutes),
        pulling=_pulling(row),
        connection=connection,
        alert=_alert_view(row),
    )


@router.post("/admin/interval")
async def save_interval(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    form = await posted(request)
    try:
        minutes = int(str(form.get("interval") or ""))
    except ValueError:
        minutes = 0
    if minutes not in INTERVAL_MINUTES:
        flash(request, "Choose one of the schedules in the list.", "error")
        return redirect("/admin")
    row = get_setting(db)
    row.pull_interval_minutes = minutes
    row.next_pull_at = reschedule(row.last_pull_finished_at, minutes)
    db.commit()
    request.state.db_done = True
    phrase = interval_phrase(minutes)
    flash(request, f"Mail is pulled {phrase}.")
    if request.app.state.settings.schedule_pulls:
        request.app.state.scheduler.nudge()
    return redirect("/admin")


@router.post("/admin/pull")
async def pull_now(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    await posted(request)
    settings = request.app.state.settings
    if settings.schedule_pulls:
        request.app.state.scheduler.request_pull()
        flash(request, "Pull started. This page updates while it runs.")
        return redirect("/admin")
    result = pull_once(db, settings, resolve_store(request, db))
    if result.error:
        flash(request, result.error, "error")
    elif not result.configured:
        flash(request, "S3 is not configured.", "error")
    else:
        flash(
            request,
            f"Imported {result.imported}, skipped {result.skipped} already pulled, failed {result.failed}.",
        )
    return redirect("/admin")


def _pulling(row) -> bool:
    if row.pull_in_progress:
        return True
    if row.next_pull_at is None:
        return False
    return as_utc(row.next_pull_at) <= datetime.now(timezone.utc) and bool(row.pull_requested)


@router.post("/admin/bucket")
async def save_bucket_settings(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    form = await posted(request)
    try:
        message = save_bucket(db, request.app.state.settings, form)
    except BucketFormError as exc:
        flash(request, exc.message, "error")
        return redirect("/admin")
    db.commit()
    request.state.db_done = True
    flash(request, message)
    if request.app.state.settings.schedule_pulls:
        request.app.state.scheduler.nudge()
    return redirect("/admin")


@router.post("/admin/alert")
async def save_alert_settings(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    form = await posted(request)
    try:
        message = save_alert(db, form)
    except AlertFormError as exc:
        flash(request, exc.message, "error")
        return redirect("/admin")
    db.commit()
    request.state.db_done = True
    flash(request, message)
    return redirect("/admin")


@router.post("/admin/alert/test")
async def send_test_alert(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    await posted(request)
    row = get_setting(db)
    if not (row.alert_url or "").strip():
        flash(request, "Save an ntfy topic first.", "error")
        return redirect("/admin")
    try:
        send_ntfy(
            row.alert_url,
            row.alert_token or "",
            "Mail",
            "This is a test. New mail will show up here after a pull.",
            click=inbox_click(request.app.state.settings.app_base_url),
        )
    except NotifyError as exc:
        row.last_alert_error = exc.message
        db.commit()
        request.state.db_done = True
        flash(request, exc.message, "error")
        return redirect("/admin")
    row.last_alert_error = ""
    row.last_alert_at = datetime.now(timezone.utc)
    db.commit()
    request.state.db_done = True
    flash(request, "Test alert sent.")
    return redirect("/admin")


def _alert_view(row) -> dict:
    return {
        "url": row.alert_url or "",
        "token_saved": bool(row.alert_token),
        "error": row.last_alert_error or "",
        "sent_at": row.last_alert_at,
    }
