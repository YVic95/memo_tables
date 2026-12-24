# creates the exercise_table_cell_sentences table (cell <-> example sentence link)
# fields:
# - cell_id (UUID, PK, FK exercise_table_cells.id CASCADE)
# - sentence_id (UUID, FK sentences.id, not null)

from sqlalchemy import Column, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from database import Base


class ExerciseTableCellSentence(Base):
    __tablename__ = "exercise_table_cell_sentences"
    __table_args__ = (
        Index("ix_exercise_table_cell_sentences_sentence_id", "sentence_id"),
    )

    cell_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "exercise_table_cells.id",
            name="fk_exercise_table_cell_sentences_cell",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    sentence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sentences.id", name="fk_exercise_table_cell_sentences_sentence"),
        nullable=False,
    )
