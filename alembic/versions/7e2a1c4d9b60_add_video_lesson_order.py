"""persist lesson order within language pair

Revision ID: 7e2a1c4d9b60
Revises: f1c930ae2d7b
Create Date: 2026-12-15
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7e2a1c4d9b60"
down_revision: Union[str, Sequence[str], None] = "f1c930ae2d7b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("video_scenarios", sa.Column("lesson_order", sa.Integer(), nullable=True))
    op.execute(
        sa.text(
            "WITH ranked AS ("
            " SELECT id, row_number() OVER (PARTITION BY language_pair_id "
            "ORDER BY created_at, id) AS position "
            "FROM video_scenarios"
            ") UPDATE video_scenarios AS scenario "
            "SET lesson_order = ranked.position FROM ranked WHERE scenario.id = ranked.id"
        )
    )
    op.alter_column("video_scenarios", "lesson_order", nullable=False)
    op.create_unique_constraint(
        "uq_video_scenarios_pair_order",
        "video_scenarios",
        ["language_pair_id", "lesson_order"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_video_scenarios_pair_order", "video_scenarios", type_="unique")
    op.drop_column("video_scenarios", "lesson_order")
