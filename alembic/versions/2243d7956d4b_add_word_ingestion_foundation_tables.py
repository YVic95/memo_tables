"""add word ingestion foundation tables

Revision ID: 2243d7956d4b
Revises: aaca4c5b0ff5
Create Date: 2026-12-24

Phase 2 foundations (WORD_INGESTION_PIPELINE_PLAN.md §7.3, §10.1, §10.4,
Appendix A.7):
- word_tasks: stub/partial/needs-review work queue, one pending task per word
- word_ingestion_decisions: persisted decide()/escalation log + admin overrides
- word_ingestion_sequence_steps: forced-sequence gate state (§12 Q10)
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "2243d7956d4b"
down_revision: Union[str, Sequence[str], None] = "aaca4c5b0ff5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "word_tasks",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("base_word_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger", sa.String(), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("suggested_category_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("suggested_rule_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("details", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'partial', 'done', 'failed', 'needs_review')",
            name="ck_word_tasks_status_valid",
        ),
        sa.CheckConstraint(
            "trigger IN ('manual_form', 'sentence_stub', 'backfill', 'prefill_list', 'inventory', 'light_gap')",
            name="ck_word_tasks_trigger_valid",
        ),
        sa.CheckConstraint("depth >= 0", name="ck_word_tasks_depth_nonnegative"),
        sa.CheckConstraint("attempts >= 0", name="ck_word_tasks_attempts_nonnegative"),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"], name="fk_word_tasks_base_word", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["suggested_category_id"], ["word_categories.id"],
            name="fk_word_tasks_suggested_category", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["suggested_rule_id"], ["grammar_rules.id"],
            name="fk_word_tasks_suggested_rule", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_word_tasks_base_word_id", "word_tasks", ["base_word_id"])
    op.create_index("ix_word_tasks_status", "word_tasks", ["status"])
    op.execute(
        "CREATE UNIQUE INDEX uq_word_tasks_one_pending_per_word "
        "ON word_tasks (base_word_id) WHERE status = 'pending'"
    )

    op.create_table(
        "word_ingestion_decisions",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("base_word_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("word_text", sa.String(), nullable=False),
        sa.Column("language_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("word_category_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("family", sa.String(), nullable=False),
        sa.Column("question_key", sa.String(), nullable=False),
        sa.Column("grammar_rule_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("scenario_step_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("exercise_kind", sa.String(), nullable=True),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("probability", sa.Float(), nullable=True),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("confident", sa.Boolean(), nullable=True),
        sa.Column("source_model", sa.String(), nullable=True),
        sa.Column("tier", sa.Integer(), nullable=True),
        sa.Column("answers", JSONB(), nullable=True),
        sa.Column("escalation_trail", JSONB(), nullable=True),
        sa.Column("raw", JSONB(), nullable=True),
        sa.Column("admin_override", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "family IN ('classification', 'suitability', 'language_check', 'stub_category')",
            name="ck_word_ingestion_decisions_family_valid",
        ),
        sa.CheckConstraint(
            "probability IS NULL OR (probability >= 0 AND probability <= 1)",
            name="ck_word_ingestion_decisions_probability_range",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"],
            name="fk_word_ingestion_decisions_base_word", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["language_id"], ["languages.id"],
            name="fk_word_ingestion_decisions_language", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["word_category_id"], ["word_categories.id"],
            name="fk_word_ingestion_decisions_category", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["grammar_rule_id"], ["grammar_rules.id"],
            name="fk_word_ingestion_decisions_rule", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["scenario_step_id"], ["video_scenario_steps.id"],
            name="fk_word_ingestion_decisions_step", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_word_ingestion_decisions_base_word_id", "word_ingestion_decisions", ["base_word_id"])
    op.create_index("ix_word_ingestion_decisions_word_text", "word_ingestion_decisions", ["word_text"])
    op.create_index("ix_word_ingestion_decisions_created_at", "word_ingestion_decisions", ["created_at"])

    op.create_table(
        "word_ingestion_sequence_steps",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_key", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.String(), nullable=True),
        sa.Column("details", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "step_key IN ('table_creation', 'closed_class_inventories', 'open_class_words')",
            name="ck_word_ingestion_sequence_steps_key_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'overridden')",
            name="ck_word_ingestion_sequence_steps_status_valid",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("step_key", name="uq_word_ingestion_sequence_steps_key"),
    )


def downgrade() -> None:
    op.drop_table("word_ingestion_sequence_steps")
    op.drop_index("ix_word_ingestion_decisions_created_at", table_name="word_ingestion_decisions")
    op.drop_index("ix_word_ingestion_decisions_word_text", table_name="word_ingestion_decisions")
    op.drop_index("ix_word_ingestion_decisions_base_word_id", table_name="word_ingestion_decisions")
    op.drop_table("word_ingestion_decisions")
    op.execute("DROP INDEX IF EXISTS uq_word_tasks_one_pending_per_word")
    op.drop_index("ix_word_tasks_status", table_name="word_tasks")
    op.drop_index("ix_word_tasks_base_word_id", table_name="word_tasks")
    op.drop_table("word_tasks")
