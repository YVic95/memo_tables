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
            "paradigms",
            "exercises",
        ]
        assert [s["unlocked"] for s in status] == [True, False, False, False, False]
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

    def test_paradigms_and_exercises_unlock_through_endless_steps(self, db_session):
        complete_step(db_session, "table_creation")
        complete_step(db_session, "closed_class_inventories")
        # Steps 3-4 are endless (never "done"), yet steps 4-5 must unlock
        # through them. Per-word gates are enforced in the router.
        assert is_step_unlocked(db_session, "open_class_words") is True
        assert is_step_unlocked(db_session, "paradigms") is True
        assert is_step_unlocked(db_session, "exercises") is True
        rows = {s["step_key"]: s for s in get_sequence_status(db_session)}
        assert rows["paradigms"]["done"] is False
        assert rows["exercises"]["done"] is False
        reset_step(db_session, "closed_class_inventories")
        assert is_step_unlocked(db_session, "paradigms") is False
        assert is_step_unlocked(db_session, "exercises") is False

    def test_unknown_step_rejected(self, db_session):
        with pytest.raises(ValueError):
            complete_step(db_session, "bogus")
