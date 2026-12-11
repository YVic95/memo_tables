"""Object-storage references for video lesson package files."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class VideoScenarioAsset(Base):
    __tablename__ = "video_scenario_assets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scenario_id = Column(
        UUID(as_uuid=True),
        ForeignKey("video_scenarios.id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_kind = Column(String, nullable=False)
    storage_bucket = Column(String, nullable=False, default="lesson-media")
    object_key = Column(Text, nullable=False)
    original_relative_path = Column(Text, nullable=True)
    content_type = Column(String, nullable=True)
    file_size_bytes = Column(BigInteger, nullable=True)
    sha256 = Column(String(64), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            "asset_kind IN ('video', 'subtitle', 'html_entry', 'html_asset', 'archive', 'manifest', 'other')",
            name="ck_video_scenario_asset_kind",
        ),
        CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes >= 0",
            name="ck_video_scenario_asset_size_nonnegative",
        ),
        UniqueConstraint(
            "storage_bucket", "object_key", name="uq_video_scenario_asset_storage_object"
        ),
        UniqueConstraint("id", "scenario_id", name="uq_video_scenario_asset_id_scenario"),
        Index("ix_video_scenario_assets_scenario_kind", "scenario_id", "asset_kind"),
    )
