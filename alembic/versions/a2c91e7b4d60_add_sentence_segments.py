"""add ordered sentence segments and contextual translations

Revision ID: a2c91e7b4d60
Revises: b410a6d9c2e1
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a2c91e7b4d60"
down_revision: Union[str, Sequence[str], None] = "b410a6d9c2e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("sentence_segments", "sentence_segment_translations")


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


def _disable_rls() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS memo_tables_write_admin_{table} ON public.{table}")
        op.execute(f"DROP POLICY IF EXISTS memo_tables_read_authenticated_{table} ON public.{table}")
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.create_table(
        "sentence_segments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sentence_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("base_word_id", sa.UUID(), nullable=False),
        sa.Column("word_form_id", sa.UUID(), nullable=True),
        sa.CheckConstraint("position >= 0", name="ck_sentence_segments_position_nonnegative"),
        sa.ForeignKeyConstraint(
            ["sentence_id"], ["sentences.id"],
            name="fk_sentence_segments_sentence", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_sentence_segments_base_word"
        ),
        sa.ForeignKeyConstraint(
            ["word_form_id"], ["word_forms.id"], name="fk_sentence_segments_word_form"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sentence_id", "position", name="uq_sentence_segments_position"),
        sa.UniqueConstraint("sentence_id", "id", name="uq_sentence_segments_sentence_id_id"),
    )
    op.create_index(
        "ix_sentence_segments_base_word_id", "sentence_segments", ["base_word_id"]
    )
    op.create_index(
        "ix_sentence_segments_word_form_id", "sentence_segments", ["word_form_id"]
    )

    op.create_table(
        "sentence_segment_translations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sentence_segment_id", sa.UUID(), nullable=False),
        sa.Column("language_id", sa.UUID(), nullable=False),
        sa.Column("translation", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["sentence_segment_id"], ["sentence_segments.id"],
            name="fk_sentence_segment_translations_segment", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["language_id"], ["languages.id"], name="fk_sentence_segment_translations_language"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sentence_segment_id", "language_id", name="uq_sentence_segment_translation_language"
        ),
    )
    op.create_index(
        "ix_sentence_segment_translations_language_id",
        "sentence_segment_translations",
        ["language_id"],
    )
    _enable_rls()


def downgrade() -> None:
    _disable_rls()
    op.drop_index(
        "ix_sentence_segment_translations_language_id",
        table_name="sentence_segment_translations",
    )
    op.drop_table("sentence_segment_translations")
    op.drop_index("ix_sentence_segments_word_form_id", table_name="sentence_segments")
    op.drop_index("ix_sentence_segments_base_word_id", table_name="sentence_segments")
    op.drop_table("sentence_segments")
