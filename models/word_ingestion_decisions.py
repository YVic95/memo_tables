"""Persisted decision-model log for word ingestion (plan §6 Step 5, §10.4).

One row per question answered by decide()/decide_with_escalation(): the
normalized answer, escalation trail, raw response, and a hash of the state
that was judged. Admin overrides in the Phase 2 report are recorded on the
same row (`admin_override`) so they double as labeled golden-set data
(plan §11.15). Labels are provisional until admin review.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


DECISION_FAMILIES = (
    "classification",
    "suitability",
    "language_check",
    "stub_category",
)


def _json_column():
    # Column(...) wrapper is load-bearing: a bare type instance assigned to
    # a mapped attribute does NOT become a column (values silently dropped).
    return Column(JSON().with_variant(JSONB, "postgresql"))


class WordIngestionDecision(Base):
    __tablename__ = "word_ingestion_decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Null when the decision was made before any BaseWord row existed
    # (classification of a not-yet-created word).
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_word_ingestion_decisions_base_word", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    word_text = Column(String, nullable=False)
    language_id = Column(
        UUID(as_uuid=True),
        ForeignKey("languages.id", name="fk_word_ingestion_decisions_language", ondelete="SET NULL"),
        nullable=True,
    )
    word_category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_categories.id", name="fk_word_ingestion_decisions_category", ondelete="SET NULL"),
        nullable=True,
    )
    family = Column(String, nullable=False)
    question_key = Column(String, nullable=False)
    grammar_rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rules.id", name="fk_word_ingestion_decisions_rule", ondelete="SET NULL"),
        nullable=True,
    )
    scenario_step_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "video_scenario_steps.id",
            name="fk_word_ingestion_decisions_step",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    exercise_kind = Column(String, nullable=True)
    state_hash = Column(String(64), nullable=False)
    probability = Column(Float, nullable=True)
    label = Column(String, nullable=True)
    confident = Column(Boolean, nullable=True)
    source_model = Column(String, nullable=True)
    tier = Column(Integer, nullable=True)
    answers = _json_column()
    escalation_trail = _json_column()
    raw = _json_column()
    # Admin correction from the report screen, e.g. {"label": "noun",
    # "band": "accept"}; presence marks the row as a labeled example.
    admin_override = _json_column()
    created_at = Column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "family IN ('classification', 'suitability', 'language_check', 'stub_category')",
            name="ck_word_ingestion_decisions_family_valid",
        ),
        CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 1)",
            name="ck_word_ingestion_decisions_probability_range",
        ),
        Index("ix_word_ingestion_decisions_word_text", "word_text"),
        Index("ix_word_ingestion_decisions_created_at", "created_at"),
    )
