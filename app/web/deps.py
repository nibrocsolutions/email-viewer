"""Request dependencies."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session
from starlette.responses import RedirectResponse

from app.errors import AuthRedirect
from app.models import User
from app.security import safe_next


def get_db(request: Request) -> Iterator[Session]:
    db = request.app.state.SessionLocal()
    request.state.db = db
    try:
        yield db
    except Exception:
        if not getattr(request.state, "db_done", False):
            db.rollback()
            request.state.db_done = True
        raise
    else:
        if not getattr(request.state, "db_done", False):
            db.commit()
            request.state.db_done = True
    finally:
        db.close()


def current_user(request: Request, db: Session) -> User | None:
    uid = request.session.get("uid")
    if not isinstance(uid, str):
        return None
    user = db.get(User, uid)
    if user is None or not user.active:
        if "uid" in request.session:
            request.session.pop("uid", None)
        return None
    return user


def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if user is None:
        target = request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query}"
        raise AuthRedirect(target)
    return user


def flash(request: Request, message: str, level: str = "ok") -> None:
    if level not in {"ok", "warn", "error"}:
        level = "ok"
    items = list(request.session.get("flash") or [])
    items.append({"level": level, "message": message[:500]})
    request.session["flash"] = items


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(safe_next(url) if url.startswith("/") else "/", status_code=303)


def go(url: str) -> RedirectResponse:
    if not url.startswith("/"):
        url = "/"
    return RedirectResponse(url, status_code=303)


async def posted(request: Request):
    from app.security import assert_csrf

    form = await request.form(max_files=0, max_fields=20, max_part_size=64 * 1024)
    assert_csrf(request, str(form.get("csrf_token") or ""))
    return form
