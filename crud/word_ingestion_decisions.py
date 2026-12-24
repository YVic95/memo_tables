"""Persistence for word-ingestion decision logs (plan §6 Step 5, §10.4).

`log_decision_result` consumes the return value of graphs.llm.decide() /
decide_with_escalation() and writes one row per question. No LLM calls here.
"""

import hashlib
import json
import uuid

from sqlalchemy.orm import Session

from models.word_ingestion_decisions import DECISION_FAMILIES, WordIngestionDecision


def _commit_or_flush(db: Session, commit: bool) -> None:
    if commit:
        db.commit()
    else:
        db.flush()


def state_hash_for(state) -> str:
    """Canonical-JSON SHA-256 of a decision state (sorted keys)."""
    canonical = json.dumps(state, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _label_text(label) -> str | None:
    if label is None:
        return None
    if isinstance(label, bool):
        return "true" if label else "false"
    return str(label)


def log_decision_result(
    db: Session,
    result: dict,
    *,
    family: str,
    word_text: str,
    language_id: uuid.UUID | None = None,
    base_word_id: uuid.UUID | None = None,
    word_category_id: uuid.UUID | None = None,
    grammar_rule_id: uuid.UUID | None = None,
    scenario_step_id: uuid.UUID | None = None,
    exercise_kind: str | None = None,
    state=None,
    state_hash: str | None = None,
    commit: bool = True,
) -> list[WordIngestionDecision]:
    """Write one decision-log row per answered question in `result["answers"]`.

    Pass either `state` (hashed here) or a precomputed `state_hash`.
    """
    if family not in DECISION_FAMILIES:
        raise ValueError(f"Unknown decision family: {family!r}")
    resolved_hash = state_hash or (state_hash_for(state) if state is not None else None)
    if not resolved_hash:
        raise ValueError("log_decision_result requires state or state_hash")
    answers = result.get("answers") or {}
    if not answers:
        raise ValueError("log_decision_result requires at least one answer")

    rows: list[WordIngestionDecision] = []
    for question_key, answer in answers.items():
        answer = answer or {}
        row = WordIngestionDecision(
            base_word_id=base_word_id,
            word_text=word_text,
            language_id=language_id,
            word_category_id=word_category_id,
            family=family,
            question_key=question_key,
            grammar_rule_id=grammar_rule_id,
            scenario_step_id=scenario_step_id,
            exercise_kind=exercise_kind,
            state_hash=resolved_hash,
            probability=answer.get("probability"),
            label=_label_text(answer.get("label")),
            confident=answer.get("confident"),
            source_model=answer.get("source_model") or result.get("model") or result.get("primary_model"),
            tier=answer.get("tier"),
            answers={question_key: answer},
            escalation_trail=result.get("escalation_trail"),
            raw=result.get("raw") or answer.get("raw"),
        )
        db.add(row)
        rows.append(row)
    _commit_or_flush(db, commit)
    for row in rows:
        db.refresh(row)
    return rows


def record_admin_override(
    db: Session,
    decision_id: uuid.UUID,
    override: dict,
    *,
    commit: bool = True,
) -> WordIngestionDecision:
    """Attach the admin's correction to a logged decision (golden-set label)."""
    row = db.get(WordIngestionDecision, decision_id)
    if row is None:
        raise LookupError(f"Decision log row not found: {decision_id}")
    row.admin_override = override
    _commit_or_flush(db, commit)
    db.refresh(row)
    return row
