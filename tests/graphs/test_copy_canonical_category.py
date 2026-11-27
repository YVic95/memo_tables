import uuid

import pytest

from graphs.nodes.copy_canonical_category import copy_canonical_category_node
from models.word_categories import WordCategory


class TestCopyCanonicalCategoryNode:
    def test_copies_word_category_from_the_catalog_entry(
        self, db_session, canonical_rule
    ):
        result = copy_canonical_category_node(
            {
                "db": db_session,
                "canonical_rule_id": canonical_rule.id,
            }
        )

        assert result["word_category_id"] == canonical_rule.word_category_id
        assert result["word_category_slug"] == "noun"
        assert result["canonical_rule_id"] == canonical_rule.id

    def test_raises_when_the_catalog_entry_does_not_exist(self, db_session):
        with pytest.raises(ValueError):
            copy_canonical_category_node(
                {
                    "db": db_session,
                    "canonical_rule_id": uuid.uuid4(),
                }
            )

    def test_copies_secondary_category_from_the_catalog_entry(
        self, db_session, canonical_rule
    ):
        secondary = WordCategory(name="Adjectives", slug="adjective")
        db_session.add(secondary)
        db_session.commit()
        db_session.refresh(secondary)
        canonical_rule.secondary_word_category_id = secondary.id
        db_session.commit()

        result = copy_canonical_category_node(
            {
                "db": db_session,
                "canonical_rule_id": canonical_rule.id,
            }
        )

        assert result["secondary_word_category_id"] == secondary.id
        assert result["secondary_word_category_slug"] == "adjective"
