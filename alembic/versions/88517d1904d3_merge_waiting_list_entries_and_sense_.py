"""merge waiting_list_entries and sense_hint heads

Revision ID: 88517d1904d3
Revises: 2f8db82331cc, e5a1c9d374b2
Create Date: 2026-12-24 13:22:37.679447

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '88517d1904d3'
down_revision: Union[str, Sequence[str], None] = ('2f8db82331cc', 'e5a1c9d374b2')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
