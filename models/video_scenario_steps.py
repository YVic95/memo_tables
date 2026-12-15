"""Ordered steps within a video lesson scenario."""

import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    Boolean,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class VideoScenarioStep(Base):
    __tablename__ = "video_scenario_steps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scenario_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenarios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    word_category_id = Column(
        UUID(as_uuid=True), ForeignKey("word_categories.id"), nullable=False, index=True
    )
    step_key = Column(String, nullable=False)
    step_number = Column(Integer, nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    requires_grammar_rule = Column(Boolean, nullable=True, default=None)

    __table_args__ = (
        UniqueConstraint("scenario_id", "step_key", name="uq_video_scenario_step_key"),
        UniqueConstraint("scenario_id", "step_number", name="uq_video_scenario_step_number"),
        CheckConstraint("step_number > 0", name="ck_video_scenario_step_number_positive"),
    )
