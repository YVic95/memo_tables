"""Video lesson scenarios imported from lesson export packages."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID

from database import Base


class VideoScenario(Base):
    __tablename__ = "video_scenarios"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    language_pair_id = Column(
        UUID(as_uuid=True), ForeignKey("language_pairs.pair_id"), nullable=False
    )
    source_project_id = Column(String, nullable=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (Index("ix_video_scenarios_language_pair_id", "language_pair_id"),)
