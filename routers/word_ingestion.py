"""Word-ingestion run API (Phase 2 slice A: classify + suitability report).

SSE staged endpoint mirroring routers/create_rule_agent.py: the generator
owns its DB session (it outlives the request handler), events are
stage_start / stage_complete / done / error. No UI yet — the real form is a
later slice; this endpoint is the backend it will call.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import SessionLocal, get_db
from models.language import Language
from routers.auth import require_admin
from routers.create_rule_agent import sse_event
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
