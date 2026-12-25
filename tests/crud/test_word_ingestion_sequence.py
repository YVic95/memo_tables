import pytest

from crud.word_ingestion_sequence import (
    complete_step,
    get_sequence_status,
    is_step_unlocked,
    reset_step,
)


class TestSequenceGate:
    def test_fresh_database_all_pending_locked_after_first(
        self, db_session
    ):
        status = get_sequence_status(db_session)
        assert [s["step_key"] for s in status] == [
            "table_creation",
            "closed_class_inventories",
            "open_class_words",
            "generation",
        ]
        assert [s["unlocked"] for s in status] == [True, False, False, False]
        assert all(s["status"] == "pending" for s in status)

    def test_completion_unlocks_next_step_only(self, db_session):
        complete_step(db_session, "table_creation", completed_by="admin@example.com")
        assert is_step_unlocked(db_session, "closed_class_inventories") is True
        assert is_step_unlocked(db_session, "open_class_words") is False

    def test_override_counts_as_done_with_attribution(self, db_session):
        row = complete_step(
            db_session, "table_creation", completed_by="admin", overridden=True
        )
        assert row.status == "overridden"
        assert row.completed_by == "admin"
        assert row.completed_at is not None
        assert is_step_unlocked(db_session, "closed_class_inventories") is True

    def test_reset_relocks_following_steps(self, db_session):
        complete_step(db_session, "table_creation")
        complete_step(db_session, "closed_class_inventories")
        assert is_step_unlocked(db_session, "open_class_words") is True
        reset_step(db_session, "table_creation")
        assert is_step_unlocked(db_session, "closed_class_inventories") is False
        assert is_step_unlocked(db_session, "open_class_words") is False

    def test_generation_unlocks_through_endless_open_class_words(self, db_session):
        complete_step(db_session, "table_creation")
        complete_step(db_session, "closed_class_inventories")
        # Step 3 is endless (never "done"), yet step 4 must unlock through it.
        assert is_step_unlocked(db_session, "open_class_words") is True
        assert is_step_unlocked(db_session, "generation") is True
        reset_step(db_session, "closed_class_inventories")
        assert is_step_unlocked(db_session, "generation") is False

    def test_unknown_step_rejected(self, db_session):
        with pytest.raises(ValueError):
            complete_step(db_session, "bogus")
