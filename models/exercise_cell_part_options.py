# creates the exercise_cell_part_options table (selection options for a cell part)
# fields:
# - id (UUID, primary key)
# - cell_part_id (FK exercise_table_cell_parts.id CASCADE, not null)
# - position (int, not null), text (string, not null)

import uuid
from sqlalchemy import Column, String, Integer, ForeignKey, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseCellPartOption(Base):
    __tablename__ = "exercise_cell_part_options"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_exercise_cell_part_options_position_nonnegative"),
        UniqueConstraint("cell_part_id", "position", name="uq_exercise_cell_part_options_position"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cell_part_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "exercise_table_cell_parts.id",
            name="fk_exercise_cell_part_options_cell_part",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    position = Column(Integer, nullable=False)
    text = Column(String, nullable=False)
