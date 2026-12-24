import pytest

from crud.closed_class_inventories import (
    get_or_create_inventory,
    list_inventories,
    set_inventory_closed,
    set_item_status,
    upsert_item,
)
from models.closed_class_inventories import ClosedClassInventoryItem


@pytest.fixture()
def inventory(db_session, language_es, language_en, word_category):
    return get_or_create_inventory(
        db_session,
        language_id=language_es.id,
        native_language_id=language_en.id,
        word_category_id=word_category.id,
    )


class TestInventoryCrud:
    def test_get_or_create_idempotent(self, db_session, language_es, language_en, word_category):
        first = get_or_create_inventory(
            db_session, language_id=language_es.id,
            native_language_id=language_en.id, word_category_id=word_category.id,
        )
        second = get_or_create_inventory(
            db_session, language_id=language_es.id,
            native_language_id=language_en.id, word_category_id=word_category.id,
        )
        assert first.id == second.id
        assert first.status == "collecting"

    def test_upsert_refreshes_candidate_provenance_only(self, db_session, inventory):
        item, created = upsert_item(db_session, inventory.id, "el", sources=[{"type": "blueprint"}])
        assert created is True
        again, created2 = upsert_item(db_session, inventory.id, "el", sources=[{"type": "lesson_markdown", "count": 9}])
        assert created2 is False
        assert again.id == item.id
        assert again.sources == [{"type": "lesson_markdown", "count": 9}]

        set_item_status(db_session, item, "approved")
        third, _ = upsert_item(db_session, inventory.id, "el", sources=[{"type": "blueprint"}])
        assert third.status == "approved"
        assert third.sources == [{"type": "lesson_markdown", "count": 9}]

    def test_set_item_status_validation(self, db_session, inventory):
        item, _ = upsert_item(db_session, inventory.id, "la")
        with pytest.raises(ValueError):
            set_item_status(db_session, item, "bogus")

    def test_close_and_list_counts(self, db_session, inventory):
        upsert_item(db_session, inventory.id, "el")
        item2, _ = upsert_item(db_session, inventory.id, "los")
        set_item_status(db_session, item2, "approved")
        set_inventory_closed(db_session, inventory, closed=True, closed_by="admin@example.com")
        assert inventory.status == "closed"
        assert inventory.closed_by == "admin@example.com"
        assert inventory.closed_at is not None

        rows = list_inventories(db_session)
        assert len(rows) == 1
        assert rows[0]["counts"] == {"candidate": 1, "approved": 1}
        assert db_session.query(ClosedClassInventoryItem).count() == 2
