"""One or more seek ranges/points associated with a scenario step."""

import uuid

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class VideoScenarioStepTiming(Base):
    __tablename__ = "video_scenario_step_timings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    step_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenario_steps.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position = Column(Integer, nullable=False)
    start_ms = Column(Integer, nullable=False)
    end_ms = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("step_id", "position", name="uq_video_scenario_step_timing_position"),
        CheckConstraint("position >= 0", name="ck_video_scenario_step_timing_position_nonnegative"),
        CheckConstraint("start_ms >= 0", name="ck_video_scenario_step_start_nonnegative"),
        CheckConstraint(
            "end_ms IS NULL OR end_ms >= start_ms",
            name="ck_video_scenario_step_timing_range_valid",
        ),
    )
