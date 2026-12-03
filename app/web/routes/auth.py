"""Sign in and sign out."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from app.security import clear_login_failure, login_blocked, password_matches, record_login_failure, safe_next
from app.web.deps import current_user, flash, get_db, go, posted, redirect
from app.web.rendering import render

router = APIRouter()
EMAIL_COOKIE = "mail_email"
EMAIL_MAX_AGE = 365 * 24 * 60 * 60


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db) is not None:
        return redirect("/")
    nxt = safe_next(request.query_params.get("next"))
    remembered = remembered_email(request)
    return render(request, db, "login.html", next_url=nxt, remembered_email=remembered, remember=bool(remembered))


@router.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):
    form = await posted(request)
    email = str(form.get("email") or "").strip().lower()
    password = str(form.get("password") or "")
    nxt = safe_next(str(form.get("next") or "/"))
    remember = str(form.get("remember") or "").strip().lower() in {"1", "true", "on", "yes"}
    if login_blocked(email):
        flash(request, "Too many tries. Wait a few minutes and try again.", "error")
        return finish_login(redirect("/login"), request, email, remember)
    user = db.scalar(select(User).where(User.email == email, User.active.is_(True)))
    if not password_matches(password, user.password_hash if user else None):
        record_login_failure(email)
        flash(request, "That email or password is not right.", "error")
        return finish_login(redirect("/login"), request, email, remember)
    clear_login_failure(email)
    request.session["uid"] = user.id
    return finish_login(go(nxt), request, email, remember)


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)):
    await posted(request)
    request.session.clear()
    return redirect("/login")


def remembered_email(request: Request) -> str:
    return clean_email(request.cookies.get(EMAIL_COOKIE) or "")


def clean_email(value: str) -> str:
    text = value.strip().lower()
    if not text or len(text) > 320 or any(char.isspace() for char in text):
        return ""
    if text.count("@") != 1:
        return ""
    local, domain = text.split("@")
    if not local or "." not in domain or any(ord(char) < 32 for char in text):
        return ""
    return text


def finish_login(response, request: Request, email: str, remember: bool):
    secure = bool(request.app.state.settings.secure_cookies)
    kept = clean_email(email)
    if remember and kept:
        response.set_cookie(
            EMAIL_COOKIE,
            kept,
            max_age=EMAIL_MAX_AGE,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/",
        )
    elif not remember:
        response.delete_cookie(EMAIL_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
    return response
