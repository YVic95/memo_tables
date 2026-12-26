"""Process-stubs batch runner (plan §7.4, Phase 4).

Walks pending `sentence_stub` queue tasks (most-referenced first, capped
per run) and runs each stub through the same decision track as a typed
word: pipeline report (lookup → classify → suitability) then confirm with
accept-band choices only. Failures and unconfirmable routes stay queued
with a reason; the batch continues. The per-word runner is injectable for
tests; the default runner uses the production pipeline (decider calls).
"""

import uuid

from sqlalchemy.orm import Session

from crud.word_tasks import list_queue, transition_task
from models.language_pairs import LanguagePair
from models.word_categories import WordCategory
from models.word_tasks import WordTask


def _native_language_id(db: Session, target_language_id):
    pair = (
        db.query(LanguagePair)
        .filter_by(target_language_id=target_language_id)
        .order_by(LanguagePair.pair_id)
        .first()
    )
    return pair.native_language_id if pair else None


def _default_runner(db: Session, task: WordTask, word) -> dict:
    """Run the pipeline report for one stub and confirm it with
    accept-band suitability choices. Returns a summary dict."""
    from services.word_ingestion_confirm import confirm_word
    from services.word_ingestion_run import run_word_ingestion_events

    transition_task(db, task, "running")
    native_id = _native_language_id(db, word.language_id)
    request = {
        "text": word.text,
        "language_id": word.language_id,
        "native_language_id": native_id,
        "word_category_id": task.suggested_category_id or word.word_category_id,
        "sense_hint": word.sense_hint or "",
    }
    done_data = None
    for event_name, data in run_word_ingestion_events(db, request):
        if event_name == "done":
            done_data = data
        elif event_name == "error":
            raise RuntimeError(str(data.get("message") or data))
    if done_data is None:
        raise RuntimeError("pipeline ended without a done event")

    route = done_data.get("route")
    if route not in ("full", "light", "stub", "ambiguous"):
        transition_task(
            db, task, "needs_review",
            reason=f"process-stubs: route {route!r} is not confirmable automatically",
        )
        return {"status": "needs_review", "route": route}

    slug = (
        done_data.get("category_slug")
        or (done_data.get("classification") or {}).get("primary_slug")
    )
    category = db.query(WordCategory).filter_by(slug=slug).first() if slug else None
    if category is None:
        transition_task(db, task, "needs_review", reason="process-stubs: no category from pipeline")
        return {"status": "needs_review", "route": route, "reason": "no category"}

    suitability = done_data.get("suitability") or {}
    choices = [
        {
            "key": cand.get("key"),
            "grammar_rule_id": cand.get("grammar_rule_id"),
            "blueprint_index": cand.get("blueprint_index"),
            "step_id": cand.get("step_id"),
            "kind": cand.get("kind"),
            "band": cand.get("band"),
            "probability": cand.get("probability"),
            "accepted": cand.get("band") == "accept",
        }
        for cand in (suitability.get("candidates") or [])
    ]
    lookup = done_data.get("lookup") or {}
    lemma_text = (
        lookup.get("base_word_text")
        or (lookup.get("lemma_resolution") or {}).get("lemma")
        or word.text
    )
    result = confirm_word(
        db,
        lemma_text=lemma_text,
        language_id=word.language_id,
        word_category_id=category.id,
        native_language_id=native_id,
        sense_hint=word.sense_hint or "",
        task_id=task.id,
        word_pattern=done_data.get("word_pattern"),
        suitability_choices=choices or None,
    )
    return {"status": "done", "confirm": result}


def process_sentence_stubs(
    db: Session,
    *,
    limit: int = 20,
    runner=None,
) -> dict:
    """Process up to `limit` pending sentence_stub tasks, most-referenced
    first. Each word is isolated: failures roll back that word only and
    the batch continues."""
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")
    run_one = runner or _default_runner
    queue = list_queue(
        db, statuses=("pending",), trigger="sentence_stub", limit=limit
    )
    results: list[dict] = []
    succeeded = 0
    for row in queue:
        task, word = row["task"], row["base_word"]
        try:
            outcome = run_one(db, task, word)
            succeeded += 1
            results.append({
                "task_id": str(task.id),
                "base_word_id": str(word.id),
                "word_text": word.text,
                "reference_count": row["reference_count"],
                "status": outcome.get("status", "done") if isinstance(outcome, dict) else "done",
                "detail": outcome if isinstance(outcome, dict) else {"result": outcome},
            })
        except Exception as exc:  # per-word isolation: roll back, keep queued
            db.rollback()
            try:
                fresh = db.get(WordTask, task.id)
                if fresh is not None and fresh.status == "running":
                    transition_task(
                        db, fresh, "pending",
                        last_error=f"process-stubs: {type(exc).__name__}: {exc}"[:500],
                    )
            except Exception:
                db.rollback()
            results.append({
                "task_id": str(task.id),
                "base_word_id": str(word.id),
                "word_text": word.text,
                "reference_count": row["reference_count"],
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}"[:300],
            })
    return {
        "processed": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "limit": limit,
        "results": results,
    }
