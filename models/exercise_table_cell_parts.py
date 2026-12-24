# creates the exercise_table_cell_parts table (decomposed parts of a cell)
# fields:
# - id (UUID, primary key)
# - cell_id (FK exercise_table_cells.id CASCADE, not null)
# - part_index (int, not null), role (string 32, not null)
# - mode (string 24 nullable: selection|transformation)
# - value (string, not null), word_form_id/base_word_id/source_kind nullable

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseTableCellPart(Base):
    __tablename__ = "exercise_table_cell_parts"
    __table_args__ = (
        CheckConstraint("part_index >= 0", name="ck_exercise_table_cell_parts_index_nonnegative"),
        CheckConstraint(
            "mode IS NULL OR mode IN ('selection', 'transformation')",
            name="ck_exercise_table_cell_parts_mode",
        ),
        UniqueConstraint("cell_id", "part_index", name="uq_exercise_table_cell_parts_index"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cell_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercise_table_cells.id", name="fk_exercise_table_cell_parts_cell", ondelete="CASCADE"),
        nullable=False,
    )
    part_index = Column(Integer, nullable=False)
    role = Column(String(32), nullable=False)
    mode = Column(String(24), nullable=True)
    value = Column(String, nullable=False)
    word_form_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_forms.id", name="fk_exercise_table_cell_parts_word_form"),
        nullable=True,
    )
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_exercise_table_cell_parts_base_word"),
        nullable=True,
    )
    source_kind = Column(String(32), nullable=True)
