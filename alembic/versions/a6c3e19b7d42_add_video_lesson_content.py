"""add video lesson scenarios, steps, media assets, and rule links

Revision ID: a6c3e19b7d42
Revises: c9a42d61e7b0
Create Date: 2026-12-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6c3e19b7d42"
down_revision: Union[str, Sequence[str], None] = "c9a42d61e7b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VIDEO_TABLES = (
    "video_scenarios",
    "video_scenario_steps",
    "video_scenario_step_timings",
    "video_scenario_assets",
    "video_scenario_subtitle_tracks",
    "grammar_rule_video_scenario_steps",
)


def upgrade() -> None:
    op.create_table(
        "video_scenarios",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("language_pair_id", sa.UUID(), nullable=False),
        sa.Column("source_project_id", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["language_pair_id"], ["language_pairs.pair_id"], name="fk_video_scenario_language_pair"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_video_scenarios_language_pair_id", "video_scenarios", ["language_pair_id"]
    )

    op.create_table(
        "video_scenario_steps",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("scenario_id", sa.UUID(), nullable=False),
        sa.Column("word_category_id", sa.UUID(), nullable=False),
        sa.Column("step_key", sa.String(), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.CheckConstraint("step_number > 0", name="ck_video_scenario_step_number_positive"),
        sa.ForeignKeyConstraint(
            ["scenario_id"],
            ["video_scenarios.id"],
            name="fk_video_scenario_step_scenario",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["word_category_id"],
            ["word_categories.id"],
            name="fk_video_scenario_step_word_category",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scenario_id", "step_key", name="uq_video_scenario_step_key"),
        sa.UniqueConstraint("scenario_id", "step_number", name="uq_video_scenario_step_number"),
    )
    op.create_index("ix_video_scenario_steps_scenario_id", "video_scenario_steps", ["scenario_id"])
    op.create_index(
        "ix_video_scenario_steps_word_category_id",
        "video_scenario_steps",
        ["word_category_id"],
    )

    op.create_table(
        "video_scenario_step_timings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("step_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint("position >= 0", name="ck_video_scenario_step_timing_position_nonnegative"),
        sa.CheckConstraint("start_ms >= 0", name="ck_video_scenario_step_start_nonnegative"),
        sa.CheckConstraint(
            "end_ms IS NULL OR end_ms >= start_ms",
            name="ck_video_scenario_step_timing_range_valid",
        ),
        sa.ForeignKeyConstraint(
            ["step_id"],
            ["video_scenario_steps.id"],
            name="fk_video_scenario_step_timing_step",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("step_id", "position", name="uq_video_scenario_step_timing_position"),
    )
    op.create_index(
        "ix_video_scenario_step_timings_step_id", "video_scenario_step_timings", ["step_id"]
    )

    op.create_table(
        "video_scenario_assets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("scenario_id", sa.UUID(), nullable=False),
        sa.Column("asset_kind", sa.String(), nullable=False),
        sa.Column(
            "storage_bucket", sa.String(), server_default="lesson-media", nullable=False
        ),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("original_relative_path", sa.Text(), nullable=True),
        sa.Column("content_type", sa.String(), nullable=True),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "asset_kind IN ('video', 'subtitle', 'html_entry', 'html_asset', 'archive', 'manifest', 'other')",
            name="ck_video_scenario_asset_kind",
        ),
        sa.CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes >= 0",
            name="ck_video_scenario_asset_size_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["scenario_id"],
            ["video_scenarios.id"],
            name="fk_video_scenario_asset_scenario",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "storage_bucket", "object_key", name="uq_video_scenario_asset_storage_object"
        ),
        sa.UniqueConstraint("id", "scenario_id", name="uq_video_scenario_asset_id_scenario"),
    )
    op.create_index(
        "ix_video_scenario_assets_scenario_kind",
        "video_scenario_assets",
        ["scenario_id", "asset_kind"],
    )

    op.create_table(
        "video_scenario_subtitle_tracks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("scenario_id", sa.UUID(), nullable=False),
        sa.Column("asset_id", sa.UUID(), nullable=False),
        sa.Column("language_code", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=True),
        sa.Column("format", sa.String(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint(
            "position >= 0", name="ck_video_scenario_subtitle_position_nonnegative"
        ),
        sa.ForeignKeyConstraint(
            ["scenario_id"],
            ["video_scenarios.id"],
            name="fk_video_scenario_subtitle_track_scenario",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["asset_id", "scenario_id"],
            ["video_scenario_assets.id", "video_scenario_assets.scenario_id"],
            name="fk_video_subtitle_track_asset_scenario",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_id", name="uq_video_scenario_subtitle_track_asset"),
        sa.UniqueConstraint(
            "scenario_id", "position", name="uq_video_scenario_subtitle_track_position"
        ),
    )

    op.create_table(
        "grammar_rule_video_scenario_steps",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("grammar_rule_id", sa.UUID(), nullable=False),
        sa.Column("step_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["grammar_rule_id"],
            ["grammar_rules.id"],
            name="fk_grammar_rule_video_step_rule",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["step_id"],
            ["video_scenario_steps.id"],
            name="fk_grammar_rule_video_step_step",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("grammar_rule_id", "step_id", name="uq_grammar_rule_video_step"),
    )
    op.create_index(
        "ix_grammar_rule_video_scenario_steps_rule_id",
        "grammar_rule_video_scenario_steps",
        ["grammar_rule_id"],
    )
    op.create_index(
        "ix_grammar_rule_video_scenario_steps_step_id",
        "grammar_rule_video_scenario_steps",
        ["step_id"],
    )

    for table in VIDEO_TABLES:
        op.execute(
            f"""
            DO $$
            BEGIN
                ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
                EXECUTE 'CREATE POLICY memo_tables_read_authenticated_{table}
                    ON public.{table} FOR SELECT TO authenticated USING (true)';
                EXECUTE 'CREATE POLICY memo_tables_write_admin_{table}
                    ON public.{table} FOR ALL TO authenticated
                    USING (auth.jwt() ->> ''role'' = ''admin'')
                    WITH CHECK (auth.jwt() ->> ''role'' = ''admin'')';
            END $$;
            """
        )


def downgrade() -> None:
    for table in reversed(VIDEO_TABLES):
        op.execute(
            f"""
            DO $$
            BEGIN
                EXECUTE 'DROP POLICY IF EXISTS memo_tables_write_admin_{table} ON public.{table}';
                EXECUTE 'DROP POLICY IF EXISTS memo_tables_read_authenticated_{table} ON public.{table}';
                ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY;
            END $$;
            """
        )

    op.drop_index(
        "ix_grammar_rule_video_scenario_steps_step_id",
        table_name="grammar_rule_video_scenario_steps",
    )
    op.drop_index(
        "ix_grammar_rule_video_scenario_steps_rule_id",
        table_name="grammar_rule_video_scenario_steps",
    )
    op.drop_table("grammar_rule_video_scenario_steps")
    op.drop_table("video_scenario_subtitle_tracks")
    op.drop_index("ix_video_scenario_assets_scenario_kind", table_name="video_scenario_assets")
    op.drop_table("video_scenario_assets")
    op.drop_index(
        "ix_video_scenario_step_timings_step_id", table_name="video_scenario_step_timings"
    )
    op.drop_table("video_scenario_step_timings")
    op.drop_index("ix_video_scenario_steps_scenario_id", table_name="video_scenario_steps")
    op.drop_index(
        "ix_video_scenario_steps_word_category_id", table_name="video_scenario_steps"
    )
    op.drop_table("video_scenario_steps")
    op.drop_index("ix_video_scenarios_language_pair_id", table_name="video_scenarios")
    op.drop_table("video_scenarios")
