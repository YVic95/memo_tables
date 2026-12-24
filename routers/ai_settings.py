from typing import Annotated, Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from core.menu import menu_sections
from core.render import render_section
from database import get_db
from graphs.llm import (
    DEFAULTS,
    get_api_key,
    list_decision_models,
    list_models,
    make_llm,
    test_decision_model,
)
from graphs.prompts import correction_prompt
from models.ai_settings import AiSettings
from routers.auth import require_admin


router = APIRouter(tags=["ai-settings"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]
DEFAULT_DECISION_MODEL = "perplexity/pplx-decider-v1.3:free"


class AiSettingsUpdate(BaseModel):
    provider: Literal["opencode", "openrouter"]
    model: str = Field(min_length=1, max_length=255, pattern=r".*\S.*")


class DecisionModelSettingsUpdate(BaseModel):
    provider: Literal["openrouter"] = "openrouter"
    # Either the legacy single `model`, or the ordered fallback chain `models`.
    model: str = Field(default="", max_length=255)
    models: list[str] | None = Field(default=None, max_length=50)


class AiConnectionTest(BaseModel):
    provider: Literal["opencode", "openrouter"]
    model: str = Field(min_length=1, max_length=255, pattern=r".*\S.*")


def _settings_row(db: Session) -> AiSettings:
    row = db.get(AiSettings, 1)
    if row is None:
        row = AiSettings(
            id=1,
            provider="openrouter",
            model=DEFAULTS["openrouter"]["model"],
            decision_provider="openrouter",
            decision_model=DEFAULT_DECISION_MODEL,
            decision_models=[DEFAULT_DECISION_MODEL],
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


@router.get("/admin-panel/ai-settings")
async def ai_settings_page(request: Request, _: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-ai-settings.html",
        fragment_template="menu-sections/_ai_settings_content.html",
        context={"menu_sections": menu_sections, "user": _, "correction_prompt": correction_prompt},
    )


@router.get("/api/admin/ai-settings")
def get_ai_settings(_: Admin, db: DB, provider: Literal["opencode", "openrouter"] | None = None):
    row = _settings_row(db)
    key_provider = provider or row.provider
    return {
        "provider": row.provider,
        "model": row.model,
        "keyConfigured": bool(get_api_key(key_provider)),
        "decisionProvider": row.decision_provider,
        "decisionModel": row.decision_model,
        "decisionModels": row.decision_models or [row.decision_model],
        "decisionKeyConfigured": bool(get_api_key(row.decision_provider)),
        "providers": [
            {"id": provider, "label": details["label"]}
            for provider, details in DEFAULTS.items()
        ],
    }


@router.put("/api/admin/ai-settings")
def update_ai_settings(body: AiSettingsUpdate, _: Admin, db: DB):
    row = _settings_row(db)
    row.provider = body.provider
    row.model = body.model.strip()
    db.commit()
    return {
        "provider": row.provider,
        "model": row.model,
        "keyConfigured": bool(get_api_key(row.provider)),
    }


@router.put("/api/admin/ai-settings/decision-model")
def update_decision_model_settings(body: DecisionModelSettingsUpdate, _: Admin, db: DB):
    candidates = body.models if body.models is not None else [body.model]
    chain: list[str] = []
    for candidate in candidates:
        cleaned = candidate.strip()
        if cleaned and cleaned not in chain:
            chain.append(cleaned)
    if not chain:
        raise HTTPException(status_code=422, detail="Select at least one decision model.")
    row = _settings_row(db)
    row.decision_provider = body.provider
    row.decision_models = chain
    row.decision_model = chain[0]
    db.commit()
    return {
        "provider": row.decision_provider,
        "model": row.decision_model,
        "models": row.decision_models,
        "keyConfigured": bool(get_api_key(row.decision_provider)),
    }


@router.get("/api/admin/ai-settings/models")
def get_ai_models(provider: Literal["opencode", "openrouter"], _: Admin):
    try:
        return {"models": list_models(provider)}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not load models: {exc}") from exc


@router.get("/api/admin/ai-settings/decision-models")
def get_decision_models(_: Admin):
    try:
        return {"models": list_decision_models()}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not load decision models: {exc}") from exc


@router.post("/api/admin/ai-settings/test")
def test_ai_connection(body: AiConnectionTest, _: Admin):
    try:
        response = make_llm(body.provider, body.model, session_id=str(uuid.uuid4())).invoke(
            "Reply with exactly: Connection successful.",
            max_tokens=24,
            temperature=0,
        )
        return {"ok": True, "response": response.content}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI connection failed: {exc}") from exc


class DecisionModelConnectionTest(BaseModel):
    model: str = Field(min_length=1, max_length=255, pattern=r".*\S.*")


@router.post("/api/admin/ai-settings/decision-model/test")
def test_decision_model_connection(body: DecisionModelConnectionTest, _: Admin):
    try:
        return {"ok": True, "result": test_decision_model(body.model.strip())}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Decision model test failed: {exc}") from exc
