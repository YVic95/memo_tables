"""Closed-class inventory state (plan §4.2, §12 Q10/Q11).

One inventory per (target language, native language, word category): the
admin-approved candidate list for a finite closed class, its per-word
approval state, and whether the category+pair is closed/exhaustive.
Light-pipeline import links each item to its created BaseWord.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json_column():
    return Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)


INVENTORY_STATUSES = ("collecting", "closed")
INVENTORY_ITEM_STATUSES = ("candidate", "approved", "rejected", "imported")


class ClosedClassInventory(Base):
    __tablename__ = "closed_class_inventories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    language_id = Column(
        UUID(as_uuid=True),
        ForeignKey("languages.id", name="fk_closed_class_inventories_language", ondelete="CASCADE"),
        nullable=False,
    )
    native_language_id = Column(
        UUID(as_uuid=True),
        ForeignKey("languages.id", name="fk_closed_class_inventories_native", ondelete="CASCADE"),
        nullable=False,
    )
    word_category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("word_categories.id", name="fk_closed_class_inventories_category", ondelete="CASCADE"),
        nullable=False,
    )
    status = Column(String, nullable=False, default="collecting")
    closed_at = Column(DateTime(timezone=True), nullable=True)
    closed_by = Column(String, nullable=True)
    details = _json_column()
    created_at = Column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "language_id", "native_language_id", "word_category_id",
            name="uq_closed_class_inventories_pair_category",
        ),
        CheckConstraint(
            "status IN ('collecting', 'closed')",
            name="ck_closed_class_inventories_status_valid",
        ),
    )


class ClosedClassInventoryItem(Base):
    __tablename__ = "closed_class_inventory_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    inventory_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "closed_class_inventories.id",
            name="fk_closed_class_inventory_items_inventory",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    word_text = Column(String, nullable=False)
    sense_hint = Column(Text, nullable=False, default="")
    status = Column(String, nullable=False, default="candidate")
    # Provenance: [{"type": "blueprint"|"lesson_markdown"|"existing_word", ...}]
    sources = _json_column()
    base_word_id = Column(
        UUID(as_uuid=True),
        ForeignKey("base_words.id", name="fk_closed_class_inventory_items_base_word", ondelete="SET NULL"),
        nullable=True,
    )
    import_details = _json_column()
    created_at = Column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "inventory_id", "word_text", "sense_hint",
            name="uq_closed_class_inventory_items_word",
        ),
        CheckConstraint(
            "status IN ('candidate', 'approved', 'rejected', 'imported')",
            name="ck_closed_class_inventory_items_status_valid",
        ),
        Index("ix_closed_class_inventory_items_status", "status"),
    )
