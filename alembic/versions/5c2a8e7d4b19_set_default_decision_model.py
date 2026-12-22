"""set the initial decision model to an OpenRouter Decisions model

Revision ID: 5c2a8e7d4b19
Revises: 4d8c2f6a1b30
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op


revision: str = "5c2a8e7d4b19"
down_revision: Union[str, Sequence[str], None] = "4d8c2f6a1b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE ai_settings "
        "SET decision_model = 'perplexity/pplx-decider-v1.3:free' "
        "WHERE decision_model = 'anthropic/claude-haiku-5.5'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE ai_settings "
        "SET decision_model = 'anthropic/claude-haiku-5.5' "
        "WHERE decision_model = 'perplexity/pplx-decider-v1.3:free'"
    )
