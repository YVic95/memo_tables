"""Hashed fixed-window rate-limit counters for waitlist signup requests."""

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Integer,
    PrimaryKeyConstraint,
    String,
    text,
)

from database import Base


class WaitingListRateLimitCounter(Base):
    __tablename__ = "waiting_list_rate_limit_counters"

    subject_hash = Column(String(64), nullable=False)
    kind = Column(String(16), nullable=False)
    window_start = Column(DateTime(timezone=True), nullable=False)
    count = Column(Integer, default=0, server_default=text("0"), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('ip', 'email')",
            name="ck_waiting_list_rate_limit_counters_kind_valid",
        ),
        CheckConstraint(
            "count >= 0",
            name="ck_waiting_list_rate_limit_counters_count_nonnegative",
        ),
        # This natural key is also the unique index used by the rate-limit
        # RPC's INSERT ... ON CONFLICT lookup.
        PrimaryKeyConstraint(
            "subject_hash",
            "kind",
            "window_start",
            name="uq_waiting_list_rate_limit_counters_subject_kind_window",
        ),
    )
