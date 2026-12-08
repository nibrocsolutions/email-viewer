"""Tell the phone when a pull saved new mail.

The alert is an ntfy topic. A pull that imports nothing does not send one.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from urllib.parse import urlparse

_BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal"}


class NotifyError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class AlertFormError(NotifyError):
    pass


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise NotifyError(f"The alert address returned {code}.")


def clean_alert_url(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if len(text) > 500 or any(ord(char) < 32 for char in text):
        raise AlertFormError("Enter an ntfy topic address, such as https://ntfy.sh/your-topic.")
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme not in {"http", "https"} or not host:
        raise AlertFormError("The topic address must start with https:// or http://.")
    if parsed.username or parsed.password or parsed.fragment:
        raise AlertFormError("Put a locked topic's token in the access token field.")
    if host in _BLOCKED_HOSTS:
        raise AlertFormError("That topic address cannot be used.")
    return text


def inbox_click(base: str) -> str:
    parsed = urlparse((base or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host in {"", "localhost", "127.0.0.1", "::1"}:
        return ""
    return parsed._replace(params="", query="", fragment="").geturl().rstrip("/") + "/"


def alert_text(count: int, subjects: list[str]) -> tuple[str, str]:
    title = "1 new message" if count == 1 else f"{count} new messages"
    shown = [line for line in subjects if line][:8]
    lines = list(shown)
    extra = count - len(shown)
    if extra > 0:
        lines.append(f"and {extra} more")
    return title, "\n".join(lines) if lines else title


def send_ntfy(url: str, token: str, title: str, message: str, click: str = "") -> None:
    headers = {
        "Title": _header(title),
        "Priority": "4",
        "Tags": "email",
        "Content-Type": "text/plain; charset=utf-8",
    }
    secret = (token or "").strip()
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    if click:
        headers["Click"] = _header(click)
    payload = message.encode("utf-8")[:3500]
    request = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    opener = urllib.request.build_opener(_RefuseRedirect)
    try:
        with opener.open(request, timeout=8) as response:
            status = int(getattr(response, "status", 0) or response.getcode() or 0)
            if status < 200 or status >= 300:
                raise NotifyError(f"The alert address returned {status}.")
    except NotifyError:
        raise
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"The alert address returned {exc.code}.") from exc
    except Exception as exc:
        raise NotifyError("The alert could not be sent.") from exc


def save_alert(db, form) -> str:
    from app.mail.pull import get_setting

    row = get_setting(db)
    url = clean_alert_url(str(form.get("alert_url") or ""))
    typed = str(form.get("alert_token") or "").strip()
    clear = str(form.get("clear_alert_token") or "").strip().lower() in {"1", "true", "on", "yes"}
    if clear or not url:
        token = ""
    elif typed:
        if len(typed) > 200 or any(ord(char) < 32 for char in typed):
            raise AlertFormError("That access token is not valid.")
        token = typed
    else:
        token = row.alert_token or ""
    row.alert_url = url
    row.alert_token = token
    row.last_alert_error = ""
    if not url:
        return "Alerts are off."
    return "Alerts are on. A pull with no new mail stays quiet."


def _header(value: str) -> str:
    return " ".join(value.split())[:200]
