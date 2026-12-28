"""Word-ingestion run API (Phase 2 slice A: classify + suitability report).

SSE staged endpoint mirroring routers/create_rule_agent.py: the generator
owns its DB session (it outlives the request handler), events are
stage_start / stage_complete / done / error. No UI yet — the real form is a
later slice; this endpoint is the backend it will call.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from models.language import Language
from models.language_ingestion_profiles import LanguageIngestionProfile
from routers.auth import require_admin
from routers.create_rule_agent import sse_event
from core.menu import menu_sections
from core.render import render_section
from crud.word_ingestion_sequence import (
    complete_step,
    get_sequence_status,
    reset_step,
)
from crud.closed_class_inventories import (
    list_inventories,
    list_items,
    set_inventory_closed,
    set_item_status,
)
from models.closed_class_inventories import (
    ClosedClassInventory,
    ClosedClassInventoryItem,
)
from services.closed_class_inventories import (
    collect_candidates,
    inventory_gate,
    run_light_pipeline,
)
from services.paradigm_table_ensure import ensure_paradigm_tables, gate_status
from services.word_ingestion_run import run_word_ingestion_events
from services.word_ingestion_confirm import confirm_word
from services.word_paradigm_ensure import (
    chosen_triples,
    eligible_generation_words,
    ensure_word_paradigms,
    iter_ensure_word_paradigms,
    word_paradigms_generated,
    _totals as _ensure_totals,
)
from crud.word_ingestion_sequence import is_step_unlocked
from services.exercise_writer import (
    approve_exercises,
    approve_word_drafts,
    get_word_exercise_detail,
    list_word_exercises,
    write_chosen_table_exercises,
    write_table_exercise,
)
from models.grammar_rules import GrammarRule
from models.base_words import BaseWord
from models.word_tasks import WordTask
from crud.word_tasks import list_queue
from graphs.category_table_config import pipeline_mode_for_slug
from models.word_categories import WordCategory
from models.word_tasks import WORD_TASK_OPEN_STATUSES
from services.language_profiles import validate_profile_payload
from services.language_profiles import get_profile

router = APIRouter(tags=["word-ingestion"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]


class WordIngestionRunRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    language_id: uuid.UUID
    native_language_id: uuid.UUID | None = None
    word_category_id: uuid.UUID | None = None
    sense_hint: str = Field(default="", max_length=200)
    context_sentence: str | None = Field(default=None, max_length=2000)
    gloss: str | None = Field(default=None, max_length=500)
    translation_present: bool | None = None


@router.get("/admin-panel/word-ingestion")
async def word_ingestion_page(request: Request, user: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-word-ingestion.html",
        fragment_template="menu-sections/_word_ingestion_content.html",
        context={"user": user, "menu_sections": menu_sections},
    )


@router.get("/api/admin/word-ingestion/languages")
async def list_profile_languages(user: Admin, db: DB):
    return {
        "languages": [
            {"id": str(language.id), "code": language.code, "name": language.name}
            for language in db.query(Language).order_by(Language.name).all()
        ]
    }


@router.get("/api/admin/word-ingestion/language-profiles/{language_id}")
async def get_language_profile(language_id: uuid.UUID, user: Admin, db: DB):
    if db.get(Language, language_id) is None:
        raise HTTPException(status_code=404, detail="Language not found")
    row = db.query(LanguageIngestionProfile).filter_by(language_id=language_id).one_or_none()
    if row is None:
        return {"language_id": str(language_id), "profile": None, "normalized": {
            "seed_inventories": {}, "auxiliary_words": [], "person_aliases": {},
            "reflexive_pronoun_by_person": {},
            "reflexive_lemma_suffixes": [],
            "pattern_guidance": {}, "word_subtypes": {}, "light_categories": [],
            "lemma_form_note": None,
        }}
    return {"language_id": str(language_id), "profile": {
        "seed_inventories": row.seed_inventories,
        "auxiliary_words": row.auxiliary_words,
        "person_aliases": row.person_aliases,
        "reflexive_pronoun_by_person": row.reflexive_pronoun_by_person,
        "reflexive_lemma_suffixes": row.reflexive_lemma_suffixes,
        "pattern_guidance": row.pattern_guidance,
        "word_subtypes": row.word_subtypes,
        "light_categories": row.light_categories,
        "lemma_form_note": row.lemma_form_note,
    }, "normalized": None}


@router.put("/api/admin/word-ingestion/language-profiles/{language_id}")
async def save_language_profile(language_id: uuid.UUID, payload: dict, user: Admin, db: DB):
    if db.get(Language, language_id) is None:
        raise HTTPException(status_code=404, detail="Language not found")
    try:
        normalized = validate_profile_payload(payload)
        known_slugs = {slug for (slug,) in db.query(WordCategory.slug).all()}
        requested = set(normalized["light_categories"]) | set(normalized["seed_inventories"])
        requested |= set(normalized["pattern_guidance"]) | set(normalized["word_subtypes"])
        unknown = requested - known_slugs
        if unknown:
            raise ValueError(f"Unknown word-category slugs: {', '.join(sorted(unknown))}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = db.query(LanguageIngestionProfile).filter_by(language_id=language_id).one_or_none()
    if row is None:
        row = LanguageIngestionProfile(language_id=language_id, **normalized)
        db.add(row)
    else:
        for key, value in normalized.items():
            setattr(row, key, value)
    db.commit()
    db.info.get("language_ingestion_profiles", {}).pop(str(language_id), None)
    return {"ok": True, "language_id": str(language_id)}


@router.post("/api/admin/word-ingestion/run")
async def run_word_ingestion(body: WordIngestionRunRequest, user: Admin, db: DB):
    if db.get(Language, body.language_id) is None:
        raise HTTPException(status_code=422, detail="language_id not found")
    request = body.model_dump()

    def event_stream():
        session = SessionLocal()
        try:
            for event_name, data in run_word_ingestion_events(session, request):
                yield sse_event(event_name, data)
        finally:
            session.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


class TableEnsureRequest(BaseModel):
    dry_run: bool = True
    rule_ids: list[uuid.UUID] | None = None


@router.get("/api/admin/word-ingestion/tables/status")
def paradigm_tables_status(user: Admin, db: DB):
    """Dry-run audit: expected paradigm rows per rule vs existing rows."""
    return ensure_paradigm_tables(db, dry_run=True)


@router.post("/api/admin/word-ingestion/tables/ensure")
def paradigm_tables_ensure(body: TableEnsureRequest, user: Admin, db: DB):
    """Create missing GrammarRuleRows from blueprint expectations.

    Dry-run by default; existing/mismatched rows are never overwritten.
    """
    return ensure_paradigm_tables(
        db, dry_run=body.dry_run, rule_ids=body.rule_ids
    )


class InventoryCollectRequest(BaseModel):
    language_id: uuid.UUID
    native_language_id: uuid.UUID
    category_slug: str = Field(min_length=1, max_length=64)


class InventoryItemStatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)


class InventoryCloseRequest(BaseModel):
    closed: bool = True


@router.get("/api/admin/word-ingestion/inventories")
def inventories_list(user: Admin, db: DB):
    return {
        "inventories": [
            {
                "id": str(row["inventory"].id),
                "language_id": str(row["inventory"].language_id),
                "native_language_id": str(row["inventory"].native_language_id),
                "category_slug": row["category_slug"],
                "category_name": row["category_name"],
                "status": row["inventory"].status,
                "closed_at": row["inventory"].closed_at.isoformat() if row["inventory"].closed_at else None,
                "closed_by": row["inventory"].closed_by,
                "item_count": row["item_count"],
                "counts": row["counts"],
            }
            for row in list_inventories(db)
        ]
    }


@router.post("/api/admin/word-ingestion/inventories/collect")
def inventories_collect(body: InventoryCollectRequest, user: Admin, db: DB):
    try:
        return collect_candidates(
            db,
            language_id=body.language_id,
            native_language_id=body.native_language_id,
            category_slug=body.category_slug,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/admin/word-ingestion/inventories/{inventory_id}/items")
def inventories_items(inventory_id: uuid.UUID, user: Admin, db: DB, status: str | None = None):
    if db.get(ClosedClassInventory, inventory_id) is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    return {
        "items": [
            {
                "id": str(item.id),
                "word_text": item.word_text,
                "sense_hint": item.sense_hint,
                "status": item.status,
                "sources": item.sources or [],
                "base_word_id": str(item.base_word_id) if item.base_word_id else None,
                "import_details": item.import_details,
            }
            for item in list_items(db, inventory_id, status=status)
        ]
    }


@router.post("/api/admin/word-ingestion/inventories/items/{item_id}/status")
def inventories_item_status(item_id: uuid.UUID, body: InventoryItemStatusRequest, user: Admin, db: DB):
    item = db.get(ClosedClassInventoryItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    try:
        set_item_status(db, item, body.status)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"id": str(item.id), "status": item.status}


@router.post("/api/admin/word-ingestion/inventories/{inventory_id}/run-light")
def inventories_run_light(inventory_id: uuid.UUID, user: Admin, db: DB):
    try:
        return run_light_pipeline(db, inventory_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/api/admin/word-ingestion/inventories/{inventory_id}/run-light/stream")
def inventories_run_light_stream(inventory_id: uuid.UUID, user: Admin, db: DB):
    """SSE twin of run-light: one `item` event per processed word (the
    pipeline commits per item, so progress is durable), then `done` with
    the same summary the sync endpoint returns, or `error`. The worker
    thread owns its own session — the injected one is only for the
    up-front existence/status check."""
    import queue
    import threading

    inventory = db.get(ClosedClassInventory, inventory_id)
    if inventory is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    if inventory.status == "closed":
        raise HTTPException(status_code=422, detail="Inventory is closed; reopen it before running the light pipeline")

    events: queue.Queue = queue.Queue()
    holder: dict = {}

    def worker() -> None:
        session = SessionLocal()
        try:
            def on_item(result, index, total):
                events.put(("item", {"index": index, "total": total, "result": result}))

            holder["summary"] = run_light_pipeline(session, inventory_id, progress_cb=on_item)
        except LookupError as exc:
            holder["error"] = (404, str(exc))
        except ValueError as exc:
            holder["error"] = (422, str(exc))
        except Exception as exc:  # keep the stream terminal-clean
            holder["error"] = (500, f"{type(exc).__name__}: {exc}")
        finally:
            session.close()
            events.put(("end", None))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    def event_stream():
        while True:
            kind, payload = events.get()
            if kind == "end":
                break
            yield sse_event(kind, payload)
        thread.join()
        if "error" in holder:
            status, detail = holder["error"]
            yield sse_event("error", {"status": status, "detail": detail})
        else:
            yield sse_event("done", holder.get("summary") or {})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/admin/word-ingestion/inventories/{inventory_id}/close")
def inventories_close(inventory_id: uuid.UUID, body: InventoryCloseRequest, user: Admin, db: DB):
    inventory = db.get(ClosedClassInventory, inventory_id)
    if inventory is None:
        raise HTTPException(status_code=404, detail="Inventory not found")
    set_inventory_closed(
        db, inventory, closed=body.closed,
        closed_by=user.get("email") or user.get("sub"),
    )
    return {
        "id": str(inventory.id),
        "status": inventory.status,
        "closed_at": inventory.closed_at.isoformat() if inventory.closed_at else None,
        "closed_by": inventory.closed_by,
    }


def _sequence_payload(db: DB, user: Admin) -> dict:
    """Sequence steps with the derived table-creation gate applied.

    Step 1 (table_creation) can proceed only when every ready rule (one
    whose blueprints define expected rows) is fully populated — see
    services.paradigm_table_ensure.gate_status. When satisfied, the step
    is persisted complete here so later steps unlock. Steps 2-3 keep the
    manual persisted semantics for now.
    """
    audit = ensure_paradigm_tables(db, dry_run=True)
    gate = gate_status(audit["rules"])
    inv_gate = inventory_gate(db)
    steps = get_sequence_status(db)
    first = steps[0] if steps else None
    if first and gate["satisfied"] and not first["done"]:
        complete_step(
            db,
            "table_creation",
            completed_by=user.get("email") or user.get("sub"),
            details=gate,
        )
        steps = get_sequence_status(db)
        first = steps[0]
    # Step 2 derives from inventory state (see inventory_gate); auto-complete
    # on read when satisfied, like step 1.
    second = steps[1] if len(steps) > 1 else None
    if second and inv_gate["satisfied"] and not second["done"] and second["unlocked"]:
        complete_step(
            db,
            "closed_class_inventories",
            completed_by=user.get("email") or user.get("sub"),
            details=inv_gate,
        )
        steps = get_sequence_status(db)
    # Steps 4-5 gates derive from the same eligible-words list (one call:
    # eligible_generation_words is the expensive part of this payload).
    eligible_words = eligible_generation_words(db)
    paradigms_gate = _paradigms_gate(eligible_words)
    exercises_gate = _exercises_gate(eligible_words)
    for step in steps:
        if step["step_key"] == "table_creation":
            step["can_proceed"] = bool(gate["satisfied"] and not step["done"])
            step["blocking_reason"] = None if (gate["satisfied"] or step["done"]) else gate["blocking_reason"]
            step["gate"] = gate
        elif step["step_key"] == "closed_class_inventories":
            step["can_proceed"] = bool(
                inv_gate["satisfied"] and step["unlocked"] and not step["done"]
            )
            step["blocking_reason"] = (
                None
                if step["done"]
                else inv_gate["blocking_reason"] or "locked by previous step"
            )
            step["gate"] = inv_gate
        elif step["step_key"] == "paradigms":
            step["gate"] = paradigms_gate
            step["can_proceed"] = bool(
                paradigms_gate["satisfied"] and step["unlocked"] and not step["done"]
            )
            step["blocking_reason"] = (
                None
                if step["done"] or step["can_proceed"]
                else (
                    "locked by previous step"
                    if not step["unlocked"]
                    else paradigms_gate["blocking_reason"]
                )
            )
        elif step["step_key"] == "exercises":
            step["gate"] = exercises_gate
            gated_unlocked = bool(step["unlocked"] and exercises_gate["satisfied"])
            step["can_proceed"] = bool(
                gated_unlocked and not step["done"]
            )
            step["blocking_reason"] = (
                None
                if step["done"] or step["can_proceed"]
                else (
                    "locked by previous step"
                    if not step["unlocked"]
                    else exercises_gate["blocking_reason"]
                )
            )
            # Step 5 is endless (unlocks through step 4), but its tab stays
            # locked until at least one word has paradigms generated; the
            # per-word gate in the endpoints below is the real enforcement.
            step["unlocked"] = bool(step["done"] or gated_unlocked)
        else:
            step["can_proceed"] = bool(step["unlocked"] and not step["done"])
            step["blocking_reason"] = None if step["can_proceed"] or step["done"] else "locked by previous step"
    return {"steps": _jsonable_steps(steps)}


def _paradigms_gate(eligible: list[dict]) -> dict:
    """Step 4 gate: at least one word passed step 3 with captured choices."""
    if eligible:
        return {"satisfied": True, "blocking_reason": None, "eligible_count": len(eligible)}
    return {
        "satisfied": False,
        "blocking_reason": "no confirmed word with suitability choices yet — add a word in step 3 (Individual words) and Confirm & save it first",
        "eligible_count": 0,
    }


def _exercises_gate(eligible: list[dict]) -> dict:
    """Step 5 gate: at least one eligible word has paradigms already
    generated (completed, non-partial paradigm-ensure report)."""
    count = sum(1 for w in eligible if w.get("paradigms_generated"))
    if count:
        return {
            "satisfied": True,
            "blocking_reason": None,
            "eligible_count": len(eligible),
            "paradigm_generated_count": count,
        }
    return {
        "satisfied": False,
        "blocking_reason": (
            "no word with generated paradigms yet — generate paradigms for "
            "a word in step 4 (Paradigms) first"
        ),
        "eligible_count": len(eligible),
        "paradigm_generated_count": 0,
    }


# Back-compat alias for the former combined step-4 gate name.
def _generation_gate(db: Session) -> dict:
    return _paradigms_gate(eligible_generation_words(db))


def _require_paradigms_unlocked(db: Session) -> None:
    if not is_step_unlocked(db, "paradigms"):
        raise HTTPException(
            status_code=422,
            detail="paradigms step (step 4) is locked: complete steps 1-2 first (see sequence status)",
        )


def _require_exercises_unlocked(db: Session) -> None:
    if not is_step_unlocked(db, "exercises"):
        raise HTTPException(
            status_code=422,
            detail="exercises step (step 5) is locked: complete steps 1-2 first (see sequence status)",
        )


def _require_word_paradigms_generated(db: Session, word: BaseWord) -> None:
    """Per-word step-5 gate (global unlock alone is not enough): exercises
    may be generated/approved only for words whose paradigms were already
    generated in step 4."""
    if not word_paradigms_generated(db, word.id):
        raise HTTPException(
            status_code=422,
            detail=(
                f"paradigms not generated yet for {word.text!r} — "
                "generate them in step 4 (Paradigms) first"
            ),
        )


@router.get("/api/admin/word-ingestion/sequence")
def sequence_status(user: Admin, db: DB):
    """Forced-sequence gate state (persisted; see crud.word_ingestion_sequence)."""
    return _sequence_payload(db, user)


class SequenceStepRequest(BaseModel):
    step_key: str = Field(min_length=1, max_length=64)
    overridden: bool = False


@router.post("/api/admin/word-ingestion/sequence/complete")
def sequence_complete(body: SequenceStepRequest, user: Admin, db: DB):
    if body.step_key == "closed_class_inventories" and not body.overridden:
        gate2 = inventory_gate(db)
        if not gate2["satisfied"]:
            raise HTTPException(
                status_code=422,
                detail=f"closed_class_inventories cannot proceed: {gate2['blocking_reason']}",
            )
    if body.step_key == "table_creation" and not body.overridden:
        gate = gate_status(ensure_paradigm_tables(db, dry_run=True)["rules"])
        if not gate["satisfied"]:
            raise HTTPException(
                status_code=422,
                detail=f"table_creation cannot proceed: {gate['blocking_reason']}",
            )
    # Steps 4-5 are endless (like step 3): manual completion follows the
    # step-2 pattern — allowed only when the derived gate is satisfied
    # (or as an explicit override).
    if body.step_key == "paradigms" and not body.overridden:
        gate4 = _paradigms_gate(eligible_generation_words(db))
        if not gate4["satisfied"]:
            raise HTTPException(
                status_code=422,
                detail=f"paradigms cannot proceed: {gate4['blocking_reason']}",
            )
    if body.step_key == "exercises" and not body.overridden:
        gate5 = _exercises_gate(eligible_generation_words(db))
        if not gate5["satisfied"]:
            raise HTTPException(
                status_code=422,
                detail=f"exercises cannot proceed: {gate5['blocking_reason']}",
            )
    try:
        complete_step(
            db,
            body.step_key,
            completed_by=user.get("email") or user.get("sub"),
            overridden=body.overridden,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _sequence_payload(db, user)


@router.post("/api/admin/word-ingestion/sequence/reset")
def sequence_reset(body: SequenceStepRequest, user: Admin, db: DB):
    try:
        reset_step(db, body.step_key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _sequence_payload(db, user)


class WordConfirmRequest(BaseModel):
    lemma_text: str = Field(min_length=1, max_length=200)
    language_id: uuid.UUID
    word_category_id: uuid.UUID
    native_language_id: uuid.UUID | None = None
    sense_hint: str = Field(default="", max_length=200)
    translation: str | None = Field(default=None, max_length=500)
    task_id: uuid.UUID | None = None
    word_pattern: dict | None = None
    suitability_choices: list[dict] | None = None


@router.get("/api/admin/word-ingestion/phase3/words")
def phase3_words(user: Admin, db: DB):
    """Steps 4-5 picker source: passed step 3 with captured suitability
    choices. Each row carries `paradigms_generated`/`exercise_eligible`;
    the step-5 picker restricts to those flags. Keep this payload free of
    per-exercise detail (whole-draft preview has its own endpoints)."""
    return {"words": eligible_generation_words(db)}


class EnsureParadigmsRequest(BaseModel):
    grammar_rule_id: uuid.UUID | None = None  # pilot a single rule when set


@router.post("/api/admin/word-ingestion/words/{base_word_id}/ensure-paradigms")
def ensure_word_paradigms_endpoint(
    base_word_id: uuid.UUID, body: EnsureParadigmsRequest, user: Admin, db: DB
):
    """Phase 3 Step 6: assignments + paradigm forms for a confirmed word's
    admin-chosen rules. Report stored on the word's task details."""
    _require_paradigms_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    task = (
        db.query(WordTask)
        .filter_by(base_word_id=word.id)
        .order_by(WordTask.updated_at.desc())
        .first()
    )
    chosen = chosen_triples(task) if task else []
    if not chosen:
        raise HTTPException(
            status_code=422,
            detail="no suitability choices captured for this word (confirm it via UI-2 first)",
        )
    from services.word_light_generation import make_generative_decomposition_fn

    _lang = db.get(Language, word.language_id)
    report = ensure_word_paradigms(
        db,
        word,
        chosen,
        rule_ids=[body.grammar_rule_id] if body.grammar_rule_id else None,
        decompose_fn=make_generative_decomposition_fn(
            target_language_name=(_lang.name if _lang else "") or "the target language"
        ),
    )
    if task is not None:
        task.details = {**(task.details or {}), "paradigm_ensure": report}
        db.commit()
    return report


class WriteTableExerciseRequest(BaseModel):
    grammar_rule_id: uuid.UUID
    blueprint_index: int = 0
    step_id: uuid.UUID


@router.post("/api/admin/word-ingestion/words/{base_word_id}/ensure-paradigms/stream")
def ensure_paradigms_stream(base_word_id: uuid.UUID, body: EnsureParadigmsRequest, user: Admin, db: DB):
    """SSE variant of ensure-paradigms: one `rule` event per finished rule
    (the run takes minutes — a word can have ~48 chosen rules × generative
    call each), then a terminal `done` with the full report."""
    _require_paradigms_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    task = (
        db.query(WordTask)
        .filter_by(base_word_id=word.id)
        .order_by(WordTask.updated_at.desc())
        .first()
    )
    if not (task and chosen_triples(task)):
        raise HTTPException(
            status_code=422,
            detail="no suitability choices captured for this word (confirm it via UI-2 first)",
        )
    rule_ids = [body.grammar_rule_id] if body.grammar_rule_id else None

    def event_stream():
        session = SessionLocal()
        try:
            stream_word = session.get(BaseWord, base_word_id)
            if stream_word is None:
                yield sse_event("error", {"detail": "base word not found"})
                return
            stream_task = (
                session.query(WordTask)
                .filter_by(base_word_id=base_word_id)
                .order_by(WordTask.updated_at.desc())
                .first()
            )
            from services.word_light_generation import (
                make_generative_decomposition_fn,
            )

            _lang = session.get(Language, stream_word.language_id)
            _decompose_fn = make_generative_decomposition_fn(
                target_language_name=(_lang.name if _lang else "") or "the target language"
            )
            reports = []
            for report in iter_ensure_word_paradigms(
                session, stream_word, chosen_triples(stream_task),
                rule_ids=rule_ids, decompose_fn=_decompose_fn,
            ):
                reports.append(report)
                # Persist progress after every rule: if the browser tab closes
                # mid-run, the UI still shows everything generated so far.
                if stream_task is not None:
                    stream_task.details = {
                        **(stream_task.details or {}),
                        "paradigm_ensure": {
                            "base_word_id": str(base_word_id),
                            "word_text": stream_word.text,
                            "rules": reports,
                            "totals": _ensure_totals(reports),
                            "partial": True,
                        },
                    }
                    session.commit()
                yield sse_event("rule", report)
            full = {
                "base_word_id": str(base_word_id),
                "word_text": stream_word.text,
                "rules": reports,
                "totals": _ensure_totals(reports),
            }
            if stream_task is not None:
                stream_task.details = {
                    **(stream_task.details or {}),
                    "paradigm_ensure": full,
                }
                session.commit()
            yield sse_event("done", full)
        finally:
            session.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/api/admin/word-ingestion/words/{base_word_id}/write-table-exercise")
def write_table_exercise_endpoint(
    base_word_id: uuid.UUID, body: WriteTableExerciseRequest, user: Admin, db: DB
):
    """Phase 3 Step 8 pilot: write/reuse one draft table exercise."""
    _require_exercises_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    _require_word_paradigms_generated(db, word)
    rule = db.get(GrammarRule, body.grammar_rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="grammar rule not found")
    sentence_generator = None
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate as _GRT

    _tmpl = db.query(_GRT).filter_by(grammar_rule_id=rule.id).one_or_none()
    _bps = ((_tmpl.template or {}).get("exercise_blueprints") or []) if _tmpl else []
    _bp_kind = _bps[body.blueprint_index].get("kind") if 0 <= body.blueprint_index < len(_bps) else None
    if _bp_kind in ("sentenceGapChoice", "sentenceGapLetters", "correctError", "sentenceTransformation", "variantSelection"):
        from services.sentence_generation import make_generative_sentence_generator
        from models.word_categories import WordCategory as _WordCategory

        _lang = db.get(Language, word.language_id)
        sentence_generator = make_generative_sentence_generator(
            target_language_name=(_lang.name if _lang else "") or "the target language",
            category_slugs=[c.slug for c in db.query(_WordCategory).all()],
        )
    from services.stub_processing import _native_language_id
    from services.word_classification import make_stub_classifier

    stub_classifier = make_stub_classifier(
        db, word.language_id, _native_language_id(db, word.language_id)
    )
    try:
        return write_table_exercise(
            db,
            word,
            rule,
            blueprint_index=body.blueprint_index,
            step_id=body.step_id,
            sentence_generator=sentence_generator,
            stub_classifier=stub_classifier,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/api/admin/word-ingestion/words/{base_word_id}/write-table-exercises")
def write_chosen_table_exercises_endpoint(base_word_id: uuid.UUID, user: Admin, db: DB):
    """Phase 3 pilot batch: draft table exercise per chosen table triple."""
    _require_exercises_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    task = (
        db.query(WordTask)
        .filter_by(base_word_id=word.id)
        .order_by(WordTask.updated_at.desc())
        .first()
    )
    chosen = chosen_triples(task) if task else []
    if not chosen:
        raise HTTPException(
            status_code=422,
            detail="no suitability choices captured for this word (confirm it via UI-2 first)",
        )
    _require_word_paradigms_generated(db, word)
    sentence_generator = None
    if any(c.get("kind") in ("sentenceGapChoice", "sentenceGapLetters", "correctError", "sentenceTransformation", "variantSelection") for c in chosen):
        from services.sentence_generation import make_generative_sentence_generator

        _lang = db.get(Language, word.language_id)
        from models.word_categories import WordCategory as _WordCategory

        sentence_generator = make_generative_sentence_generator(
            target_language_name=(_lang.name if _lang else "") or "the target language",
            category_slugs=[c.slug for c in db.query(_WordCategory).all()],
        )
    from services.stub_processing import _native_language_id
    from services.word_classification import make_stub_classifier

    stub_classifier = make_stub_classifier(
        db, word.language_id, _native_language_id(db, word.language_id)
    )
    return write_chosen_table_exercises(
        db, word, chosen, sentence_generator=sentence_generator,
        stub_classifier=stub_classifier,
    )


@router.post("/api/admin/word-ingestion/words/{base_word_id}/approve-drafts")
def approve_word_drafts_endpoint(base_word_id: uuid.UUID, user: Admin, db: DB):
    """Bulk-approve this word's draft table exercises."""
    _require_exercises_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    _require_word_paradigms_generated(db, word)
    return approve_word_drafts(db, word.id)


@router.get("/api/admin/word-ingestion/words/{base_word_id}/exercises")
def list_word_exercises_endpoint(base_word_id: uuid.UUID, user: Admin, db: DB):
    """Step-5 whole-draft preview, list half: cheap summary rows (rule,
    kind, status, cell count) for this word's exercises. Read-only, so no
    per-word paradigms gate — generation/approval enforce it. Detail is
    fetched lazily per exercise; keep /phase3/words free of draft detail."""
    _require_exercises_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    return list_word_exercises(db, word)


@router.get("/api/admin/word-ingestion/words/{base_word_id}/exercises/{exercise_id}")
def get_word_exercise_detail_endpoint(
    base_word_id: uuid.UUID, exercise_id: uuid.UUID, user: Admin, db: DB
):
    """Step-5 whole-draft preview, detail half: ordered rows x columns x
    cell parts (part_index/role/value) for one exercise of this word."""
    _require_exercises_unlocked(db)
    word = db.get(BaseWord, base_word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="base word not found")
    try:
        return get_word_exercise_detail(db, word, exercise_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class ApproveExercisesRequest(BaseModel):
    exercise_ids: list[uuid.UUID]


@router.post("/api/admin/word-ingestion/exercises/approve")
def approve_exercises_endpoint(body: ApproveExercisesRequest, user: Admin, db: DB):
    """Bulk-approve draft exercises (review surface action)."""
    return approve_exercises(db, body.exercise_ids)


@router.get("/api/admin/word-ingestion/categories")
def word_categories(user: Admin, db: DB):
    """Word-type dropdown for the single-word form, with pipeline mode."""
    return {
        "categories": [
            {
                "id": str(c.id),
                "slug": c.slug,
                "name": c.name,
                "pipeline_mode": pipeline_mode_for_slug(c.slug),
            }
            for c in db.query(WordCategory).order_by(WordCategory.slug).all()
        ]
    }


@router.get("/api/admin/word-ingestion/queue")
def word_queue(user: Admin, db: DB, limit: int = 100):
    """Unfinished-work picker rows (plan §6 Step 0B), most-referenced first.

    Step-3 scope only: words whose paradigms were already generated
    (Step 4 done) are excluded even though their confirm task stays
    `partial` — they are past this step, not unfinished work for it.
    Pending stubs and not-yet-generated partials remain."""
    from services.word_paradigm_ensure import paradigms_generated_map

    capped = max(1, min(limit, 500))
    rows = list_queue(db, statuses=WORD_TASK_OPEN_STATUSES, limit=500)
    generated = paradigms_generated_map(
        db, [row["base_word"].id for row in rows]
    )
    rows = [
        row for row in rows
        if not generated.get(row["base_word"].id, False)
    ][:capped]
    return {
        "queue": [
            {
                "task_id": str(row["task"].id),
                "base_word_id": str(row["base_word"].id),
                "word_text": row["base_word"].text,
                "sense_hint": row["base_word"].sense_hint or "",
                "category_slug": row["category_slug"],
                "status": row["task"].status,
                "trigger": row["task"].trigger,
                "reason": row["task"].reason,
                "attempts": row["task"].attempts,
                "reference_count": row["reference_count"],
            }
            for row in rows
        ]
    }


@router.get("/api/admin/word-ingestion/backfill")
def word_backfill_report(user: Admin, db: DB, language_id: uuid.UUID | None = None, limit: int = 100):
    """Phase 5 backfill sizing: existing full-class lexicon words with no
    linked exercises, ranked by readiness. Read-only, no LLM calls."""
    from services.word_backfill import backfill_report

    return backfill_report(db, language_id=language_id, limit=limit)


class ProcessStubsRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


@router.post("/api/admin/word-ingestion/queue/process-stubs")
def process_stubs_endpoint(body: ProcessStubsRequest, user: Admin, db: DB):
    """Batch-process pending sentence_stub tasks (plan §7.4): most-
    referenced first, capped per run. Each stub runs the pipeline report
    and is confirmed with accept-band choices only; failures stay queued
    with a reason. This makes decider/generative calls per word."""
    _require_paradigms_unlocked(db)
    from services.stub_processing import process_sentence_stubs

    try:
        return process_sentence_stubs(db, limit=body.limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/api/admin/word-ingestion/confirm")
def word_confirm(body: WordConfirmRequest, user: Admin, db: DB):
    """Persist a reviewed word (UI-2 write half; see word_ingestion_confirm)."""
    try:
        return confirm_word(
            db,
            lemma_text=body.lemma_text,
            language_id=body.language_id,
            word_category_id=body.word_category_id,
            native_language_id=body.native_language_id,
            sense_hint=body.sense_hint,
            translation=body.translation,
            task_id=body.task_id,
            word_pattern=body.word_pattern,
            suitability_choices=body.suitability_choices,
        )
    except LookupError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _jsonable_steps(steps: list[dict]) -> list[dict]:
    out = []
    for step in steps:
        row = dict(step)
        if row.get("completed_at") is not None:
            row["completed_at"] = row["completed_at"].isoformat()
        out.append(row)
    return out
