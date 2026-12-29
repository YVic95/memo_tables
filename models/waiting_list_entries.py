"""Waitlist signups captured from the brochure site."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, DateTime, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WaitingListEntry(Base):
    __tablename__ = "waiting_list_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(254), nullable=False)
    first_name = Column(String(100), nullable=True)
    privacy_version = Column(String(10), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=_utcnow,
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
        nullable=False,
    )
    unsubscribed_at = Column(DateTime(timezone=True), nullable=True)
    confirmation_token_hash = Column(String(64), nullable=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "length(trim(email)) > 0 AND email LIKE '%@%'",
            name="ck_waiting_list_entries_email_valid",
        ),
        CheckConstraint(
            "first_name IS NULL OR length(trim(first_name)) > 0",
            name="ck_waiting_list_entries_first_name_nonempty",
        ),
        CheckConstraint(
            "length(trim(privacy_version)) = 10",
            name="ck_waiting_list_entries_privacy_version_length",
        ),
        Index(
            "uq_waiting_list_entries_email_normalized",
            text("lower(trim(email))"),
            unique=True,
        ),
        Index(
            "uq_waiting_list_entries_confirmation_token_hash",
            "confirmation_token_hash",
            unique=True,
            postgresql_where=text("confirmation_token_hash IS NOT NULL"),
            sqlite_where=text("confirmation_token_hash IS NOT NULL"),
        ),
    )
