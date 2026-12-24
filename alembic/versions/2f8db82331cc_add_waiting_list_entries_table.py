"""add waiting_list_entries table

Revision ID: 2f8db82331cc
Revises: a5c8e2d7b941
Create Date: 2026-12-24
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2f8db82331cc"
down_revision: Union[str, Sequence[str], None] = "a5c8e2d7b941"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "waiting_list_entries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=True),
        sa.Column("privacy_version", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(trim(email)) > 0 AND email LIKE '%@%'",
            name="ck_waiting_list_entries_email_valid",
        ),
        sa.CheckConstraint(
            "first_name IS NULL OR length(trim(first_name)) > 0",
            name="ck_waiting_list_entries_first_name_nonempty",
        ),
        sa.CheckConstraint(
            "length(trim(privacy_version)) = 10",
            name="ck_waiting_list_entries_privacy_version_length",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_waiting_list_entries_email_normalized",
        "waiting_list_entries",
        [sa.text("lower(trim(email))")],
        unique=True,
    )

    # RLS is owned by supabase/migrations/20261224000001_rls_waiting_list_entries.sql,
    # but Supabase migrations run before Alembic in scripts/migrate.sh, so on a
    # fresh stack that file is guarded-skipped (table not created yet). This
    # idempotent backstop applies the same policies after schema creation.
    # Emails are PII: no anon access, and authenticated access is admin-only
    # (deliberately unlike the read-for-authenticated pattern used elsewhere).
    # Supabase default privileges grant anon on public tables created by
    # postgres; revoke so anon ends up with no table access.
    op.execute("REVOKE ALL ON TABLE public.waiting_list_entries FROM anon")
    op.execute(
        "ALTER TABLE public.waiting_list_entries ENABLE ROW LEVEL SECURITY"
    )
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_read_admin_waiting_list_entries "
        "ON public.waiting_list_entries"
    )
    op.execute(
        "CREATE POLICY memo_tables_read_admin_waiting_list_entries "
        "ON public.waiting_list_entries FOR SELECT TO authenticated "
        "USING (auth.jwt() ->> 'role' = 'admin')"
    )
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_write_admin_waiting_list_entries "
        "ON public.waiting_list_entries"
    )
    op.execute(
        "CREATE POLICY memo_tables_write_admin_waiting_list_entries "
        "ON public.waiting_list_entries FOR ALL TO authenticated "
        "USING (auth.jwt() ->> 'role' = 'admin') "
        "WITH CHECK (auth.jwt() ->> 'role' = 'admin')"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.set_waiting_list_entries_updated_at()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER waiting_list_entries_set_updated_at
        BEFORE UPDATE ON public.waiting_list_entries
        FOR EACH ROW
        EXECUTE FUNCTION public.set_waiting_list_entries_updated_at()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS waiting_list_entries_set_updated_at "
        "ON public.waiting_list_entries"
    )
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_write_admin_waiting_list_entries "
        "ON public.waiting_list_entries"
    )
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_read_admin_waiting_list_entries "
        "ON public.waiting_list_entries"
    )
    op.drop_index(
        "uq_waiting_list_entries_email_normalized",
        table_name="waiting_list_entries",
    )
    op.drop_table("waiting_list_entries")
    op.execute(
        "DROP FUNCTION IF EXISTS public.set_waiting_list_entries_updated_at()"
    )
