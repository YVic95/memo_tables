# creates the exercise_table_cell_blanks table (blanked segment inside a cell sentence)
# fields:
# - id (UUID, primary key)
# - cell_id (FK exercise_table_cells.id CASCADE, not null)
# - sentence_segment_id (FK sentence_segments.id, not null)
# - part_index (int, nullable)

import uuid
from sqlalchemy import Column, Integer, ForeignKey, CheckConstraint, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseTableCellBlank(Base):
    __tablename__ = "exercise_table_cell_blanks"
    __table_args__ = (
        CheckConstraint(
            "part_index IS NULL OR part_index >= 0",
            name="ck_exercise_table_cell_blanks_part_index_nonnegative",
        ),
        UniqueConstraint("cell_id", "sentence_segment_id", name="uq_exercise_table_cell_blanks_segment"),
        Index("ix_exercise_table_cell_blanks_segment_id", "sentence_segment_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cell_id = Column(
        UUID(as_uuid=True),
        ForeignKey("exercise_table_cells.id", name="fk_exercise_table_cell_blanks_cell", ondelete="CASCADE"),
        nullable=False,
    )
    sentence_segment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentence_segments.id", name="fk_exercise_table_cell_blanks_segment"),
        nullable=False,
    )
    part_index = Column(Integer, nullable=True)
