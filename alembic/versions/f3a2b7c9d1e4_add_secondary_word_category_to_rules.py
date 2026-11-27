"""add secondary_word_category_id to canonical_rules and grammar_rules

Revision ID: f3a2b7c9d1e4
Revises: b7e1a94d6c02
Create Date: 2026-11-27 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a2b7c9d1e4'
down_revision: Union[str, Sequence[str], None] = 'b7e1a94d6c02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'canonical_rules',
        sa.Column(
            'secondary_word_category_id',
            sa.UUID(),
            sa.ForeignKey('word_categories.id', name='canonical_rules_secondary_word_category_id_fkey'),
            nullable=True,
        ),
    )
    op.add_column(
        'grammar_rules',
        sa.Column(
            'secondary_word_category_id',
            sa.UUID(),
            sa.ForeignKey('word_categories.id', name='grammar_rules_secondary_word_category_id_fkey'),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'grammar_rules_secondary_word_category_id_fkey', 'grammar_rules', type_='foreignkey'
    )
    op.drop_column('grammar_rules', 'secondary_word_category_id')
    op.drop_constraint(
        'canonical_rules_secondary_word_category_id_fkey', 'canonical_rules', type_='foreignkey'
    )
    op.drop_column('canonical_rules', 'secondary_word_category_id')
