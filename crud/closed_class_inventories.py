"""CRUD for closed-class inventories and items (plan §4.2, §12 Q10).

Convention match crud/table_data.py: writes take commit=True, else flush.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.closed_class_inventories import (
    INVENTORY_ITEM_STATUSES,
    ClosedClassInventory,
    ClosedClassInventoryItem,
)
from models.word_categories import WordCategory


def _commit_or_flush(db: Session, commit: bool) -> None:
    if commit:
        db.commit()
    else:
        db.flush()


def get_or_create_inventory(
    db: Session,
    *,
    language_id: uuid.UUID,
    native_language_id: uuid.UUID,
    word_category_id: uuid.UUID,
    commit: bool = True,
) -> ClosedClassInventory:
    row = (
        db.query(ClosedClassInventory)
        .filter_by(
            language_id=language_id,
            native_language_id=native_language_id,
            word_category_id=word_category_id,
        )
        .one_or_none()
    )
    if row is not None:
        return row
    row = ClosedClassInventory(
        language_id=language_id,
        native_language_id=native_language_id,
        word_category_id=word_category_id,
        status="collecting",
    )
    db.add(row)
    _commit_or_flush(db, commit)
    db.refresh(row)
    return row


def list_inventories(db: Session) -> list[dict]:
    """All inventories with item counts by status, for the UI panel."""
    rows = (
        db.query(
            ClosedClassInventory,
            WordCategory.slug,
            WordCategory.name,
            func.count(ClosedClassInventoryItem.id).label("item_count"),
        )
        .join(WordCategory, ClosedClassInventory.word_category_id == WordCategory.id)
        .outerjoin(
            ClosedClassInventoryItem,
            ClosedClassInventoryItem.inventory_id == ClosedClassInventory.id,
        )
        .group_by(ClosedClassInventory.id, WordCategory.slug, WordCategory.name)
        .order_by(WordCategory.name)
        .all()
    )
    counts_by_inventory = (
        db.query(
            ClosedClassInventoryItem.inventory_id,
            ClosedClassInventoryItem.status,
            func.count(ClosedClassInventoryItem.id),
        )
        .group_by(
            ClosedClassInventoryItem.inventory_id,
            ClosedClassInventoryItem.status,
        )
        .all()
    )
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for inventory_id, status, count in counts_by_inventory:
        counts.setdefault(inventory_id, {})[status] = int(count)

    result = []
    for inventory, slug, name, item_count in rows:
        result.append(
            {
                "inventory": inventory,
                "category_slug": slug,
                "category_name": name,
                "item_count": int(item_count or 0),
                "counts": counts.get(inventory.id, {}),
            }
        )
    return result


def set_inventory_closed(
    db: Session,
    inventory: ClosedClassInventory,
    *,
    closed: bool,
    closed_by: str | None = None,
    commit: bool = True,
) -> ClosedClassInventory:
    if closed:
        inventory.status = "closed"
        inventory.closed_at = datetime.now(timezone.utc)
        inventory.closed_by = closed_by
    else:
        inventory.status = "collecting"
        inventory.closed_at = None
        inventory.closed_by = None
    _commit_or_flush(db, commit)
    db.refresh(inventory)
    return inventory


def upsert_item(
    db: Session,
    inventory_id: uuid.UUID,
    word_text: str,
    *,
    sense_hint: str = "",
    sources: list[dict] | None = None,
    commit: bool = True,
) -> tuple[ClosedClassInventoryItem, bool]:
    """Insert a candidate item, or refresh provenance of an existing
    candidate-status item. Approved/rejected/imported items are untouched.
    Returns (item, created).
    """
    hint = (sense_hint or "").strip().casefold()
    row = (
        db.query(ClosedClassInventoryItem)
        .filter_by(inventory_id=inventory_id, word_text=word_text, sense_hint=hint)
        .one_or_none()
    )
    if row is not None:
        if row.status == "candidate" and sources is not None:
            row.sources = sources
            _commit_or_flush(db, commit)
            db.refresh(row)
        return row, False
    row = ClosedClassInventoryItem(
        inventory_id=inventory_id,
        word_text=word_text,
        sense_hint=hint,
        status="candidate",
        sources=sources or [],
    )
    db.add(row)
    _commit_or_flush(db, commit)
    db.refresh(row)
    return row, True


def list_items(
    db: Session,
    inventory_id: uuid.UUID,
    *,
    status: str | None = None,
) -> list[ClosedClassInventoryItem]:
    query = (
        db.query(ClosedClassInventoryItem)
        .filter_by(inventory_id=inventory_id)
        .order_by(ClosedClassInventoryItem.word_text)
    )
    if status:
        query = query.filter_by(status=status)
    return query.all()


def set_item_status(
    db: Session,
    item: ClosedClassInventoryItem,
    status: str,
    *,
    commit: bool = True,
) -> ClosedClassInventoryItem:
    if status not in INVENTORY_ITEM_STATUSES:
        raise ValueError(f"Unknown inventory item status: {status!r}")
    item.status = status
    _commit_or_flush(db, commit)
    db.refresh(item)
    return item


def record_item_import(
    db: Session,
    item: ClosedClassInventoryItem,
    *,
    base_word_id: uuid.UUID,
    details: dict,
    commit: bool = True,
) -> ClosedClassInventoryItem:
    item.base_word_id = base_word_id
    item.import_details = details
    item.status = "imported"
    _commit_or_flush(db, commit)
    db.refresh(item)
    return item
