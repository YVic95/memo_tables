# creates the exercise_pairs table (snapshot pairs of a translation-match exercise)
# fields:
# - id (UUID, primary key)
# - exercise_id (FK exercises.id CASCADE, not null), position (int, not null)
# - base_word_id (FK base_words.id, not null), word_form_id (nullable FK)
# - word_snapshot / translation_snapshot (string, not null)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExercisePair(Base):
    __tablename__ = "exercise_pairs"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_exercise_pairs_position_nonnegative"),
        UniqueConstraint("exercise_id", "position", name="uq_exercise_pairs_position"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exercise_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercises.id", name="fk_exercise_pairs_exercise", ondelete="CASCADE"),
        nullable=False,
    )
    position = Column(Integer, nullable=False)
    base_word_id = Column(
        UUID(as_uuid=True), ForeignKey("base_words.id", name="fk_exercise_pairs_base_word"), nullable=False
    )
    word_form_id = Column(
        UUID(as_uuid=True), ForeignKey("word_forms.id", name="fk_exercise_pairs_word_form"), nullable=True
    )
    word_snapshot = Column(String, nullable=False)
    translation_snapshot = Column(String, nullable=False)
