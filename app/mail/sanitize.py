"""Turn stored HTML into something safe to show in the mailbox."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable

import nh3
from markupsafe import Markup

from app.mail.images import url_is_allowed

_TAGS = {
    "a",
    "abbr",
    "b",
    "blockquote",
    "br",
    "caption",
    "center",
    "code",
    "col",
    "colgroup",
    "dd",
    "del",
    "div",
    "dl",
    "dt",
    "em",
    "figcaption",
    "figure",
    "font",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "img",
    "li",
    "ol",
    "p",
    "pre",
    "s",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "u",
    "ul",
}
_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "width", "height"},
    "td": {"colspan", "rowspan", "align", "valign"},
    "th": {"colspan", "rowspan", "align", "valign"},
    "table": {"align", "border"},
    "p": {"align"},
    "div": {"align"},
    "font": {"color"},
}
_STRIP = {"script", "style", "iframe", "object", "embed", "form", "input", "button", "link", "meta"}


def sanitize_html(
    html: str,
    *,
    message_id: str,
    inline: dict[str, str],
    show_images: bool,
    register_remote: Callable[[str], str] | None = None,
) -> Markup:
    if not html:
        return Markup("")
    remote_budget = {"left": 40}

    def rewrite(tag: str, attr: str, value: str):
        if tag == "img" and attr == "src":
            return _image_src(value, message_id, inline, show_images, register_remote, remote_budget)
        if tag == "a" and attr == "href":
            lowered = value.strip().lower()
            if lowered.startswith(("http://", "https://", "mailto:")):
                return value
            return None
        return value

    cleaned = nh3.clean(
        html,
        tags=_TAGS,
        clean_content_tags=_STRIP,
        attributes=_ATTRIBUTES,
        attribute_filter=rewrite,
        url_schemes={"http", "https", "mailto", "cid"},
        link_rel="noopener noreferrer",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )
    # An image with no src renders as a broken icon. Remote pictures are
    # omitted until the reader asks for them, and unsafe ones are never shown.
    cleaned = re.sub(r"<img\b(?![^>]*\bsrc=)[^>]*>", "", cleaned, flags=re.IGNORECASE)
    return Markup(cleaned)


def html_has_remote_images(html: str) -> bool:
    if not html:
        return False
    import re

    return re.search(r"""(?i)src\s*=\s*['"]https?://""", html) is not None


def _image_src(value, message_id, inline, show_images, register_remote, remote_budget):
    text = (value or "").strip()
    lowered = text.lower()
    if lowered.startswith("cid:"):
        cid = text[4:].strip().strip("<>").strip()
        attachment_id = inline.get(cid) or inline.get(cid.lower())
        if attachment_id:
            return f"/m/{message_id}/inline/{attachment_id}"
        return None
    if lowered.startswith(("http://", "https://")):
        if not show_images or register_remote is None or remote_budget["left"] <= 0:
            return None
        if not url_is_allowed(text):
            return None
        remote_budget["left"] -= 1
        digest = register_remote(text)
        return f"/m/{message_id}/remote/{digest}"
    return None


def url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
