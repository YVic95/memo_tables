import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from models.language import Language
from routers.auth import require_admin
import routers.word_ingestion as word_ingestion_router_module
from serve import app


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    yield session
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    session.close()


@pytest.fixture()
def admin_client(db_session):
    app.dependency_overrides[require_admin] = lambda: {
        "email": "admin@example.com",
        "app_metadata": {"role": "admin"},
    }
    yield TestClient(app, follow_redirects=False)
    app.dependency_overrides.clear()


@pytest.fixture()
def language(db_session):
    lang = Language(code="es", name="Spanish")
    db_session.add(lang)
    db_session.commit()
    db_session.refresh(lang)
    return lang


def test_run_streams_sse_stages(admin_client, db_session, language, monkeypatch):
    def fake_events(db, request):
        yield "stage_start", {"stage": "lookup"}
        yield "done", {"route": "full", "word": request["text"]}

    monkeypatch.setattr(
        word_ingestion_router_module, "run_word_ingestion_events", fake_events
    )
    monkeypatch.setattr(
        word_ingestion_router_module, "SessionLocal", lambda: db_session
    )

    response = admin_client.post(
        "/api/admin/word-ingestion/run",
        json={"text": "mesa", "language_id": str(language.id)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: stage_start" in response.text
    assert "event: done" in response.text
    assert '"route": "full"' in response.text


def test_tables_status_and_ensure(admin_client, db_session):
    status = admin_client.get("/api/admin/word-ingestion/tables/status")
    assert status.status_code == 200
    assert status.json()["summary"]["dry_run"] is True
    assert status.json()["summary"]["rules_considered"] == 0

    ensured = admin_client.post(
        "/api/admin/word-ingestion/tables/ensure", json={"dry_run": True}
    )
    assert ensured.status_code == 200
    assert ensured.json()["sequence_step_completed"] is False


def test_page_renders(admin_client, db_session):
    response = admin_client.get("/admin-panel/word-ingestion")
    assert response.status_code == 200
    assert "Paradigm tables" in response.text


def test_sequence_override_and_reset(admin_client, db_session):
    done = admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "table_creation", "overridden": True},
    )
    assert done.status_code == 200
    steps = {s["step_key"]: s for s in done.json()["steps"]}
    assert steps["table_creation"]["status"] == "overridden"
    assert steps["table_creation"]["completed_by"] == "admin@example.com"
    assert steps["closed_class_inventories"]["unlocked"] is True

    reset = admin_client.post(
        "/api/admin/word-ingestion/sequence/reset",
        json={"step_key": "table_creation"},
    )
    steps = {s["step_key"]: s for s in reset.json()["steps"]}
    assert steps["table_creation"]["status"] == "pending"
    assert steps["closed_class_inventories"]["unlocked"] is False

    bad = admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "bogus"},
    )
    assert bad.status_code == 422


def test_sequence_gate_blocks_proceed_without_ready_rules(admin_client, db_session):
    # No ready rules exist in this DB: derived gate unsatisfied, normal
    # proceed refused server-side, step reports can_proceed=False.
    payload = admin_client.get("/api/admin/word-ingestion/sequence").json()
    first = payload["steps"][0]
    assert first["can_proceed"] is False
    assert first["blocking_reason"] is not None

    refused = admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "table_creation"},
    )
    assert refused.status_code == 422


def test_run_unknown_language_422(admin_client, db_session):
    response = admin_client.post(
        "/api/admin/word-ingestion/run",
        json={"text": "mesa", "language_id": str(uuid.uuid4())},
    )
    assert response.status_code == 422
