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
from services.paradigm_table_ensure import ensure_paradigm_tables, gate_status
from services.word_ingestion_run import run_word_ingestion_events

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
    for step in steps:
        if step["step_key"] == "table_creation":
            step["can_proceed"] = bool(gate["satisfied"] and not step["done"])
            step["blocking_reason"] = None if (gate["satisfied"] or step["done"]) else gate["blocking_reason"]
            step["gate"] = gate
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


def _jsonable_steps(steps: list[dict]) -> list[dict]:
    out = []
    for step in steps:
        row = dict(step)
        if row.get("completed_at") is not None:
            row["completed_at"] = row["completed_at"].isoformat()
        out.append(row)
    return out
