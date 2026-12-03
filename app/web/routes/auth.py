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


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db) is not None:
        return redirect("/")
    nxt = safe_next(request.query_params.get("next"))
    return render(request, db, "login.html", next_url=nxt)


@router.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):
    form = await posted(request)
    email = str(form.get("email") or "").strip().lower()
    password = str(form.get("password") or "")
    nxt = safe_next(str(form.get("next") or "/"))
    if login_blocked(email):
        flash(request, "Too many tries. Wait a few minutes and try again.", "error")
        return redirect("/login")
    user = db.scalar(select(User).where(User.email == email, User.active.is_(True)))
    if not password_matches(password, user.password_hash if user else None):
        record_login_failure(email)
        flash(request, "That email or password is not right.", "error")
        return redirect("/login")
    clear_login_failure(email)
    request.session["uid"] = user.id
    return go(nxt)


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)):
    await posted(request)
    request.session.clear()
    return redirect("/login")
