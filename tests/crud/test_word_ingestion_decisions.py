import uuid

import pytest

from crud.word_ingestion_decisions import (
    log_decision_result,
    record_admin_override,
    state_hash_for,
)
from models.word_ingestion_decisions import WordIngestionDecision


def _result():
    return {
        "answers": {
            "is_noun": {
                "probability": 0.93,
                "label": True,
                "confident": True,
                "source_model": "typesafe/jev-1.16",
                "tier": 1,
                "raw": {"type": "noul", "noul": 0.93},
            },
            "is_verb": {
                "probability": 0.04,
                "label": False,
                "confident": True,
                "source_model": "typesafe/jev-1.16",
                "tier": 1,
                "raw": {"type": "noul", "noul": 0.04},
            },
        },
        "escalation_trail": [{"tier": 1, "status": "ok"}],
        "primary_model": "typesafe/jev-1.16",
    }


class TestLogDecisionResult:
    def test_one_row_per_question(self, db_session, language_es):
        state = {"word": "mesa", "language": "es"}
        rows = log_decision_result(
            db_session,
            _result(),
            family="classification",
            word_text="mesa",
            language_id=language_es.id,
            state=state,
        )
        assert [r.question_key for r in rows] == ["is_noun", "is_verb"]
        noun = rows[0]
        assert noun.probability == 0.93
        assert noun.label == "true"
        assert noun.confident is True
        assert noun.source_model == "typesafe/jev-1.16"
        assert noun.tier == 1
        assert noun.state_hash == state_hash_for(state)
        assert noun.escalation_trail == [{"tier": 1, "status": "ok"}]
        assert db_session.query(WordIngestionDecision).count() == 2

    def test_state_hash_is_canonical(self):
        assert state_hash_for({"b": 1, "a": 2}) == state_hash_for({"a": 2, "b": 1})

    def test_unknown_family_rejected(self, db_session):
        with pytest.raises(ValueError):
            log_decision_result(
                db_session, _result(), family="bogus", word_text="mesa", state={}
            )

    def test_missing_state_and_hash_rejected(self, db_session):
        with pytest.raises(ValueError):
            log_decision_result(
                db_session, _result(), family="classification", word_text="mesa"
            )

    def test_admin_override_roundtrip(self, db_session):
        rows = log_decision_result(
            db_session,
            _result(),
            family="classification",
            word_text="mesa",
            state_hash="0" * 64,
        )
        updated = record_admin_override(
            db_session, rows[0].id, {"label": "noun", "band": "accept"}
        )
        assert updated.admin_override == {"label": "noun", "band": "accept"}
        with pytest.raises(LookupError):
            record_admin_override(db_session, uuid.uuid4(), {})
