# creates the exercise_item_options table (answer options of an exercise item)
# fields:
# - id (UUID, primary key)
# - item_id (FK exercise_items.id CASCADE, not null)
# - position (int, not null), option_key (string, not null)
# - text/translation (nullable)
# - base_word_id/word_form_id/sentence_id/wrong_variant_id (nullable FKs)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseItemOption(Base):
    __tablename__ = "exercise_item_options"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_exercise_item_options_position_nonnegative"),
        UniqueConstraint("item_id", "option_key", name="uq_exercise_item_options_key"),
        UniqueConstraint("item_id", "position", name="uq_exercise_item_options_position"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercise_items.id", name="fk_exercise_item_options_item", ondelete="CASCADE"),
        nullable=False,
    )
    position = Column(Integer, nullable=False)
    option_key = Column(String, nullable=False)
    text = Column(String, nullable=True)
    translation = Column(String, nullable=True)
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_exercise_item_options_base_word"),
        nullable=True,
    )
    word_form_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_forms.id", name="fk_exercise_item_options_word_form"),
        nullable=True,
    )
    sentence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentences.id", name="fk_exercise_item_options_sentence"),
        nullable=True,
    )
    wrong_variant_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentence_wrong_variants.id", name="fk_exercise_item_options_wrong_variant"),
        nullable=True,
    )
