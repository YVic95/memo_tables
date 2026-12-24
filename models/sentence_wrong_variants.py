# creates the sentence_wrong_variants table (whole incorrect sentence variants)
# fields:
# - id (UUID, primary key)
# - sentence_id (FK sentences.id CASCADE, not null)
# - grammar_rule_id (FK grammar_rules.id, not null)
# - target_segment_id (composite FK to sentence_segments(sentence_id, id), not null)
# - wrong_word_form_id (nullable FK word_forms.id)
# - wrong_sentence_text (text, not null), reviewed (bool, not null, default false)

import uuid
from sqlalchemy import Column, Text, Boolean, ForeignKey, ForeignKeyConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class SentenceWrongVariant(Base):
    __tablename__ = "sentence_wrong_variants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["sentence_id", "target_segment_id"],
            ["sentence_segments.sentence_id", "sentence_segments.id"],
            name="fk_sentence_wrong_variants_target_segment",
        ),
        Index("ix_sentence_wrong_variants_rule_reviewed", "grammar_rule_id", "reviewed"),
        Index("ix_sentence_wrong_variants_sentence_id", "sentence_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sentence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentences.id", name="fk_sentence_wrong_variants_sentence", ondelete="CASCADE"),
        nullable=False,
    )
    grammar_rule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rules.id", name="fk_sentence_wrong_variants_grammar_rule"),
        nullable=False,
    )
    target_segment_id = Column(UUID(as_uuid=True), nullable=False)
    wrong_word_form_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_forms.id", name="fk_sentence_wrong_variants_wrong_word_form"),
        nullable=True,
    )
    wrong_sentence_text = Column(Text, nullable=False)
    reviewed = Column(Boolean, nullable=False, default=False)
