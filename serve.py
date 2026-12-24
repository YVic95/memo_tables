from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends, Form, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
from fastapi.responses import RedirectResponse
from fastapi.exceptions import HTTPException as FastAPIHTTPException
from fastapi.responses import JSONResponse
from routers.auth import router as auth_router
from routers.languages import router as languages_router
from routers.admin_dashboard import router as admin_dashboard_router
from routers.language_pairs import router as language_pairs_router
from routers.grammar_rules import router as grammar_rules_router
from routers.canonical_rules import router as canonical_rules_router
from routers.legal_pages import router as legal_pages_router
from routers.user_login import router as user_login_router
from routers.create_rule_agent import router as create_rule_agent_router
from routers.save_rule import router as save_rule_router
from routers.generate_table_agent import router as generate_table_router
from routers.edit_tables_agent import router as edit_tables_router
from routers.chat_sessions import router as chat_sessions_router
from routers.chat_messages import router as chat_messages_router
from routers.save_tables_agent import router as save_tables_router
from routers.video_lessons import page_router as video_lessons_page_router
from routers.ai_settings import router as ai_settings_router
from routers.lesson_rule_mapping import router as lesson_rule_mapping_router
from routers.exercise_templates import router as exercise_templates_router
from routers.exercise_relationships import router as exercise_relationships_router
from routers.word_ingestion import router as word_ingestion_router
from routers.video_lessons import router as video_lessons_router
from core.checkpointer import setup_checkpointer

load_dotenv()

@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_checkpointer()
    yield

app = FastAPI(
    title="Memo Tables App",
    version="1.0",
    description="App for learning a language using memo tables",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="static"), name="static")

app.include_router(auth_router)
app.include_router(languages_router)
app.include_router(admin_dashboard_router)
app.include_router(language_pairs_router)
app.include_router(grammar_rules_router)
app.include_router(canonical_rules_router)
app.include_router(legal_pages_router)
app.include_router(user_login_router)
app.include_router(create_rule_agent_router)
app.include_router(save_rule_router)
app.include_router(generate_table_router)
app.include_router(edit_tables_router)
app.include_router(chat_sessions_router)
app.include_router(chat_messages_router)
app.include_router(save_tables_router)
app.include_router(video_lessons_router)
app.include_router(video_lessons_page_router)
app.include_router(ai_settings_router)
app.include_router(lesson_rule_mapping_router)
app.include_router(exercise_templates_router)
app.include_router(exercise_relationships_router)
app.include_router(word_ingestion_router)

# redirect to the login if cookie is expired
@app.exception_handler(FastAPIHTTPException)
async def redirect_unauthenticated(request: Request, exc: FastAPIHTTPException):
    if exc.status_code in (401, 403) and not request.url.path.startswith("/auth"):
        return RedirectResponse(url="/login")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8080)
