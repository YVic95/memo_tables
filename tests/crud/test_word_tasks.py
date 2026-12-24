import pytest
from sqlalchemy.exc import IntegrityError

from crud.table_data import get_or_create_base_word
from crud.word_tasks import (
    get_active_task,
    get_or_create_task,
    list_queue,
    transition_task,
)
from models.word_tasks import WordTask


@pytest.fixture()
def word(db_session, language_es, word_category):
    return get_or_create_base_word(
        db_session, "mesa", language_es.id, word_category.id
    )


class TestGetOrCreateTask:
    def test_create_pending_defaults(self, db_session, word):
        task = get_or_create_task(db_session, word.id, "sentence_stub", reason="from sentence")
        assert task.id is not None
        assert task.status == "pending"
        assert task.depth == 1
        assert task.attempts == 0
        assert task.trigger == "sentence_stub"
        assert task.reason == "from sentence"

    def test_returns_existing_active_task(self, db_session, word):
        first = get_or_create_task(db_session, word.id, "sentence_stub")
        second = get_or_create_task(db_session, word.id, "manual_form")
        assert second.id == first.id
        assert second.trigger == "sentence_stub"

    def test_unknown_trigger_rejected(self, db_session, word):
        with pytest.raises(ValueError):
            get_or_create_task(db_session, word.id, "bogus")

    def test_done_task_does_not_block_new_task(self, db_session, word):
        first = get_or_create_task(db_session, word.id, "sentence_stub")
        transition_task(db_session, first, "done")
        second = get_or_create_task(db_session, word.id, "manual_form")
        assert second.id != first.id
        assert second.status == "pending"

    def test_db_partial_unique_one_pending_per_word(self, db_session, word):
        get_or_create_task(db_session, word.id, "sentence_stub")
        competing = WordTask(base_word_id=word.id, trigger="backfill", status="pending")
        db_session.add(competing)
        with pytest.raises(IntegrityError):
            db_session.commit()
        db_session.rollback()


class TestTransitionTask:
    def test_running_increments_attempts_and_clears_error(self, db_session, word):
        task = get_or_create_task(db_session, word.id, "sentence_stub")
        transition_task(db_session, task, "failed", last_error="boom")
        assert (task.status, task.attempts, task.last_error) == ("failed", 0, "boom")
        transition_task(db_session, task, "running")
        assert (task.status, task.attempts, task.last_error) == ("running", 1, None)

    def test_unknown_status_rejected(self, db_session, word):
        task = get_or_create_task(db_session, word.id, "sentence_stub")
        with pytest.raises(ValueError):
            transition_task(db_session, task, "bogus")


class TestListQueue:
    def test_most_referenced_first(self, db_session, word, language_es, word_category, grammar_rule):
        from models.sentences import Sentence
        from models.sentence_segments import SentenceSegment

        other = get_or_create_base_word(
            db_session, "silla", language_es.id, word_category.id
        )
        get_or_create_task(db_session, other.id, "sentence_stub")
        busy_task = get_or_create_task(db_session, word.id, "sentence_stub")

        sentence = Sentence(
            template="La mesa y la mesa.",
            language_id=language_es.id,
            word_category_id=word_category.id,
            grammar_rule_id=grammar_rule.id,
            row_position=0,
        )
        db_session.add(sentence)
        db_session.commit()
        db_session.refresh(sentence)
        for position in (0, 1):
            db_session.add(
                SentenceSegment(
                    sentence_id=sentence.id,
                    position=position,
                    text="mesa",
                    base_word_id=word.id,
                )
            )
        db_session.commit()

        rows = list_queue(db_session, status="pending")
        assert rows[0]["task"].id == busy_task.id
        assert rows[0]["reference_count"] == 2
        assert rows[0]["base_word"].text == "mesa"
        assert rows[0]["category_slug"] == "noun"
        assert rows[1]["reference_count"] == 0
        assert get_active_task(db_session, word.id).id == busy_task.id
