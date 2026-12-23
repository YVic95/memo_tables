"""add axes, stored table cells, and per-cell exercise data

Revision ID: a5c8e2d7b941
Revises: a4b2d9e7c531
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a5c8e2d7b941"
down_revision: Union[str, Sequence[str], None] = "a4b2d9e7c531"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "exercise_axes",
    "exercise_table_cells",
    "exercise_table_cell_parts",
    "exercise_cell_part_options",
    "exercise_table_cell_sentences",
    "exercise_table_cell_blanks",
)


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
        "exercise_axes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("exercise_id", sa.UUID(), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("grammar_rule_row_id", sa.UUID(), nullable=True),
        sa.Column("base_word_id", sa.UUID(), nullable=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("translation", sa.String(), nullable=True),
        sa.CheckConstraint("side IN ('row', 'column')", name="ck_exercise_axes_side"),
        sa.CheckConstraint("position >= 0", name="ck_exercise_axes_position_nonnegative"),
        sa.CheckConstraint(
            "(grammar_rule_row_id IS NOT NULL AND base_word_id IS NULL AND label IS NULL AND translation IS NULL) "
            "OR (grammar_rule_row_id IS NULL AND base_word_id IS NOT NULL AND label IS NULL AND translation IS NULL) "
            "OR (grammar_rule_row_id IS NULL AND base_word_id IS NULL AND label IS NOT NULL)",
            name="ck_exercise_axes_exactly_one_source",
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercises.id"],
            name="fk_exercise_axes_exercise", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grammar_rule_row_id"], ["grammar_rule_rows.id"],
            name="fk_exercise_axes_grammar_rule_row",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_exercise_axes_base_word"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exercise_id", "side", "position", name="uq_exercise_axes_position"),
    )
    op.create_index("ix_exercise_axes_exercise_id", "exercise_axes", ["exercise_id"])

    op.create_table(
        "exercise_table_cells",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("exercise_id", sa.UUID(), nullable=False),
        sa.Column("row_axis_id", sa.UUID(), nullable=False),
        sa.Column("column_axis_id", sa.UUID(), nullable=False),
        sa.Column("word_form_id", sa.UUID(), nullable=True),
        sa.Column("base_word_id", sa.UUID(), nullable=True),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column("translation", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercises.id"],
            name="fk_exercise_table_cells_exercise", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["row_axis_id"], ["exercise_axes.id"],
            name="fk_exercise_table_cells_row_axis", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["column_axis_id"], ["exercise_axes.id"],
            name="fk_exercise_table_cells_column_axis", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["word_form_id"], ["word_forms.id"], name="fk_exercise_table_cells_word_form"
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_exercise_table_cells_base_word"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exercise_id", "row_axis_id", "column_axis_id",
            name="uq_exercise_table_cells_intersection",
        ),
    )
    op.create_index("ix_exercise_table_cells_exercise_id", "exercise_table_cells", ["exercise_id"])

    op.create_table(
        "exercise_table_cell_parts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("cell_id", sa.UUID(), nullable=False),
        sa.Column("part_index", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("mode", sa.String(length=24), nullable=True),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column("word_form_id", sa.UUID(), nullable=True),
        sa.Column("base_word_id", sa.UUID(), nullable=True),
        sa.Column("source_kind", sa.String(length=32), nullable=True),
        sa.CheckConstraint("part_index >= 0", name="ck_exercise_table_cell_parts_index_nonnegative"),
        sa.CheckConstraint(
            "mode IS NULL OR mode IN ('selection', 'transformation')",
            name="ck_exercise_table_cell_parts_mode",
        ),
        sa.ForeignKeyConstraint(
            ["cell_id"], ["exercise_table_cells.id"],
            name="fk_exercise_table_cell_parts_cell", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["word_form_id"], ["word_forms.id"], name="fk_exercise_table_cell_parts_word_form"
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_exercise_table_cell_parts_base_word"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cell_id", "part_index", name="uq_exercise_table_cell_parts_index"),
    )

    op.create_table(
        "exercise_cell_part_options",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("cell_part_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_exercise_cell_part_options_position_nonnegative"),
        sa.ForeignKeyConstraint(
            ["cell_part_id"], ["exercise_table_cell_parts.id"],
            name="fk_exercise_cell_part_options_cell_part", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "cell_part_id", "position", name="uq_exercise_cell_part_options_position"
        ),
    )

    op.create_table(
        "exercise_table_cell_sentences",
        sa.Column("cell_id", sa.UUID(), nullable=False),
        sa.Column("sentence_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["cell_id"], ["exercise_table_cells.id"],
            name="fk_exercise_table_cell_sentences_cell", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sentence_id"], ["sentences.id"],
            name="fk_exercise_table_cell_sentences_sentence",
        ),
        sa.PrimaryKeyConstraint("cell_id"),
    )
    op.create_index(
        "ix_exercise_table_cell_sentences_sentence_id",
        "exercise_table_cell_sentences",
        ["sentence_id"],
    )

    op.create_table(
        "exercise_table_cell_blanks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("cell_id", sa.UUID(), nullable=False),
        sa.Column("sentence_segment_id", sa.UUID(), nullable=False),
        sa.Column("part_index", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "part_index IS NULL OR part_index >= 0",
            name="ck_exercise_table_cell_blanks_part_index_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["cell_id"], ["exercise_table_cells.id"],
            name="fk_exercise_table_cell_blanks_cell", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sentence_segment_id"], ["sentence_segments.id"],
            name="fk_exercise_table_cell_blanks_segment",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "cell_id", "sentence_segment_id", name="uq_exercise_table_cell_blanks_segment"
        ),
    )
    op.create_index(
        "ix_exercise_table_cell_blanks_segment_id",
        "exercise_table_cell_blanks",
        ["sentence_segment_id"],
    )

    _enable_rls()


def downgrade() -> None:
    _disable_rls()
    op.drop_index(
        "ix_exercise_table_cell_blanks_segment_id", table_name="exercise_table_cell_blanks"
    )
    op.drop_table("exercise_table_cell_blanks")
    op.drop_index(
        "ix_exercise_table_cell_sentences_sentence_id",
        table_name="exercise_table_cell_sentences",
    )
    op.drop_table("exercise_table_cell_sentences")
    op.drop_table("exercise_cell_part_options")
    op.drop_table("exercise_table_cell_parts")
    op.drop_index("ix_exercise_table_cells_exercise_id", table_name="exercise_table_cells")
    op.drop_table("exercise_table_cells")
    op.drop_index("ix_exercise_axes_exercise_id", table_name="exercise_axes")
    op.drop_table("exercise_axes")
