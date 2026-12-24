# creates the exercise_items table (one prompt/response unit of an item exercise)
# fields:
# - id (UUID, primary key)
# - exercise_id (FK exercises.id CASCADE, not null), position (int, not null)
# - prompt_kind/response_kind (string, not null, checked)
# - correct_option_key, answer_text, prompt_text (nullable)
# - prompt_base_word_id/prompt_word_form_id/prompt_sentence_id/
#   target_segment_id/correct_sentence_id/wrong_variant_id (nullable FKs)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseItem(Base):
    __tablename__ = "exercise_items"
    __table_args__ = (
        CheckConstraint(
            "prompt_kind IN ('translation', 'sentence', 'sentenceChoice')",
            name="ck_exercise_items_prompt_kind",
        ),
        CheckConstraint(
            "response_kind IN ('singleChoice', 'letterTiles', 'selectSentence')",
            name="ck_exercise_items_response_kind",
        ),
        CheckConstraint("position >= 0", name="ck_exercise_items_position_nonnegative"),
        UniqueConstraint("exercise_id", "position", name="uq_exercise_items_position"),
        Index("ix_exercise_items_prompt_sentence_id", "prompt_sentence_id"),
        Index("ix_exercise_items_target_segment_id", "target_segment_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exercise_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercises.id", name="fk_exercise_items_exercise", ondelete="CASCADE"),
        nullable=False,
    )
    position = Column(Integer, nullable=False)
    prompt_kind = Column(String(24), nullable=False)
    response_kind = Column(String(24), nullable=False)
    correct_option_key = Column(String, nullable=True)
    answer_text = Column(String, nullable=True)
    prompt_text = Column(String, nullable=True)
    prompt_base_word_id = Column(
        UUID(as_uuid=True), ForeignKey("base_words.id", name="fk_exercise_items_prompt_base_word"), nullable=True
    )
    prompt_word_form_id = Column(
        UUID(as_uuid=True), ForeignKey("word_forms.id", name="fk_exercise_items_prompt_word_form"), nullable=True
    )
    prompt_sentence_id = Column(
        UUID(as_uuid=True), ForeignKey("sentences.id", name="fk_exercise_items_prompt_sentence"), nullable=True
    )
    target_segment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentence_segments.id", name="fk_exercise_items_target_segment"),
        nullable=True,
    )
    correct_sentence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentences.id", name="fk_exercise_items_correct_sentence"),
        nullable=True,
    )
    wrong_variant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentence_wrong_variants.id", name="fk_exercise_items_wrong_variant"),
        nullable=True,
    )
