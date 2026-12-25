"""add generation sequence step (Phase 3 step 4 in the forced sequence)

Revision ID: d8a1f04c7b21
Revises: c3fcc93dd80f
Create Date: 2026-12-25

"""

from alembic import op

revision = "d8a1f04c7b21"
down_revision = "c3fcc93dd80f"
branch_labels = None
depends_on = None

_OLD = "step_key IN ('table_creation', 'closed_class_inventories', 'open_class_words')"
_NEW = "step_key IN ('table_creation', 'closed_class_inventories', 'open_class_words', 'generation')"


def upgrade() -> None:
    op.drop_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        type_="check",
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
    op.create_check_constraint(
        "ck_word_ingestion_sequence_steps_key_valid",
        "word_ingestion_sequence_steps",
        _OLD,
    )
