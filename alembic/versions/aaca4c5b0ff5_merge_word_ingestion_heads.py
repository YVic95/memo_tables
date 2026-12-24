"""merge alembic heads e5a1c9d374b2 and 2f8db82331cc

Revision ID: aaca4c5b0ff5
Revises: e5a1c9d374b2, 2f8db82331cc
Create Date: 2026-12-24

The word-ingestion Phase 1 chain (…c7d4e8f10a2b -> e5a1c9d374b2) and the
waiting-list migration (2f8db82331cc) both descend from a5c8e2d7b941,
leaving two heads. This empty merge restores a single head so
`alembic upgrade head` works again.
"""

from typing import Sequence, Union


revision: str = "aaca4c5b0ff5"
down_revision: Union[str, Sequence[str], None] = ("e5a1c9d374b2", "2f8db82331cc")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
