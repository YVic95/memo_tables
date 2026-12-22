"""add word_types to exercise blueprints and backfill noun for existing templates

Revision ID: 9f4b2d7c1a60
Revises: 3c6d9a1f2b40
Create Date: 2026-12-17
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9f4b2d7c1a60"
down_revision: Union[str, Sequence[str], None] = "3c6d9a1f2b40"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Word type applicability lives on each blueprint object inside the
    # rule-scoped template document (next to priority/rationale). Existing
    # blueprints were created before this field existed, so assign `noun` to
    # them explicitly; new blueprints receive AI-recommended/admin-edited values.
    op.execute(sa.text("""
        UPDATE grammar_rule_exercise_templates AS t
        SET template = jsonb_set(
            t.template,
            '{exercise_blueprints}',
            (
                SELECT COALESCE(
                    jsonb_agg(
                        CASE
                            WHEN jsonb_typeof(bp) = 'object' AND NOT (bp ? 'word_types')
                                THEN bp || '{"word_types": ["noun"]}'::jsonb
                            ELSE bp
                        END
                        ORDER BY ord
                    ),
                    '[]'::jsonb
                )
                FROM jsonb_array_elements(t.template->'exercise_blueprints')
                    WITH ORDINALITY AS e(bp, ord)
            ),
            false
        )
        WHERE jsonb_typeof(t.template->'exercise_blueprints') = 'array'
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        UPDATE grammar_rule_exercise_templates AS t
        SET template = jsonb_set(
            t.template,
            '{exercise_blueprints}',
            (
                SELECT COALESCE(
                    jsonb_agg(bp - 'word_types' ORDER BY ord),
                    '[]'::jsonb
                )
                FROM jsonb_array_elements(t.template->'exercise_blueprints')
                    WITH ORDINALITY AS e(bp, ord)
            ),
            false
        )
        WHERE jsonb_typeof(t.template->'exercise_blueprints') = 'array'
    """))
