"""Many-to-many links between language-specific grammar rules and video steps."""

import uuid

from sqlalchemy import Column, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class GrammarRuleVideoScenarioStep(Base):
    __tablename__ = "grammar_rule_video_scenario_steps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    grammar_rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenario_steps.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        UniqueConstraint("grammar_rule_id", "step_id", name="uq_grammar_rule_video_step"),
        UniqueConstraint("step_id", name="uq_grammar_rule_video_step_single_rule"),
    )
