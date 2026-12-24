"""add ordered decision model chain to ai_settings

Revision ID: c7d4e8f10a2b
Revises: a5c8e2d7b941
Create Date: 2026-12-24

decision_models holds the admin-selected fallback chain (first healthy model
serves; rate limits move to the next). The single decision_model column stays
as the chain head for backward compatibility.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c7d4e8f10a2b"
down_revision: Union[str, Sequence[str], None] = "a5c8e2d7b941"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ai_settings",
        sa.Column("decision_models", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.execute(
        "UPDATE ai_settings SET decision_models = jsonb_build_array(decision_model) "
        "WHERE decision_model IS NOT NULL AND decision_model <> ''"
    )


def downgrade() -> None:
    op.drop_column("ai_settings", "decision_models")
