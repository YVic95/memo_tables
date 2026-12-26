"""Batch backfill report over the existing lexicon (plan §13 Phase 5).

Read-only sizing pass: which existing BaseWords have no linked learner
exercises yet, ranked by readiness (paradigms already generated first,
then most-referenced in sentences, then most paradigm coverage).
Light/stub-class words are excluded by design (they never get exercises)
and counted separately. No LLM calls, no writes — the per-word run that
consumes this report is a later slice (same decision track as typed
words, §7.4).
"""

import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from graphs.category_table_config import pipeline_mode_for_slug
from models.base_words import BaseWord
from models.sentence_segments import SentenceSegment
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from models.word_tasks import WORD_TASK_OPEN_STATUSES, WordTask
from models.word_translations import WordTranslation
from services.exercise_linkage import linked_exercise_ids_by_word
from services.word_paradigm_ensure import paradigms_generated_map


def _pipeline_mode(slug: str | None) -> str:
    try:
        return pipeline_mode_for_slug(slug or "")
    except ValueError:
        return "full"


def backfill_report(db: Session, *, language_id: uuid.UUID | None = None, limit: int = 100) -> dict:
    """Ranked backfill candidates: full-class lexicon words with zero
    linked exercises. `limit` caps the returned list (totals are exact)."""
    capped = max(1, min(limit, 500))
    word_query = db.query(BaseWord, WordCategory).join(
        WordCategory, WordCategory.id == BaseWord.word_category_id
    )
    if language_id is not None:
        word_query = word_query.filter(BaseWord.language_id == language_id)
    word_rows = word_query.order_by(BaseWord.text).all()
    word_ids = [w.id for w, _cat in word_rows]
    if not word_ids:
        return {
            "total_words": 0, "with_exercises": 0, "excluded_light": 0,
            "candidate_total": 0, "candidates": [],
        }

    linked = linked_exercise_ids_by_word(db, word_ids)
    generated = paradigms_generated_map(db, word_ids)

    def _counts(model, key_column, join=None):
        query = db.query(key_column, func.count(model.id)).group_by(key_column)
        if join is not None:
            query = query.join(*join)
        query = query.filter(key_column.in_(word_ids))
        return {key: int(count) for key, count in query.all()}

    segment_refs = _counts(SentenceSegment, SentenceSegment.base_word_id)
    assignment_counts = _counts(WordRuleAssignment, WordRuleAssignment.base_word_id)
    translation_counts = _counts(WordTranslation, WordTranslation.base_word_id)
    form_counts = {
        wid: int(count)
        for wid, count in db.query(
            WordRuleAssignment.base_word_id, func.count(WordForm.id)
        )
        .join(WordForm, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(WordRuleAssignment.base_word_id.in_(word_ids))
        .group_by(WordRuleAssignment.base_word_id)
        .all()
    }

    latest_task: dict = {}
    for task in (
        db.query(WordTask)
        .filter(WordTask.base_word_id.in_(word_ids))
        .order_by(WordTask.updated_at.desc())
        .all()
    ):
        latest_task.setdefault(task.base_word_id, task)

    candidates: list[dict] = []
    with_exercises = 0
    excluded_light = 0
    for word, category in word_rows:
        if linked.get(word.id):
            with_exercises += 1
            continue
        mode = _pipeline_mode(category.slug)
        if mode != "full":
            excluded_light += 1
            continue
        task = latest_task.get(word.id)
        paradigms_generated = bool(generated.get(word.id))
        reasons = ["no_exercises"]
        if paradigms_generated:
            reasons.append("paradigms_generated")
        if form_counts.get(word.id):
            reasons.append("has_forms")
        if segment_refs.get(word.id):
            reasons.append("referenced_by_sentences")
        if task is not None and task.status in WORD_TASK_OPEN_STATUSES:
            reasons.append(f"open_task:{task.trigger}/{task.status}")
        candidates.append({
            "base_word_id": str(word.id),
            "word_text": word.text,
            "sense_hint": word.sense_hint or "",
            "category_slug": category.slug,
            "pipeline_mode": mode,
            "language_id": str(word.language_id),
            "reference_count": segment_refs.get(word.id, 0),
            "assignments_count": assignment_counts.get(word.id, 0),
            "forms_count": form_counts.get(word.id, 0),
            "translations_count": translation_counts.get(word.id, 0),
            "paradigms_generated": paradigms_generated,
            "next_step": "step5" if paradigms_generated else "step3",
            "latest_task_status": task.status if task else None,
            "latest_task_trigger": task.trigger if task else None,
            "reasons": reasons,
        })

    candidates.sort(key=lambda c: (
        not c["paradigms_generated"],
        -c["reference_count"],
        -c["forms_count"],
        -c["assignments_count"],
        c["word_text"],
    ))
    return {
        "total_words": len(word_rows),
        "with_exercises": with_exercises,
        "excluded_light": excluded_light,
        "candidate_total": len(candidates),
        "candidates": candidates[:capped],
    }
