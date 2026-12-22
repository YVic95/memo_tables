"""add a separate OpenRouter decision model setting

Revision ID: 4d8c2f6a1b30
Revises: 9f4b2d7c1a60
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4d8c2f6a1b30"
down_revision: Union[str, Sequence[str], None] = "9f4b2d7c1a60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ai_settings",
        sa.Column("decision_provider", sa.String(length=32), nullable=False, server_default="openrouter"),
    )
    op.add_column(
        "ai_settings",
        sa.Column("decision_model", sa.String(length=255), nullable=False, server_default="anthropic/claude-haiku-5.5"),
    )
    op.create_check_constraint(
        "ck_ai_settings_decision_provider",
        "ai_settings",
        "decision_provider = 'openrouter'",
    )


def downgrade() -> None:
    op.drop_constraint("ck_ai_settings_decision_provider", "ai_settings", type_="check")
    op.drop_column("ai_settings", "decision_model")
    op.drop_column("ai_settings", "decision_provider")
