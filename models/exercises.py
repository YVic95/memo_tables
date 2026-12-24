# creates the exercises table (learner-facing exercise root)
# fields:
# - id (UUID, primary key)
# - grammar_rule_id (UUID, FK grammar_rules.id, not null)
# - scenario_step_id (UUID, FK video_scenario_steps.id, not null)
# - kind (string 32, not null)
# - title (string, not null)
# - position (int, not null, default 0)
# - status (string 16, not null, default draft)
# - source_template_version (int, nullable)
# - content_hash (string 64, not null)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base

EXERCISE_KINDS = (
    "table", "wordTransformation", "sentenceTransformation", "variantSelection",
    "translationChoice", "translationSpelling", "translationMatch",
    "sentenceGapChoice", "sentenceGapLetters", "correctError",
)


class Exercise(Base):
    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ", ".join(repr(kind) for kind in EXERCISE_KINDS) + ")",
            name="ck_exercises_kind",
        ),
        CheckConstraint("status IN ('draft', 'approved', 'archived')", name="ck_exercises_status"),
        CheckConstraint("position >= 0", name="ck_exercises_position_nonnegative"),
        CheckConstraint(
            "source_template_version IS NULL OR source_template_version > 0",
            name="ck_exercises_template_version_positive",
        ),
        UniqueConstraint(
            "grammar_rule_id", "kind", "content_hash", name="uq_exercises_rule_kind_content_hash"
        ),
        Index("ix_exercises_step_position", "scenario_step_id", "position"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    grammar_rule_id = Column(
        UUID(as_uuid=True), ForeignKey("grammar_rules.id", name="fk_exercises_grammar_rule"), nullable=False
    )
    scenario_step_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenario_steps.id", name="fk_exercises_scenario_step"),
        nullable=False,
    )
    kind = Column(String(32), nullable=False)
    title = Column(String, nullable=False)
    position = Column(Integer, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="draft")
    source_template_version = Column(Integer, nullable=True)
    content_hash = Column(String(64), nullable=False)
