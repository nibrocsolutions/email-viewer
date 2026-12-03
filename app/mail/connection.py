"""Bucket settings saved on the admin page, with the environment as the fallback."""

from __future__ import annotations

import re
from dataclasses import replace
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import Settings, normalize_prefix
from app.mail.pull import UNCONFIGURED_ERROR, get_setting, is_unconfigured_error

_BUCKET = re.compile(r"\A[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]\Z")
_REGION = re.compile(r"\A[a-z0-9-]{1,32}\Z")
_KEY_ID = re.compile(r"\A[A-Za-z0-9]{16,128}\Z")


class BucketFormError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def effective_settings(db: Session, settings: Settings) -> Settings:
    return effective_settings_for_row(get_setting(db), settings)


def connection_view(db: Session, settings: Settings) -> dict:
    row = get_setting(db)
    current = effective_settings(db, settings)
    return {
        "bucket": current.s3_bucket,
        "prefix": current.s3_prefix,
        "region": current.aws_region or "us-east-1",
        "access_key_id": current.aws_access_key_id,
        "endpoint_url": current.s3_endpoint_url,
        "secret_saved": bool(current.aws_secret_access_key),
        "key_saved": bool(current.aws_access_key_id or current.aws_secret_access_key),
        "configured": current.bucket_configured,
        "saved": bool(row.s3_saved),
        "from_environment": (not row.s3_saved) and bool(settings.s3_bucket or settings.aws_access_key_id),
    }


def settle_pull_notice(row, configured: bool) -> None:
    """Drop a leftover 'set the bucket and restart' notice once a bucket is saved.

    A pull from before the admin form stored that sentence. Saving the bucket
    does not need a restart, so the sentence should not stay on Pull now.
    """

    if not is_unconfigured_error(row.last_pull_error):
        return
    if configured:
        row.last_pull_error = ""
    elif row.last_pull_error != UNCONFIGURED_ERROR:
        row.last_pull_error = UNCONFIGURED_ERROR


def save_bucket(db: Session, settings: Settings, form) -> str:
    row = get_setting(db)
    bucket = str(form.get("bucket") or "").strip()
    if bucket and (_BUCKET.fullmatch(bucket) is None or ".." in bucket):
        raise BucketFormError("Enter the bucket name in lowercase, with no spaces.")
    prefix = _prefix(str(form.get("prefix") or ""))
    region = str(form.get("region") or "").strip().lower() or "us-east-1"
    if _REGION.fullmatch(region) is None:
        raise BucketFormError("Enter a region such as us-east-1.")
    endpoint = _endpoint(str(form.get("endpoint_url") or "").strip())
    key_id, secret = _keys(row, settings, form)
    row.s3_saved = True
    row.s3_bucket = bucket
    row.s3_prefix = prefix
    row.aws_region = region
    row.aws_access_key_id = key_id
    row.aws_secret_access_key = secret
    row.s3_endpoint_url = endpoint
    if bucket and is_unconfigured_error(row.last_pull_error):
        row.last_pull_error = ""
    if not bucket:
        return "The bucket was cleared. Pulls stay off until a bucket is set."
    return "Bucket settings saved."


def _prefix(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if len(text) > 512 or any(ord(char) < 32 for char in text) or "\\" in text:
        raise BucketFormError("Enter a prefix such as incoming.")
    if any(part == ".." for part in text.split("/")):
        raise BucketFormError("The prefix cannot contain ..")
    return normalize_prefix(text)


def _endpoint(url: str) -> str:
    if not url:
        return ""
    if len(url) > 300 or any(ord(char) < 32 for char in url):
        raise BucketFormError("That endpoint address is too long.")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BucketFormError("The endpoint must start with https:// or http://.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise BucketFormError("The endpoint cannot include a password or a query.")
    if parsed.path not in {"", "/"}:
        raise BucketFormError("The endpoint should be the host only, without a path.")
    return url.rstrip("/")


def _checked(form, name: str) -> bool:
    return str(form.get(name) or "").strip().lower() in {"1", "true", "on", "yes"}


def _keys(row, settings: Settings, form) -> tuple[str, str]:
    key_id = str(form.get("access_key_id") or "").strip()
    secret = str(form.get("secret_access_key") or "").strip()
    if _checked(form, "clear_key") or (not key_id and not secret):
        return "", ""
    if any(ord(char) < 32 for char in secret):
        raise BucketFormError("The secret access key cannot contain a line break.")
    if key_id and _KEY_ID.fullmatch(key_id) is None:
        raise BucketFormError("The access key ID should be letters and numbers only.")
    if not key_id and secret:
        raise BucketFormError("Enter the access key ID with the secret.")
    if secret:
        if len(secret) > 256:
            raise BucketFormError("That secret access key is too long.")
        return key_id, secret
    current = effective_settings_for_row(row, settings)
    if key_id == current.aws_access_key_id and current.aws_secret_access_key:
        return key_id, current.aws_secret_access_key
    raise BucketFormError("Enter the secret access key. Leave it blank only to keep the one already saved.")


def effective_settings_for_row(row, settings: Settings) -> Settings:
    if not row.s3_saved:
        return settings
    key_id = (row.aws_access_key_id or "").strip()
    secret = row.aws_secret_access_key or ""
    token = "" if key_id and secret else settings.aws_session_token
    return replace(
        settings,
        s3_bucket=(row.s3_bucket or "").strip(),
        s3_prefix=normalize_prefix(row.s3_prefix or ""),
        aws_region=(row.aws_region or "").strip() or "us-east-1",
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        aws_session_token=token,
        s3_endpoint_url=(row.s3_endpoint_url or "").strip(),
    )
