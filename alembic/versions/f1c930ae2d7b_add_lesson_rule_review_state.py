"""add lesson step rule review state and one-rule-per-step limit

Revision ID: f1c930ae2d7b
Revises: dc5a1f2b8a10
Create Date: 2026-12-12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1c930ae2d7b"
down_revision: Union[str, Sequence[str], None] = "dc5a1f2b8a10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "video_scenario_steps",
        sa.Column("requires_grammar_rule", sa.Boolean(), nullable=True),
    )
    op.execute(
        "UPDATE video_scenario_steps SET requires_grammar_rule = TRUE "
        "WHERE EXISTS (SELECT 1 FROM grammar_rule_video_scenario_steps link "
        "WHERE link.step_id = video_scenario_steps.id)"
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT step_id FROM grammar_rule_video_scenario_steps "
        "GROUP BY step_id HAVING COUNT(*) > 1) THEN "
        "RAISE EXCEPTION 'Cannot enforce one grammar rule per lesson step: duplicate links exist'; "
        "END IF; END $$"
    )
    op.create_unique_constraint(
        "uq_grammar_rule_video_step_single_rule",
        "grammar_rule_video_scenario_steps",
        ["step_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_grammar_rule_video_step_single_rule",
        "grammar_rule_video_scenario_steps",
        type_="unique",
    )
    op.drop_column("video_scenario_steps", "requires_grammar_rule")
