# creates the exercise_axes table (row/column axes of a table exercise)
# fields:
# - id (UUID, primary key)
# - exercise_id (UUID, FK exercises.id CASCADE, not null)
# - side (string 8: row|column, not null)
# - position (int, not null)
# - grammar_rule_row_id / base_word_id / label(+translation): exactly one source

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseAxis(Base):
    __tablename__ = "exercise_axes"
    __table_args__ = (
        CheckConstraint("side IN ('row', 'column')", name="ck_exercise_axes_side"),
        CheckConstraint("position >= 0", name="ck_exercise_axes_position_nonnegative"),
        CheckConstraint(
            "(grammar_rule_row_id IS NOT NULL AND base_word_id IS NULL AND label IS NULL AND translation IS NULL) "
            "OR (grammar_rule_row_id IS NULL AND base_word_id IS NOT NULL AND label IS NULL AND translation IS NULL) "
            "OR (grammar_rule_row_id IS NULL AND base_word_id IS NULL AND label IS NOT NULL)",
            name="ck_exercise_axes_exactly_one_source",
        ),
        UniqueConstraint("exercise_id", "side", "position", name="uq_exercise_axes_position"),
        Index("ix_exercise_axes_exercise_id", "exercise_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exercise_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercises.id", name="fk_exercise_axes_exercise", ondelete="CASCADE"),
        nullable=False,
    )
    side = Column(String(8), nullable=False)
    position = Column(Integer, nullable=False)
    grammar_rule_row_id = Column(
        UUID(as_uuid=True),
        ForeignKey("grammar_rule_rows.id", name="fk_exercise_axes_grammar_rule_row"),
        nullable=True,
    )
    base_word_id = Column(
        UUID(as_uuid=True), ForeignKey("base_words.id", name="fk_exercise_axes_base_word"), nullable=True
    )
    label = Column(String, nullable=True)
    translation = Column(String, nullable=True)
