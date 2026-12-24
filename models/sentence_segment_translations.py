# creates the sentence_segment_translations table (per-segment contextual translation)
# fields:
# - id (UUID, primary key)
# - sentence_segment_id (FK sentence_segments.id CASCADE, not null)
# - language_id (FK languages.id, not null), translation (string, not null)

import uuid
from sqlalchemy import Column, String, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class SentenceSegmentTranslation(Base):
    __tablename__ = "sentence_segment_translations"
    __table_args__ = (
        UniqueConstraint(
            "sentence_segment_id", "language_id", name="uq_sentence_segment_translation_language"
        ),
        Index("ix_sentence_segment_translations_language_id", "language_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sentence_segment_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "sentence_segments.id",
            name="fk_sentence_segment_translations_segment",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    language_id = Column(
        UUID(as_uuid=True),
        ForeignKey("languages.id", name="fk_sentence_segment_translations_language"),
        nullable=False,
    )
    translation = Column(String, nullable=False)
