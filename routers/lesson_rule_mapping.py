from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from core.menu import menu_sections
from core.render import render_section
from database import get_db
from graphs.lesson_rule_mapping_graph import graph
from graphs.lesson_rule_models import LessonMappingChatResponse
from services.lesson_rule_approval import approve_mapping, validate_decisions
from services.lesson_rule_mapping import get_mapping_lesson, model_context, public_lesson
from models.video_scenarios import VideoScenario
from routers.auth import require_admin


router = APIRouter(tags=["lesson-rule-mapping"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]


class AnalyzeRequest(BaseModel):
    conversation_id: UUID = Field(default_factory=uuid4)


class ReviewMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    conversation_id: UUID
    focused_step_number: int = Field(ge=1)
    snapshot_token: str = Field(min_length=64, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    history: list[ReviewMessage] = Field(default_factory=list, max_length=30)
    decisions: list[dict] = Field(max_length=500)


class ApproveRequest(BaseModel):
    snapshot_token: str = Field(min_length=64, max_length=64)
    decisions: list[dict] = Field(max_length=500)


@router.get("/admin-panel/lesson-rule-mapping")
async def mapping_page(request: Request, user: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-lesson-rule-mapping.html",
        fragment_template="menu-sections/_lesson_rule_mapping_content.html",
        context={"user": user, "menu_sections": menu_sections},
    )


@router.get("/api/admin/lesson-rule-mapping/lessons")
def list_lessons(_: Admin, db: DB):
    scenarios = db.query(VideoScenario).order_by(
        VideoScenario.language_pair_id, VideoScenario.lesson_order, VideoScenario.id
    ).all()
    result = []
    for scenario in scenarios:
        lesson = get_mapping_lesson(db, scenario.id, include_catalog=False)
        result.append({
            "id": lesson["id"],
            "name": lesson["name"],
            "lesson_order": scenario.lesson_order,
            "native_language": lesson["language_pair"]["native_language"],
            "target_language": lesson["language_pair"]["target_language"],
            "coverage": lesson["coverage"],
        })
    return result


@router.get("/api/admin/lesson-rule-mapping/lessons/{scenario_id}")
def lesson_details(scenario_id: UUID, _: Admin, db: DB):
    return public_lesson(get_mapping_lesson(db, scenario_id, include_markdown=True))


def _run_graph(
    lesson: dict,
    *,
    conversation_id: UUID,
    message: str,
    draft: list[dict] | None = None,
    history: list[dict[str, str]] | None = None,
    focused_step_number: int | None = None,
) -> dict:
    try:
        result = graph.invoke(
            {
                "context": model_context(lesson),
                "draft": {"decisions": draft} if draft else None,
                "history": history or [],
                "user_message": message,
                "focused_step_number": focused_step_number,
            },
            config={"configurable": {"thread_id": str(conversation_id)}},
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Lesson analysis failed: {exc}") from exc
    try:
        response = LessonMappingChatResponse.model_validate(result["response"])
        decisions = validate_decisions(
            lesson, [item.model_dump(mode="json") for item in response.decisions]
        )
    except HTTPException as exc:
        raise HTTPException(status_code=502, detail=f"Agent returned an invalid lesson mapping: {exc.detail}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Agent returned an invalid lesson mapping") from exc
    return {"assistant_message": response.assistant_message, "decisions": decisions}


@router.post("/api/admin/lesson-rule-mapping/lessons/{scenario_id}/analyze")
def analyze_lesson(scenario_id: UUID, body: AnalyzeRequest, _: Admin, db: DB):
    lesson = get_mapping_lesson(db, scenario_id, include_markdown=True)
    result = _run_graph(
        lesson,
        conversation_id=body.conversation_id,
        message="Analyze the full lesson and recommend a complete mapping for every step.",
    )
    return {**result, "snapshot_token": lesson["snapshot_token"], "lesson": public_lesson(lesson)}


@router.post("/api/admin/lesson-rule-mapping/lessons/{scenario_id}/chat")
def discuss_lesson(scenario_id: UUID, body: ChatRequest, _: Admin, db: DB):
    lesson = get_mapping_lesson(db, scenario_id, include_markdown=True)
    if lesson["snapshot_token"] != body.snapshot_token:
        raise HTTPException(status_code=409, detail="Lesson data changed. Reload and analyze again.")
    if not any(step["step_number"] == body.focused_step_number for step in lesson["steps"]):
        raise HTTPException(status_code=422, detail="The requested lesson step does not exist.")
    draft = validate_decisions(lesson, body.decisions)
    history = [message.model_dump() for message in body.history]
    result = _run_graph(
        lesson,
        conversation_id=body.conversation_id,
        message=body.message,
        draft=draft,
        history=history,
        focused_step_number=body.focused_step_number,
    )
    return {**result, "snapshot_token": lesson["snapshot_token"]}


@router.post("/api/admin/lesson-rule-mapping/lessons/{scenario_id}/approve")
def approve_lesson_mapping(scenario_id: UUID, body: ApproveRequest, _: Admin, db: DB):
    return approve_mapping(db, scenario_id, body.snapshot_token, body.decisions)
