"""Work queue for word ingestion (plan §7.3 option B, §10.1).

One row per unit of unfinished word work: a stub created from a generated
sentence, a partial word whose paradigm is not fully filled, a needs-review
homograph/sense decision, a failed run to retry. Lexicon rows stay clean;
completeness is derived from these tasks plus coverage checks (see
services/word_lookup.py).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


WORD_TASK_STATUSES = (
    "pending",
    "running",
    "partial",
    "done",
    "failed",
    "needs_review",
)
# Work queued / in progress / known-incomplete. A needs_review or failed task
# is open for the picker but does not block a fresh pending task (retry of a
# failed task reuses its row via crud.word_tasks.transition_task).
WORD_TASK_ACTIVE_STATUSES = ("pending", "running", "partial")
WORD_TASK_OPEN_STATUSES = WORD_TASK_ACTIVE_STATUSES + ("needs_review", "failed")
WORD_TASK_TRIGGERS = (
    "manual_form",
    "sentence_stub",
    "backfill",
    "prefill_list",
    "inventory",
    "light_gap",
)


def _in_check(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({joined})"


class WordTask(Base):
    __tablename__ = "word_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_word_tasks_base_word", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trigger = Column(String, nullable=False)
    # 0 = typed directly by admin/batch; 1 = stub created while processing
    # another word/sentence (never recursively generated, plan §7.4).
    depth = Column(Integer, nullable=False, default=1)
    status = Column(String, nullable=False, default="pending")
    reason = Column(Text, nullable=True)
    suggested_category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_categories.id", name="fk_word_tasks_suggested_category", ondelete="SET NULL"),
        nullable=True,
    )
    suggested_rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rules.id", name="fk_word_tasks_suggested_rule", ondelete="SET NULL"),
        nullable=True,
    )
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    # Free-form provenance: source sentence, alternative category candidates
    # with probabilities, typed surface form, rule-proposal reference, ...
    details = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    created_at = Column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(_in_check("status", WORD_TASK_STATUSES), name="ck_word_tasks_status_valid"),
        CheckConstraint(_in_check("trigger", WORD_TASK_TRIGGERS), name="ck_word_tasks_trigger_valid"),
        CheckConstraint("depth >= 0", name="ck_word_tasks_depth_nonnegative"),
        CheckConstraint("attempts >= 0", name="ck_word_tasks_attempts_nonnegative"),
        # Plan §10.1: at most one pending task per word (race safety for
        # concurrent queue claims; crud also get-or-creates active tasks).
        Index(
            "uq_word_tasks_one_pending_per_word",
            "base_word_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_word_tasks_status", "status"),
    )
