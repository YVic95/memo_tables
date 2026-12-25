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
from crud.word_tasks import list_queue
from graphs.category_table_config import pipeline_mode_for_slug
from models.word_categories import WordCategory
from models.word_tasks import WORD_TASK_OPEN_STATUSES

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
        else:
            step["can_proceed"] = bool(step["unlocked"] and not step["done"])
            step["blocking_reason"] = None if step["can_proceed"] or step["done"] else "locked by previous step"
    return {"steps": _jsonable_steps(steps)}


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
    """Unfinished-work picker rows (plan §6 Step 0B), most-referenced first."""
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
            for row in list_queue(
                db, statuses=WORD_TASK_OPEN_STATUSES, limit=max(1, min(limit, 500))
            )
        ]
    }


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
