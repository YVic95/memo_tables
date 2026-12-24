# creates the sentence_segments table (one token segment of a sentence)
# fields:
# - id (UUID, primary key)
# - sentence_id (FK sentences.id CASCADE, not null), position (int, not null)
# - text (string, not null)
# - base_word_id (FK base_words.id, not null), word_form_id (nullable FK)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class SentenceSegment(Base):
    __tablename__ = "sentence_segments"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_sentence_segments_position_nonnegative"),
        UniqueConstraint("sentence_id", "position", name="uq_sentence_segments_position"),
        # Supports the composite FK from sentence_wrong_variants (sentence_id, id).
        UniqueConstraint("sentence_id", "id", name="uq_sentence_segments_sentence_id_id"),
        Index("ix_sentence_segments_base_word_id", "base_word_id"),
        Index("ix_sentence_segments_word_form_id", "word_form_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sentence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentences.id", name="fk_sentence_segments_sentence", ondelete="CASCADE"),
        nullable=False,
    )
    position = Column(Integer, nullable=False)
    text = Column(String, nullable=False)
    base_word_id = Column(
        UUID(as_uuid=True), ForeignKey("base_words.id", name="fk_sentence_segments_base_word"), nullable=False
    )
    word_form_id = Column(
        UUID(as_uuid=True), ForeignKey("word_forms.id", name="fk_sentence_segments_word_form"), nullable=True
    )
