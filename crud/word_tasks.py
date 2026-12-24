"""CRUD for the word-ingestion work queue (plan §7.3B).

Follows crud/table_data.py conventions: every write takes commit=True and
commits, or flushes when commit=False (caller owns the transaction).
"""

import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.base_words import BaseWord
from models.sentence_segments import SentenceSegment
from models.word_categories import WordCategory
from models.word_tasks import (
    WORD_TASK_ACTIVE_STATUSES,
    WORD_TASK_STATUSES,
    WORD_TASK_TRIGGERS,
    WordTask,
)


def _commit_or_flush(db: Session, commit: bool) -> None:
    if commit:
        db.commit()
    else:
        db.flush()


def get_task(db: Session, task_id: uuid.UUID) -> WordTask | None:
    return db.get(WordTask, task_id)


def get_active_task(db: Session, base_word_id: uuid.UUID) -> WordTask | None:
    """The pending/running/partial task for a word, if any (oldest first)."""
    return (
        db.query(WordTask)
        .filter(
            WordTask.base_word_id == base_word_id,
            WordTask.status.in_(WORD_TASK_ACTIVE_STATUSES),
        )
        .order_by(WordTask.created_at, WordTask.id)
        .first()
    )


def get_or_create_task(
    db: Session,
    base_word_id: uuid.UUID,
    trigger: str,
    *,
    depth: int = 1,
    reason: str | None = None,
    suggested_category_id: uuid.UUID | None = None,
    suggested_rule_id: uuid.UUID | None = None,
    details: dict | None = None,
    commit: bool = True,
) -> WordTask:
    """Return the word's active task, creating a pending one if none exists.

    A needs_review/failed task does not block creation (a retry reuses the
    failed row instead — see transition_task); the DB partial unique index
    additionally guarantees at most one pending task per word.
    """
    if trigger not in WORD_TASK_TRIGGERS:
        raise ValueError(f"Unknown word task trigger: {trigger!r}")
    existing = get_active_task(db, base_word_id)
    if existing is not None:
        return existing
    task = WordTask(
        base_word_id=base_word_id,
        trigger=trigger,
        depth=depth,
        status="pending",
        reason=reason,
        suggested_category_id=suggested_category_id,
        suggested_rule_id=suggested_rule_id,
        details=details,
    )
    db.add(task)
    _commit_or_flush(db, commit)
    db.refresh(task)
    return task


def transition_task(
    db: Session,
    task: WordTask,
    status: str,
    *,
    reason: str | None = None,
    last_error: str | None = None,
    commit: bool = True,
) -> WordTask:
    """Move a task to a new status. Entering `running` counts an attempt."""
    if status not in WORD_TASK_STATUSES:
        raise ValueError(f"Unknown word task status: {status!r}")
    if status == "running":
        task.attempts = (task.attempts or 0) + 1
    task.status = status
    if reason is not None:
        task.reason = reason
    if last_error is not None:
        task.last_error = last_error
    elif status == "running":
        task.last_error = None
    _commit_or_flush(db, commit)
    db.refresh(task)
    return task


def list_queue(
    db: Session,
    *,
    status: str | None = None,
    statuses: tuple[str, ...] | None = None,
    trigger: str | None = None,
    limit: int = 100,
) -> list[dict]:
    """Unfinished-work picker rows (plan §6 Step 0B), most-referenced first.

    Reference count = sentence segments pointing at the base word, so stubs
    used by many generated sentences surface first. Ties break oldest-first.
    """
    reference_count = (
        db.query(
            SentenceSegment.base_word_id.label("base_word_id"),
            func.count(SentenceSegment.id).label("reference_count"),
        )
        .group_by(SentenceSegment.base_word_id)
        .subquery()
    )
    query = (
        db.query(WordTask, BaseWord, WordCategory.slug, reference_count.c.reference_count)
        .join(BaseWord, WordTask.base_word_id == BaseWord.id)
        .join(WordCategory, BaseWord.word_category_id == WordCategory.id)
        .outerjoin(reference_count, reference_count.c.base_word_id == BaseWord.id)
    )
    if statuses:
        query = query.filter(WordTask.status.in_(statuses))
    elif status:
        query = query.filter(WordTask.status == status)
    if trigger:
        query = query.filter(WordTask.trigger == trigger)
    query = query.order_by(
        func.coalesce(reference_count.c.reference_count, 0).desc(),
        WordTask.created_at.asc(),
        WordTask.id.asc(),
    ).limit(limit)
    return [
        {
            "task": task,
            "base_word": word,
            "category_slug": slug,
            "reference_count": int(count or 0),
        }
        for task, word, slug, count in query.all()
    ]
