"""add persisted AI provider and model settings

Revision ID: dc5a1f2b8a10
Revises: a6c3e19b7d42
Create Date: 2026-12-12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "dc5a1f2b8a10"
down_revision: Union[str, Sequence[str], None] = "a6c3e19b7d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_ai_settings_singleton"),
        sa.CheckConstraint("provider IN ('opencode', 'openrouter')", name="ck_ai_settings_provider"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "INSERT INTO ai_settings (id, provider, model) "
        "VALUES (1, 'openrouter', 'anthropic/claude-haiku-5.5')"
    )


def downgrade() -> None:
    op.drop_table("ai_settings")
