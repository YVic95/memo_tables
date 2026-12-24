"""merge waiting list and word ingestion heads

Revision ID: bffd16f7791b
Revises: 2243d7956d4b, 88517d1904d3
Create Date: 2026-12-24 17:00:52.422061

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bffd16f7791b'
down_revision: Union[str, Sequence[str], None] = ('2243d7956d4b', '88517d1904d3')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
