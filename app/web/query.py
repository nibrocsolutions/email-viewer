"""Mailbox filters shared by the list and the open message."""

from __future__ import annotations

from urllib.parse import urlencode

from app.constants import BOXES, PAGE_SIZE

BOX_LABELS = dict(BOXES)


def clean_box(value: str | None) -> str:
    if value in BOX_LABELS and value != "inbox":
        return value
    return "inbox"


def clean_query(value: str | None) -> str:
    return (value or "").strip()[:200]


def clean_page(value: str | None) -> int:
    try:
        page = int(value or "1")
    except (TypeError, ValueError):
        return 1
    if page < 1:
        return 1
    return min(page, 10_000)


def list_href(box: str, query: str, page: int = 1) -> str:
    params: dict[str, str] = {}
    if box != "inbox":
        params["box"] = box
    if query:
        params["q"] = query
    if page > 1:
        params["page"] = str(page)
    if not params:
        return "/"
    return "/?" + urlencode(params)


def message_href(message_id: str, box: str, query: str, page: int, *, view: str | None = None) -> str:
    params: dict[str, str] = {}
    if box != "inbox":
        params["box"] = box
    if query:
        params["q"] = query
    if page > 1:
        params["page"] = str(page)
    if view == "text":
        params["view"] = "text"
    base = f"/m/{message_id}"
    if not params:
        return base
    return base + "?" + urlencode(params)


def like_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


__all__ = ["PAGE_SIZE", "BOX_LABELS"]
