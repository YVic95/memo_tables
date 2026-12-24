# creates the exercise_table_cells table (one cell per row x column axis pair)
# fields:
# - id (UUID, primary key)
# - exercise_id / row_axis_id / column_axis_id (FKs CASCADE, not null)
# - word_form_id / base_word_id (nullable FKs)
# - value (string, not null), translation (nullable)

import uuid
from sqlalchemy import Column, String, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseTableCell(Base):
    __tablename__ = "exercise_table_cells"
    __table_args__ = (
        UniqueConstraint(
            "exercise_id", "row_axis_id", "column_axis_id",
            name="uq_exercise_table_cells_intersection",
        ),
        Index("ix_exercise_table_cells_exercise_id", "exercise_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exercise_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercises.id", name="fk_exercise_table_cells_exercise", ondelete="CASCADE"),
        nullable=False,
    )
    row_axis_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercise_axes.id", name="fk_exercise_table_cells_row_axis", ondelete="CASCADE"),
        nullable=False,
    )
    column_axis_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercise_axes.id", name="fk_exercise_table_cells_column_axis", ondelete="CASCADE"),
        nullable=False,
    )
    word_form_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_forms.id", name="fk_exercise_table_cells_word_form"),
        nullable=True,
    )
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_exercise_table_cells_base_word"),
        nullable=True,
    )
    value = Column(String, nullable=False)
    translation = Column(String, nullable=True)
