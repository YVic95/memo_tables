"""add sense_hint to base_words key and seed composite/proper_noun/particle

Revision ID: e5a1c9d374b2
Revises: c7d4e8f10a2b
Create Date: 2026-12-24

sense_hint ('' = general sense) extends the word identity key so homographs
with different senses (banco bench vs bank) can coexist as separate rows
with separate translation sets. The three new categories are the slugs
decided in the word-ingestion plan §12 Q4; all are light/closed class.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "e5a1c9d374b2"
down_revision: Union[str, Sequence[str], None] = "c7d4e8f10a2b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_CATEGORIES = [
    ("Composite", "composite"),
    ("Proper noun", "proper_noun"),
    ("Particle", "particle"),
]


def upgrade() -> None:
    op.add_column(
        "base_words",
        sa.Column("sense_hint", sa.Text(), nullable=False, server_default=""),
    )
    op.drop_constraint(
        "uq_base_words_language_text_category", "base_words", type_="unique"
    )
    op.create_unique_constraint(
        "uq_base_words_language_text_category_sense",
        "base_words",
        ["language_id", "text", "word_category_id", "sense_hint"],
    )
    values_sql = ", ".join(
        f"(gen_random_uuid(), '{name}', '{slug}')" for name, slug in NEW_CATEGORIES
    )
    op.execute(
        f"""
        INSERT INTO word_categories (id, name, slug)
        VALUES {values_sql}
        ON CONFLICT (slug) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM word_categories WHERE slug IN ('composite', 'proper_noun', 'particle')"
    )
    op.drop_constraint(
        "uq_base_words_language_text_category_sense", "base_words", type_="unique"
    )
    op.create_unique_constraint(
        "uq_base_words_language_text_category",
        "base_words",
        ["language_id", "text", "word_category_id"],
    )
    op.drop_column("base_words", "sense_hint")
