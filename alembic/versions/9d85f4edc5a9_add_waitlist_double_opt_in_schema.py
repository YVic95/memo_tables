"""add waitlist double opt-in schema

Revision ID: 9d85f4edc5a9
Revises: bffd16f7791b
Create Date: 2026-12-28 18:15:38.273373

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9d85f4edc5a9'
down_revision: Union[str, Sequence[str], None] = 'bffd16f7791b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "waiting_list_entries",
        sa.Column("confirmation_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "waiting_list_entries",
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "waiting_list_entries",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE waiting_list_entries SET confirmed_at = created_at "
        "WHERE confirmed_at IS NULL"
    )
    op.create_index(
        "uq_waiting_list_entries_confirmation_token_hash",
        "waiting_list_entries",
        ["confirmation_token_hash"],
        unique=True,
        postgresql_where=sa.text("confirmation_token_hash IS NOT NULL"),
    )

    op.create_table(
        "waiting_list_rate_limit_counters",
        sa.Column("subject_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('ip', 'email')",
            name="ck_waiting_list_rate_limit_counters_kind_valid",
        ),
        sa.CheckConstraint(
            "count >= 0",
            name="ck_waiting_list_rate_limit_counters_count_nonnegative",
        ),
        sa.PrimaryKeyConstraint(
            "subject_hash",
            "kind",
            "window_start",
            name="uq_waiting_list_rate_limit_counters_subject_kind_window",
        ),
    )

    # The Edge Function reaches this table through service_role-only RPCs.
    # No direct anon/authenticated access or policies are intended.
    op.execute(
        "REVOKE ALL ON TABLE public.waiting_list_rate_limit_counters "
        "FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        "ALTER TABLE public.waiting_list_rate_limit_counters "
        "ENABLE ROW LEVEL SECURITY"
    )


def downgrade() -> None:
    op.drop_table("waiting_list_rate_limit_counters")
    op.drop_index(
        "uq_waiting_list_entries_confirmation_token_hash",
        table_name="waiting_list_entries",
    )
    op.drop_column("waiting_list_entries", "confirmed_at")
    op.drop_column("waiting_list_entries", "token_expires_at")
    op.drop_column("waiting_list_entries", "confirmation_token_hash")
