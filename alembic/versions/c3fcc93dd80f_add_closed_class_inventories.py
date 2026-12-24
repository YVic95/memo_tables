"""add closed class inventories

Revision ID: c3fcc93dd80f
Revises: 2243d7956d4b
Create Date: 2026-12-24

Phase 2 slice C (WORD_INGESTION_PIPELINE_PLAN.md §4.2, §12 Q10/Q11):
per-(language pair, closed category) inventory state and candidate items
with admin approval state and import linkage.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "c3fcc93dd80f"
down_revision: Union[str, Sequence[str], None] = "2243d7956d4b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "closed_class_inventories",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("language_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("native_language_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("word_category_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="collecting"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.String(), nullable=True),
        sa.Column("details", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('collecting', 'closed')",
            name="ck_closed_class_inventories_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["language_id"], ["languages.id"],
            name="fk_closed_class_inventories_language", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["native_language_id"], ["languages.id"],
            name="fk_closed_class_inventories_native", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["word_category_id"], ["word_categories.id"],
            name="fk_closed_class_inventories_category", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "language_id", "native_language_id", "word_category_id",
            name="uq_closed_class_inventories_pair_category",
        ),
    )
    op.create_table(
        "closed_class_inventory_items",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inventory_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("word_text", sa.String(), nullable=False),
        sa.Column("sense_hint", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(), nullable=False, server_default="candidate"),
        sa.Column("sources", JSONB(), nullable=True),
        sa.Column("base_word_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("import_details", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('candidate', 'approved', 'rejected', 'imported')",
            name="ck_closed_class_inventory_items_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["inventory_id"], ["closed_class_inventories.id"],
            name="fk_closed_class_inventory_items_inventory", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["base_word_id"], ["base_words.id"],
            name="fk_closed_class_inventory_items_base_word", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "inventory_id", "word_text", "sense_hint",
            name="uq_closed_class_inventory_items_word",
        ),
    )
    op.create_index(
        "ix_closed_class_inventory_items_inventory_id",
        "closed_class_inventory_items", ["inventory_id"],
    )
    op.create_index(
        "ix_closed_class_inventory_items_status",
        "closed_class_inventory_items", ["status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_closed_class_inventory_items_status",
        table_name="closed_class_inventory_items",
    )
    op.drop_index(
        "ix_closed_class_inventory_items_inventory_id",
        table_name="closed_class_inventory_items",
    )
    op.drop_table("closed_class_inventory_items")
    op.drop_table("closed_class_inventories")
