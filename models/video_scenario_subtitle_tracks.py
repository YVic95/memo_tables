"""Subtitle track metadata; the subtitle file itself is a scenario asset."""

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class VideoScenarioSubtitleTrack(Base):
    __tablename__ = "video_scenario_subtitle_tracks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scenario_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenarios.id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_id = Column(
        UUID(as_uuid=True),
        nullable=False,
        unique=True,
    )
    language_code = Column(String, nullable=False)
    label = Column(String, nullable=True)
    format = Column(String, nullable=False)
    position = Column(Integer, nullable=False)
    is_default = Column(Boolean, nullable=False, default=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["asset_id", "scenario_id"],
            ["video_scenario_assets.id", "video_scenario_assets.scenario_id"],
            ondelete="CASCADE",
            name="fk_video_subtitle_track_asset_scenario",
        ),
        UniqueConstraint(
            "scenario_id", "position", name="uq_video_scenario_subtitle_track_position"
        ),
        CheckConstraint("position >= 0", name="ck_video_scenario_subtitle_position_nonnegative"),
    )
