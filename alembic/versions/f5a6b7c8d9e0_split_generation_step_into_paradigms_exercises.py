"""split generation sequence step into paradigms (4) and exercises (5)

Revision ID: f5a6b7c8d9e0
Revises: d8a1f04c7b21
Create Date: 2026-12-25

"""

from alembic import op

revision = "f5a6b7c8d9e0"
down_revision = "d8a1f04c7b21"
branch_labels = None
depends_on = None

_OLD = (
    "step_key IN ('table_creation', 'closed_class_inventories', "
    "'open_class_words', 'generation')"
)
_NEW = (
    "step_key IN ('table_creation', 'closed_class_inventories', "
    "'open_class_words', 'paradigms', 'exercises')"
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        type_="check",
    )
    # The former combined step becomes step 4 (paradigms), preserving its
    # status/completion record; step 5 (exercises) starts pending and is
    # created lazily by the sequence CRUD.
    op.execute(
        "UPDATE word_ingestion_sequence_steps "
        "SET step_key = 'paradigms' WHERE step_key = 'generation'"
    )
    op.create_check_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        _NEW,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        type_="check",
    )
    op.execute(
        "DELETE FROM word_ingestion_sequence_steps WHERE step_key = 'exercises'"
    )
    op.execute(
        "UPDATE word_ingestion_sequence_steps "
        "SET step_key = 'generation' WHERE step_key = 'paradigms'"
    )
    op.create_check_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        _OLD,
    )
