from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from core.menu import menu_sections
from core.render import render_section
from database import get_db
from routers.auth import require_admin
from services.exercise_relationship_explorer import explorer_catalog, explorer_detail


router = APIRouter(tags=["exercise-relationships"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]


@router.get("/admin-panel/exercise-relationships")
async def exercise_relationships_page(request: Request, user: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-exercise-relationships.html",
        fragment_template="menu-sections/_exercise_relationships_content.html",
        context={"user": user, "menu_sections": menu_sections},
    )


@router.get("/api/admin/exercise-relationships")
def get_exercise_relationship_catalog(
    _: Admin,
    db: DB,
    mode: Literal["words", "rules", "exercises"],
    query: str = Query(default="", max_length=120),
    word_type: str = Query(default="all", alias="wordType", max_length=80),
    exercise_source: Literal["all", "guidance", "learner"] = Query(default="all", alias="exerciseSource"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
):
    return explorer_catalog(
        db,
        mode,
        query=query,
        word_type=word_type,
        exercise_source=exercise_source,
        offset=offset,
        limit=limit,
    )


@router.get("/api/admin/exercise-relationships/detail")
def get_exercise_relationship_detail(
    _: Admin,
    db: DB,
    entity_type: Literal["word", "rule", "guidance", "exercise"] = Query(alias="type"),
    entity_id: str = Query(alias="id", min_length=1, max_length=80),
):
    result = explorer_detail(db, entity_type, entity_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Relationship entity was not found")
    return result
