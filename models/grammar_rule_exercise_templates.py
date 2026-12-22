"""Approved exercise-generation guidance attached to a grammar rule."""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


class GrammarRuleExerciseTemplate(Base):
    __tablename__ = "grammar_rule_exercise_templates"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    grammar_rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rules.id", ondelete="CASCADE"),
        nullable=False,
    )
    version = Column(Integer, nullable=False, default=1)
    template = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("grammar_rule_id", name="uq_rule_exercise_template_rule"),
    )
