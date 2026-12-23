"""add reviewed sentence-level incorrect variants

Revision ID: a3f1c8d6e420
Revises: a2c91e7b4d60
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3f1c8d6e420"
down_revision: Union[str, Sequence[str], None] = "a2c91e7b4d60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("sentence_wrong_variants",)


def _enable_rls() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY memo_tables_read_authenticated_{table} "
            f"ON public.{table} FOR SELECT TO authenticated USING (true)"
        )
        op.execute(
            f"CREATE POLICY memo_tables_write_admin_{table} "
            f"ON public.{table} FOR ALL TO authenticated "
            f"USING (auth.jwt() ->> 'role' = 'admin') "
            f"WITH CHECK (auth.jwt() ->> 'role' = 'admin')"
        )


def upgrade() -> None:
    op.create_table(
        "sentence_wrong_variants",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sentence_id", sa.UUID(), nullable=False),
        sa.Column("grammar_rule_id", sa.UUID(), nullable=False),
        sa.Column("target_segment_id", sa.UUID(), nullable=False),
        sa.Column("wrong_word_form_id", sa.UUID(), nullable=True),
        sa.Column("wrong_sentence_text", sa.Text(), nullable=False),
        sa.Column("reviewed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(
            ["sentence_id"], ["sentences.id"],
            name="fk_sentence_wrong_variants_sentence", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grammar_rule_id"], ["grammar_rules.id"],
            name="fk_sentence_wrong_variants_grammar_rule",
        ),
        sa.ForeignKeyConstraint(
            ["sentence_id", "target_segment_id"],
            ["sentence_segments.sentence_id", "sentence_segments.id"],
            name="fk_sentence_wrong_variants_target_segment",
        ),
        sa.ForeignKeyConstraint(
            ["wrong_word_form_id"], ["word_forms.id"],
            name="fk_sentence_wrong_variants_wrong_word_form",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sentence_wrong_variants_rule_reviewed",
        "sentence_wrong_variants",
        ["grammar_rule_id", "reviewed"],
    )
    op.create_index(
        "ix_sentence_wrong_variants_sentence_id",
        "sentence_wrong_variants",
        ["sentence_id"],
    )
    _enable_rls()


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_write_admin_sentence_wrong_variants "
        "ON public.sentence_wrong_variants"
    )
    op.execute(
        "DROP POLICY IF EXISTS memo_tables_read_authenticated_sentence_wrong_variants "
        "ON public.sentence_wrong_variants"
    )
    op.execute("ALTER TABLE public.sentence_wrong_variants DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_sentence_wrong_variants_sentence_id", table_name="sentence_wrong_variants")
    op.drop_index("ix_sentence_wrong_variants_rule_reviewed", table_name="sentence_wrong_variants")
    op.drop_table("sentence_wrong_variants")
