"""Forced-sequence gate state for word ingestion (plan §12 Q10, Appendix A.7.4).

Order: (1) table-creation pipeline over all exercise templates, (2)
closed-class inventories on UI-1, (3) individual open-class words on UI-2,
(4) Phase-3 paradigms (paradigm ensure) and (5) Phase-3 exercises (draft
table exercises + whole-draft preview/approve), both over words that
already passed step 3. Steps 3-5 are endless by design (they never
"complete"); step 4 unlocks through step 3 and step 5 through step 4 once
steps 1-2 are done. Per-word eligibility is gated separately: paradigms
need captured suitability choices; exercises additionally need that word's
paradigms already generated.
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


# Ordered gate keys (plan §12 Q10 steps 1-3 + Phase 3 steps 4-5, split
# from the former combined "generation" step).
SEQUENCE_STEPS = (
    "table_creation",
    "closed_class_inventories",
    "open_class_words",
    "paradigms",
    "exercises",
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
            "step_key IN ('table_creation', 'closed_class_inventories', 'open_class_words', 'paradigms', 'exercises')",
            name="ck_word_ingestion_sequence_steps_key_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'completed', 'overridden')",
            name="ck_word_ingestion_sequence_steps_status_valid",
        ),
    )
