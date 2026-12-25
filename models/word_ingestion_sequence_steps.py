"""Forced-sequence gate state for word ingestion (plan §12 Q10, Appendix A.7.4).

Order: (1) table-creation pipeline over all exercise templates, (2)
closed-class inventories on UI-1, (3) individual open-class words on UI-2,
(4) Phase-3 generation (paradigm ensure + draft exercises) over words that
already passed step 3. Steps 3-4 are endless by design (they never
"complete"); step 4 unlocks through step 3 once steps 1-2 are done, and its
per-word eligibility is gated on captured suitability choices.
Completion is persisted here (not UI-only) so locks survive reloads; an
admin override counts as completion for unlocking, with by/at recorded.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Ordered gate keys (plan §12 Q10 steps 1-3 + Phase 3 generation step 4).
SEQUENCE_STEPS = (
    "table_creation",
    "closed_class_inventories",
    "open_class_words",
    "generation",
)
SEQUENCE_STEP_STATUSES = ("pending", "completed", "overridden")


class WordIngestionSequenceStep(Base):
    __tablename__ = "word_ingestion_sequence_steps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    step_key = Column(String, nullable=False)
    status = Column(String, nullable=False, default="pending")
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_by = Column(String, nullable=True)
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
        UniqueConstraint("step_key", name="uq_word_ingestion_sequence_steps_key"),
        CheckConstraint(
            "step_key IN ('table_creation', 'closed_class_inventories', 'open_class_words', 'generation')",
            name="ck_word_ingestion_sequence_steps_key_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'overridden')",
            name="ck_word_ingestion_sequence_steps_status_valid",
        ),
    )
