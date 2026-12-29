"""merge waitlist double opt-in and stub morphology heads

Revision ID: 812c8de39854
Revises: 9d85f4edc5a9, b7c2e91af004
Create Date: 2026-12-29 13:03:59.077187

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '812c8de39854'
down_revision: Union[str, Sequence[str], None] = ('9d85f4edc5a9', 'b7c2e91af004')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
