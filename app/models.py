"""Mailbox tables."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _now() -> datetime:
    from datetime import timezone

    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Setting(Base):
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pull_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    pull_in_progress: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pull_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_pull_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_pull_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_pull_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_abandoned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_pull_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    s3_saved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    s3_bucket: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    s3_prefix: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    aws_region: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    aws_access_key_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    aws_secret_access_key: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    s3_endpoint_url: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    alert_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    alert_token: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    last_alert_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_alert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("s3_bucket", "s3_key", name="uq_message_object"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    s3_bucket: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    s3_key: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_id_header: Mapped[str | None] = mapped_column(String(998))
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="(no subject)")
    from_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    from_email: Mapped[str] = mapped_column(Text, nullable=False, default="")
    to_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cc_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reply_to: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    pulled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")
    text_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    html_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    has_attachments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_starred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    show_images: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_path: Mapped[str] = mapped_column(Text, nullable=False, default="")

    attachments: Mapped[list[Attachment]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="Attachment.filename",
    )


class Attachment(Base):
    __tablename__ = "attachments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="attachment")
    content_type: Mapped[str] = mapped_column(String(200), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_id: Mapped[str | None] = mapped_column(String(500))
    inline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)

    message: Mapped[Message] = relationship(back_populates="attachments")


class PulledKey(Base):
    """An S3 object that has already been handled and must not be downloaded again."""

    __tablename__ = "pulled_keys"
    __table_args__ = (UniqueConstraint("bucket", "object_key", name="uq_pulled_object"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    message_id: Mapped[str | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pulled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class PullFailure(Base):
    __tablename__ = "pull_failures"
    __table_args__ = (UniqueConstraint("bucket", "object_key", name="uq_pull_failure"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class RemoteImage(Base):
    __tablename__ = "remote_images"
    __table_args__ = (UniqueConstraint("message_id", "url_hash", name="uq_remote_image"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    url_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
