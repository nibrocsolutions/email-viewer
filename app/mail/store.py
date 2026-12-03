"""S3 listing. SES writes one raw email per object. The key is how a pull remembers it."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import Settings


@dataclass
class ListedObject:
    key: str
    size: int
    etag: str
    modified: datetime | None


class MemoryStore:
    """In-memory stand-in used by tests and the sample mailbox."""

    def __init__(
        self,
        bucket: str,
        objects: dict[str, bytes],
        *,
        prefix: str = "",
        sizes: dict[str, int] | None = None,
        errors: dict[str, Exception] | None = None,
    ):
        self.bucket = bucket
        self.prefix = prefix
        self.objects = objects
        self.sizes = sizes or {}
        self.errors = errors or {}
        self.gets = 0

    def list_objects(self) -> list[ListedObject]:
        items: list[ListedObject] = []
        for key, data in sorted(self.objects.items()):
            if self.prefix and not key.startswith(self.prefix):
                continue
            if not key or key.endswith("/") or key == self.prefix:
                continue
            items.append(
                ListedObject(
                    key=key,
                    size=self.sizes.get(key, len(data)),
                    etag=hashlib.md5(data).hexdigest(),
                    modified=datetime.now(timezone.utc),
                )
            )
        return items

    def get_object(self, key: str) -> bytes:
        self.gets += 1
        if key in self.errors:
            raise self.errors[key]
        if key not in self.objects:
            raise FileNotFoundError(key)
        return self.objects[key]


class BotoStore:
    def __init__(self, client, bucket: str, prefix: str):
        self.client = client
        self.bucket = bucket
        self.prefix = prefix

    def list_objects(self) -> list[ListedObject]:
        paginator = self.client.get_paginator("list_objects_v2")
        kwargs: dict = {"Bucket": self.bucket}
        if self.prefix:
            kwargs["Prefix"] = self.prefix
        items: list[ListedObject] = []
        for page in paginator.paginate(**kwargs):
            for entry in page.get("Contents") or []:
                key = entry.get("Key") or ""
                if not key or key.endswith("/") or key == self.prefix:
                    continue
                modified = entry.get("LastModified")
                if isinstance(modified, datetime) and modified.tzinfo is None:
                    modified = modified.replace(tzinfo=timezone.utc)
                items.append(
                    ListedObject(
                        key=key,
                        size=int(entry.get("Size") or 0),
                        etag=str(entry.get("ETag") or "").strip('"'),
                        modified=modified if isinstance(modified, datetime) else None,
                    )
                )
        return items

    def get_object(self, key: str) -> bytes:
        obj = self.client.get_object(Bucket=self.bucket, Key=key)
        body = obj["Body"].read()
        if isinstance(body, bytes):
            return body
        return bytes(body)


def open_store(settings: Settings):
    if not settings.s3_bucket:
        return None
    import boto3

    kwargs: dict = {"region_name": settings.aws_region}
    if settings.s3_endpoint_url:
        kwargs["endpoint_url"] = settings.s3_endpoint_url
    if settings.aws_access_key_id and settings.aws_secret_access_key:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    if settings.aws_session_token:
        kwargs["aws_session_token"] = settings.aws_session_token
    client = boto3.client("s3", **kwargs)
    return BotoStore(client, settings.s3_bucket, settings.s3_prefix)
