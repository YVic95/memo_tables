"""add item-based learner exercise storage

Revision ID: a4b2d9e7c531
Revises: a3f1c8d6e420
Create Date: 2026-12-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4b2d9e7c531"
down_revision: Union[str, Sequence[str], None] = "a3f1c8d6e420"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("exercises", "exercise_items", "exercise_item_options", "exercise_pairs")
EXERCISE_KINDS = (
    "table", "wordTransformation", "sentenceTransformation", "variantSelection",
    "translationChoice", "translationSpelling", "translationMatch",
    "sentenceGapChoice", "sentenceGapLetters", "correctError",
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
        "exercises",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("grammar_rule_id", sa.UUID(), nullable=False),
        sa.Column("scenario_step_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("source_template_version", sa.Integer(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "kind IN (" + ", ".join(repr(kind) for kind in EXERCISE_KINDS) + ")",
            name="ck_exercises_kind",
        ),
        sa.CheckConstraint("status IN ('draft', 'approved', 'archived')", name="ck_exercises_status"),
        sa.CheckConstraint("position >= 0", name="ck_exercises_position_nonnegative"),
        sa.CheckConstraint(
            "source_template_version IS NULL OR source_template_version > 0",
            name="ck_exercises_template_version_positive",
        ),
        sa.ForeignKeyConstraint(
            ["grammar_rule_id"], ["grammar_rules.id"],
            name="fk_exercises_grammar_rule",
        ),
        sa.ForeignKeyConstraint(
            ["scenario_step_id"], ["video_scenario_steps.id"],
            name="fk_exercises_scenario_step",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "grammar_rule_id", "kind", "content_hash", name="uq_exercises_rule_kind_content_hash"
        ),
    )
    op.create_index("ix_exercises_step_position", "exercises", ["scenario_step_id", "position"])

    op.create_table(
        "exercise_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("exercise_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("prompt_kind", sa.String(length=24), nullable=False),
        sa.Column("response_kind", sa.String(length=24), nullable=False),
        sa.Column("correct_option_key", sa.String(), nullable=True),
        sa.Column("answer_text", sa.String(), nullable=True),
        sa.Column("prompt_text", sa.String(), nullable=True),
        sa.Column("prompt_base_word_id", sa.UUID(), nullable=True),
        sa.Column("prompt_word_form_id", sa.UUID(), nullable=True),
        sa.Column("prompt_sentence_id", sa.UUID(), nullable=True),
        sa.Column("target_segment_id", sa.UUID(), nullable=True),
        sa.Column("correct_sentence_id", sa.UUID(), nullable=True),
        sa.Column("wrong_variant_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "prompt_kind IN ('translation', 'sentence', 'sentenceChoice')",
            name="ck_exercise_items_prompt_kind",
        ),
        sa.CheckConstraint(
            "response_kind IN ('singleChoice', 'letterTiles', 'selectSentence')",
            name="ck_exercise_items_response_kind",
        ),
        sa.CheckConstraint("position >= 0", name="ck_exercise_items_position_nonnegative"),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercises.id"],
            name="fk_exercise_items_exercise", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["prompt_base_word_id"], ["base_words.id"], name="fk_exercise_items_prompt_base_word"
        ),
        sa.ForeignKeyConstraint(
            ["prompt_word_form_id"], ["word_forms.id"], name="fk_exercise_items_prompt_word_form"
        ),
        sa.ForeignKeyConstraint(
            ["prompt_sentence_id"], ["sentences.id"], name="fk_exercise_items_prompt_sentence"
        ),
        sa.ForeignKeyConstraint(
            ["target_segment_id"], ["sentence_segments.id"],
            name="fk_exercise_items_target_segment",
        ),
        sa.ForeignKeyConstraint(
            ["correct_sentence_id"], ["sentences.id"],
            name="fk_exercise_items_correct_sentence",
        ),
        sa.ForeignKeyConstraint(
            ["wrong_variant_id"], ["sentence_wrong_variants.id"],
            name="fk_exercise_items_wrong_variant",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exercise_id", "position", name="uq_exercise_items_position"),
    )
    op.create_index("ix_exercise_items_prompt_sentence_id", "exercise_items", ["prompt_sentence_id"])
    op.create_index("ix_exercise_items_target_segment_id", "exercise_items", ["target_segment_id"])

    op.create_table(
        "exercise_item_options",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("option_key", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=True),
        sa.Column("translation", sa.String(), nullable=True),
        sa.Column("base_word_id", sa.UUID(), nullable=True),
        sa.Column("word_form_id", sa.UUID(), nullable=True),
        sa.Column("sentence_id", sa.UUID(), nullable=True),
        sa.Column("wrong_variant_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "position >= 0", name="ck_exercise_item_options_position_nonnegative"
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["exercise_items.id"],
            name="fk_exercise_item_options_item", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_exercise_item_options_base_word"
        ),
        sa.ForeignKeyConstraint(
            ["word_form_id"], ["word_forms.id"], name="fk_exercise_item_options_word_form"
        ),
        sa.ForeignKeyConstraint(
            ["sentence_id"], ["sentences.id"], name="fk_exercise_item_options_sentence"
        ),
        sa.ForeignKeyConstraint(
            ["wrong_variant_id"], ["sentence_wrong_variants.id"],
            name="fk_exercise_item_options_wrong_variant",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("item_id", "option_key", name="uq_exercise_item_options_key"),
        sa.UniqueConstraint("item_id", "position", name="uq_exercise_item_options_position"),
    )

    op.create_table(
        "exercise_pairs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("exercise_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("base_word_id", sa.UUID(), nullable=False),
        sa.Column("word_form_id", sa.UUID(), nullable=True),
        sa.Column("word_snapshot", sa.String(), nullable=False),
        sa.Column("translation_snapshot", sa.String(), nullable=False),
        sa.CheckConstraint("position >= 0", name="ck_exercise_pairs_position_nonnegative"),
        sa.ForeignKeyConstraint(
            ["exercise_id"], ["exercises.id"],
            name="fk_exercise_pairs_exercise", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_exercise_pairs_base_word"
        ),
        sa.ForeignKeyConstraint(
            ["word_form_id"], ["word_forms.id"], name="fk_exercise_pairs_word_form"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("exercise_id", "position", name="uq_exercise_pairs_position"),
    )
    _enable_rls()


def downgrade() -> None:
    _disable_rls()
    op.drop_table("exercise_pairs")
    op.drop_table("exercise_item_options")
    op.drop_index("ix_exercise_items_target_segment_id", table_name="exercise_items")
    op.drop_index("ix_exercise_items_prompt_sentence_id", table_name="exercise_items")
    op.drop_table("exercise_items")
    op.drop_index("ix_exercises_step_position", table_name="exercises")
    op.drop_table("exercises")
