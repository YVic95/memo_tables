"""add sentence skeleton hash

Revision ID: 4ada4e698e38
Revises: 812c8de39854
Create Date: 2026-12-30 12:44:23.795079

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4ada4e698e38'
down_revision: Union[str, Sequence[str], None] = '812c8de39854'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "sentences",
        sa.Column("skeleton_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_sentences_language_skeleton",
        "sentences",
        ["language_id", "skeleton_hash"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_sentences_language_skeleton", table_name="sentences")
    op.drop_column("sentences", "skeleton_hash")
