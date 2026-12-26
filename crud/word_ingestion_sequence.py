"""Forced-sequence gate state (plan §12 Q10): persisted, admin-overridable.

Step order is SEQUENCE_STEPS. A step is unlocked when every earlier step is
completed or overridden. Rows are created lazily on first read/write so a
fresh database reports all steps pending without seed data.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from models.word_ingestion_sequence_steps import (
    SEQUENCE_STEPS,
    WordIngestionSequenceStep,
)


def _commit_or_flush(db: Session, commit: bool) -> None:
    if commit:
        db.commit()
    else:
        db.flush()


def _validate_step_key(step_key: str) -> None:
    if step_key not in SEQUENCE_STEPS:
        raise ValueError(f"Unknown sequence step: {step_key!r}")


def get_step_row(db: Session, step_key: str) -> WordIngestionSequenceStep:
    _validate_step_key(step_key)
    row = (
        db.query(WordIngestionSequenceStep)
        .filter(WordIngestionSequenceStep.step_key == step_key)
        .first()
    )
    if row is None:
        row = WordIngestionSequenceStep(step_key=step_key, status="pending")
        db.add(row)
        db.flush()
    return row


def is_step_done(row: WordIngestionSequenceStep) -> bool:
    return row.status in ("completed", "overridden")


def get_sequence_status(db: Session) -> list[dict]:
    """All steps in order, each with done/unlocked flags for the UI locks."""
    rows = {row.step_key: row for row in db.query(WordIngestionSequenceStep).all()}
    status: list[dict] = []
    unlocked = True
    for step_key in SEQUENCE_STEPS:
        row = rows.get(step_key)
        done = row is not None and is_step_done(row)
        status.append(
            {
                "step_key": step_key,
                "status": row.status if row else "pending",
                "done": done,
                "unlocked": unlocked,
                "completed_at": row.completed_at if row else None,
                "completed_by": row.completed_by if row else None,
                "details": row.details if row else None,
            }
        )
        # open_class_words (step 3) and paradigms (step 4) are endless by
        # design — words keep flowing through them — so they never block
        # the next step: paradigms (step 4) unlocks through step 3 and
        # exercises (step 5) through step 4. Per-word eligibility is gated
        # separately in the router (suitability choices for step 4;
        # paradigms already generated for step 5).
        if not done and step_key not in ("open_class_words", "paradigms"):
            unlocked = False
    return status


def is_step_unlocked(db: Session, step_key: str) -> bool:
    _validate_step_key(step_key)
    return next(s["unlocked"] for s in get_sequence_status(db) if s["step_key"] == step_key)


def complete_step(
    db: Session,
    step_key: str,
    *,
    completed_by: str | None = None,
    details: dict | None = None,
    overridden: bool = False,
    commit: bool = True,
) -> WordIngestionSequenceStep:
    row = get_step_row(db, step_key)
    row.status = "overridden" if overridden else "completed"
    row.completed_at = datetime.now(timezone.utc)
    row.completed_by = completed_by
    if details is not None:
        row.details = details
    _commit_or_flush(db, commit)
    db.refresh(row)
    return row


def reset_step(
    db: Session,
    step_key: str,
    *,
    commit: bool = True,
) -> WordIngestionSequenceStep:
    """Return a step to pending (admin undo for iterative dev/testing)."""
    row = get_step_row(db, step_key)
    row.status = "pending"
    row.completed_at = None
    row.completed_by = None
    row.details = None
    _commit_or_flush(db, commit)
    db.refresh(row)
    return row


def ensure_step_rows(db: Session, *, commit: bool = True) -> list[WordIngestionSequenceStep]:
    rows = [get_step_row(db, step_key) for step_key in SEQUENCE_STEPS]
    _commit_or_flush(db, commit)
    return rows
