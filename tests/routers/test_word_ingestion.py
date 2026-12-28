import uuid
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from models.language import Language
from models.language_ingestion_profiles import LanguageIngestionProfile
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
    payload = json.loads(
        (Path(__file__).resolve().parents[2] / "data" / "language-ingestion-profile-es.json")
        .read_text(encoding="utf-8")
    )
    db_session.add(LanguageIngestionProfile(language_id=lang.id, **payload))
    db_session.commit()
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


def test_run_light_stream_sse(admin_client, db_session, language, monkeypatch):
    from models.word_categories import WordCategory

    native = Language(code="en", name="English")
    db_session.add(native)
    db_session.add(WordCategory(name="Articles", slug="article"))
    db_session.commit()
    db_session.refresh(native)

    collected = admin_client.post(
        "/api/admin/word-ingestion/inventories/collect",
        json={
            "language_id": str(language.id),
            "native_language_id": str(native.id),
            "category_slug": "article",
        },
    )
    inventory_id = collected.json()["inventory_id"]

    def fake_run_light(db, inv_id, progress_cb=None):
        progress_cb({"item_id": "x", "word_text": "el", "complete_for_class": True,
                     "missing": []}, 1, 1)
        return {"inventory_id": str(inv_id), "processed": 1,
                "complete_for_class": 1, "incomplete": 0, "results": []}

    monkeypatch.setattr(word_ingestion_router_module, "run_light_pipeline", fake_run_light)
    monkeypatch.setattr(word_ingestion_router_module, "SessionLocal", lambda: db_session)

    response = admin_client.post(
        f"/api/admin/word-ingestion/inventories/{inventory_id}/run-light/stream",
        json={},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: item" in response.text
    assert '"word_text": "el"' in response.text
    assert "event: done" in response.text
    assert '"processed": 1' in response.text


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


def test_language_profile_admin_api_loads_and_saves_generic_settings(admin_client, db_session, language):
    languages = admin_client.get("/api/admin/word-ingestion/languages")
    assert languages.status_code == 200
    assert languages.json()["languages"][0]["id"] == str(language.id)

    generic = Language(code="de", name="German")
    db_session.add(generic)
    db_session.commit()
    path = f"/api/admin/word-ingestion/language-profiles/{generic.id}"
    missing = admin_client.get(path)
    assert missing.status_code == 200
    assert missing.json()["profile"] is None
    assert missing.json()["normalized"]["seed_inventories"] == {}

    payload = {
        "person_aliases": {"he": "he", "she": "he"},
        "reflexive_pronoun_by_person": {},
        "reflexive_lemma_suffixes": [],
    }
    saved = admin_client.put(path, json=payload)
    assert saved.status_code == 200, saved.text
    loaded = admin_client.get(path)
    assert loaded.json()["profile"]["person_aliases"] == payload["person_aliases"]
    assert loaded.json()["profile"]["seed_inventories"] == {}


def test_language_profile_admin_api_rejects_bad_subtype_slug(admin_client, language):
    response = admin_client.put(
        f"/api/admin/word-ingestion/language-profiles/{language.id}",
        json={"word_subtypes": {"verb": ["not-a-slug"]}},
    )
    assert response.status_code == 422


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


def test_generation_step_gate_and_phase3_words(admin_client, db_session, language):
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from crud.table_data import get_or_create_base_word

    cat = WordCategory(name="Nouns", slug="noun")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    word = get_or_create_base_word(db_session, "mesa", language.id, cat.id)
    task = WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1, status="partial",
        details={
            "suitability_review": {"chosen": [{"grammar_rule_id": str(uuid.uuid4())}]},
            "paradigm_ensure": {
                "totals": {"rules": 1, "complete": 1, "incomplete": 0,
                           "blocked_no_rows": 0, "errors": 0, "forms_created": 3,
                           "forms_existing": 0},
                "rules": [{"rule_name": "Noun Gender", "status": "complete",
                           "forms_created": 3, "rows_total": 3, "forms_existing": 0}],
            },
        },
    )
    db_session.add(task)
    db_session.commit()
    plain = get_or_create_base_word(db_session, "silla", language.id, cat.id)
    db_session.add(WordTask(
        base_word_id=plain.id, trigger="manual_form", depth=1, status="partial", details={},
    ))
    db_session.commit()

    # Steps 1-2 not done: generation locked, ensure refused.
    locked = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/ensure-paradigms", json={}
    )
    assert locked.status_code == 422

    for key in ("table_creation", "closed_class_inventories"):
        done = admin_client.post(
            "/api/admin/word-ingestion/sequence/complete",
            json={"step_key": key, "overridden": True},
        )
        assert done.status_code == 200, done.text
    steps = {s["step_key"]: s for s in done.json()["steps"]}
    # Step 4 (paradigms) unlocks through endless step 3 with one eligible word.
    assert steps["paradigms"]["unlocked"] is True
    assert steps["paradigms"]["can_proceed"] is True
    assert steps["paradigms"]["gate"]["eligible_count"] == 1
    # Step 5 (exercises) unlocks because mesa's paradigm-ensure report is
    # complete (not partial) on its latest task.
    assert steps["exercises"]["unlocked"] is True
    assert steps["exercises"]["gate"]["paradigm_generated_count"] == 1

    words = admin_client.get("/api/admin/word-ingestion/phase3/words").json()["words"]
    assert [w["word_text"] for w in words] == ["mesa"]
    assert words[0]["assignments_count"] == 0
    assert words[0]["forms_count"] == 0
    assert words[0]["drafts_count"] == 0
    assert words[0]["approved_count"] == 0
    assert words[0]["paradigms_generated"] is True
    assert words[0]["exercise_eligible"] is True
    assert words[0]["paradigm_ensure"]["totals"]["forms_created"] == 3
    assert words[0]["generated_forms"] == []


def _word_with_chosen(db_session, language, text, ensure_report=None):
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from crud.table_data import get_or_create_base_word

    cat = db_session.query(WordCategory).filter_by(slug="noun").first()
    if cat is None:
        cat = WordCategory(name="Nouns", slug="noun")
        db_session.add(cat)
        db_session.commit()
        db_session.refresh(cat)
    word = get_or_create_base_word(db_session, text, language.id, cat.id)
    details = {
        "suitability_review": {"chosen": [{
            "grammar_rule_id": str(uuid.uuid4()), "blueprint_index": 0,
            "step_id": str(uuid.uuid4()), "kind": "table",
        }]},
    }
    if ensure_report is not None:
        details["paradigm_ensure"] = ensure_report
    task = WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1,
        status="partial", details=details,
    )
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return word, task


def _complete_steps_1_2(db_session):
    from crud.word_ingestion_sequence import complete_step

    complete_step(db_session, "table_creation", overridden=True)
    complete_step(db_session, "closed_class_inventories", overridden=True)


_COMPLETE_REPORT = {
    "totals": {"rules": 1, "complete": 1, "forms_created": 3},
    "rules": [{"rule_name": "Noun Gender", "status": "complete"}],
}


def test_exercises_locked_until_paradigms_generated_globally(admin_client, db_session, language):
    _word_with_chosen(db_session, language, "mesa")  # chosen, but no ensure report
    _complete_steps_1_2(db_session)

    steps = {
        s["step_key"]: s
        for s in admin_client.get("/api/admin/word-ingestion/sequence").json()["steps"]
    }
    assert steps["paradigms"]["unlocked"] is True
    # No paradigm-generated word yet: step-5 tab stays locked with its gate.
    assert steps["exercises"]["unlocked"] is False
    assert steps["exercises"]["can_proceed"] is False
    assert steps["exercises"]["gate"]["satisfied"] is False
    assert steps["exercises"]["gate"]["paradigm_generated_count"] == 0
    assert "step 4" in steps["exercises"]["blocking_reason"]

    refused = admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "exercises"},
    )
    assert refused.status_code == 422


def test_exercises_endpoints_require_paradigms_generated_per_word(
    admin_client, db_session, language
):
    word, task = _word_with_chosen(db_session, language, "mesa")
    _complete_steps_1_2(db_session)

    write_batch = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/write-table-exercises", json={}
    )
    assert write_batch.status_code == 422
    assert "paradigms not generated yet" in write_batch.json()["detail"]

    approve = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/approve-drafts", json={}
    )
    assert approve.status_code == 422
    assert "paradigms not generated yet" in approve.json()["detail"]

    single = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/write-table-exercise",
        json={
            "grammar_rule_id": str(uuid.uuid4()),
            "blueprint_index": 0,
            "step_id": str(uuid.uuid4()),
        },
    )
    assert single.status_code == 422
    assert "paradigms not generated yet" in single.json()["detail"]

    # Read-only preview stays available (empty list) — no drafts can exist
    # yet for this word, and listing does not generate anything.
    listing = admin_client.get(
        f"/api/admin/word-ingestion/words/{word.id}/exercises"
    )
    assert listing.status_code == 200
    assert listing.json()["exercises"] == []

    # A partial (mid-stream) report does not count as generated either.
    task.details = {**task.details, "paradigm_ensure": {**_COMPLETE_REPORT, "partial": True}}
    db_session.commit()
    still = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/approve-drafts", json={}
    )
    assert still.status_code == 422

    # Completing the report flips the per-word gate.
    task.details = {**task.details, "paradigm_ensure": _COMPLETE_REPORT}
    db_session.commit()
    ok = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/approve-drafts", json={}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["approved"] == []


def test_exercise_preview_endpoints(admin_client, db_session, language):
    from models.grammar_rules import GrammarRule
    from models.grammar_rule_rows import GrammarRuleRow
    from models.canonical_rules import CanonicalRule
    from models.exercises import Exercise
    from models.exercise_axes import ExerciseAxis
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.language_pairs import LanguagePair
    from models.video_scenarios import VideoScenario
    from models.video_scenario_steps import VideoScenarioStep
    from models.word_categories import WordCategory

    native = Language(code="en", name="English")
    db_session.add(native)
    db_session.commit()
    db_session.refresh(native)
    word, _task = _word_with_chosen(
        db_session, language, "mesa", ensure_report=_COMPLETE_REPORT
    )
    other, _other_task = _word_with_chosen(
        db_session, language, "silla", ensure_report=_COMPLETE_REPORT
    )
    cat = db_session.query(WordCategory).filter_by(slug="noun").one()
    canon = CanonicalRule(
        native_language_id=native.id, target_language_id=language.id,
        word_category_id=cat.id, level="A1", name="Noun Gender",
        description="gender", position=1, slug="noun-gender-preview", is_active=True,
    )
    db_session.add(canon)
    db_session.commit()
    db_session.refresh(canon)
    rule = GrammarRule(
        name="Noun Gender", description="gender", language_id=language.id,
        word_category_id=cat.id, canonical_rule_id=canon.id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for position, label in enumerate(["singular", "plural"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=position,
        )
        db_session.add(row)
        rows.append(row)
    pair = LanguagePair(native_language_id=native.id, target_language_id=language.id)
    db_session.add(pair)
    db_session.commit()
    db_session.refresh(pair)
    scenario = VideoScenario(
        language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1"
    )
    db_session.add(scenario)
    db_session.commit()
    db_session.refresh(scenario)
    step = VideoScenarioStep(
        scenario_id=scenario.id, word_category_id=cat.id, step_key="step-1",
        step_number=1, title="Step", description="...",
    )
    db_session.add(step)
    db_session.commit()
    db_session.refresh(step)

    exercise = Exercise(
        grammar_rule_id=rule.id, scenario_step_id=step.id, kind="table",
        title="mesa — Noun Gender", position=0, status="draft",
        content_hash="preview-test-hash",
    )
    db_session.add(exercise)
    db_session.flush()
    row_axes = []
    for index, grow in enumerate(rows):
        axis = ExerciseAxis(
            exercise_id=exercise.id, side="row", position=index,
            grammar_rule_row_id=grow.id,
        )
        db_session.add(axis)
        row_axes.append(axis)
    column_axis = ExerciseAxis(
        exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
    )
    db_session.add(column_axis)
    db_session.flush()
    # Insert parts out of order: detail must order by part_index.
    first_cell = ExerciseTableCell(
        exercise_id=exercise.id, row_axis_id=row_axes[0].id,
        column_axis_id=column_axis.id, base_word_id=word.id, value="la mesa",
    )
    second_cell = ExerciseTableCell(
        exercise_id=exercise.id, row_axis_id=row_axes[1].id,
        column_axis_id=column_axis.id, base_word_id=word.id, value="las mesas",
    )
    db_session.add_all([first_cell, second_cell])
    db_session.flush()
    db_session.add_all([
        ExerciseTableCellPart(
            cell_id=first_cell.id, part_index=1, role="form",
            mode="transformation", value="mesa", base_word_id=word.id,
        ),
        ExerciseTableCellPart(
            cell_id=first_cell.id, part_index=0, role="article",
            mode="selection", value="la", base_word_id=word.id,
        ),
    ])
    db_session.commit()
    _complete_steps_1_2(db_session)

    listing = admin_client.get(
        f"/api/admin/word-ingestion/words/{word.id}/exercises"
    )
    assert listing.status_code == 200, listing.text
    items = listing.json()["exercises"]
    assert len(items) == 1
    assert items[0]["exercise_id"] == str(exercise.id)
    assert items[0]["rule_name"] == "Noun Gender"
    assert items[0]["kind"] == "table"
    assert items[0]["status"] == "draft"
    assert items[0]["cell_count"] == 2
    # List stays cheap: no cell/part detail in the payload.
    assert "rows" not in items[0] and "cells" not in items[0]

    detail = admin_client.get(
        f"/api/admin/word-ingestion/words/{word.id}/exercises/{exercise.id}"
    )
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["rule_name"] == "Noun Gender"
    assert [r["label"] for r in body["rows"]] == ["singular", "plural"]
    assert body["columns"][0]["base_word_text"] == "mesa"
    first = body["rows"][0]["cells"][0]
    assert first["value"] == "la mesa"
    assert [(p["part_index"], p["role"], p["value"]) for p in first["parts"]] == [
        (0, "article", "la"), (1, "form", "mesa"),
    ]
    assert first["parts"][0]["base_word_text"] == "mesa"
    assert body["rows"][1]["cells"][0]["parts"] == []

    # Another word's exercise is not visible under this word (and vice versa).
    wrong = admin_client.get(
        f"/api/admin/word-ingestion/words/{other.id}/exercises/{exercise.id}"
    )
    assert wrong.status_code == 404
    missing_word = admin_client.get(
        f"/api/admin/word-ingestion/words/{uuid.uuid4()}/exercises"
    )
    assert missing_word.status_code == 404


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


def test_inventories_collect_close_flow(admin_client, db_session, language):
    from models.word_categories import WordCategory

    native = Language(code="en", name="English")
    db_session.add(native)
    db_session.add(WordCategory(name="Articles", slug="article"))
    db_session.commit()
    db_session.refresh(native)

    collected = admin_client.post(
        "/api/admin/word-ingestion/inventories/collect",
        json={
            "language_id": str(language.id),
            "native_language_id": str(native.id),
            "category_slug": "article",
        },
    )
    assert collected.status_code == 200
    inventory_id = collected.json()["inventory_id"]

    items = admin_client.get(f"/api/admin/word-ingestion/inventories/{inventory_id}/items")
    assert items.status_code == 200
    # No blueprints/lessons in this DB: the curated es article seed remains.
    assert {i["word_text"] for i in items.json()["items"]} == {
        "el", "la", "los", "las", "un", "una", "unos", "unas", "lo",
    }

    closed = admin_client.post(
        f"/api/admin/word-ingestion/inventories/{inventory_id}/close",
        json={"closed": True},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed_by"] == "admin@example.com"

    refused = admin_client.post(
        f"/api/admin/word-ingestion/inventories/{inventory_id}/run-light", json={}
    )
    assert refused.status_code == 422

    bad_cat = admin_client.post(
        "/api/admin/word-ingestion/inventories/collect",
        json={
            "language_id": str(language.id),
            "native_language_id": str(native.id),
            "category_slug": "noun",
        },
    )
    assert bad_cat.status_code == 422


def test_step2_gate_blocks_empty_inventories(admin_client, db_session, language):
    from models.word_categories import WordCategory

    # Unlock step 2 manually (legacy override path) with NO inventories at all.
    admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "table_creation", "overridden": True},
    )
    steps = {s["step_key"]: s for s in admin_client.get("/api/admin/word-ingestion/sequence").json()["steps"]}
    step2 = steps["closed_class_inventories"]
    assert step2["unlocked"] is True
    assert step2["can_proceed"] is False
    assert "no closed inventory" in step2["blocking_reason"]

    refused = admin_client.post(
        "/api/admin/word-ingestion/sequence/complete",
        json={"step_key": "closed_class_inventories"},
    )
    assert refused.status_code == 422

    # Work categories one by one: closing just one of nine is NOT enough —
    # the gate needs every light category closed for the pair (proper_noun
    # is stub-class, unbounded, and never part of this gate).
    native = Language(code="en", name="English")
    db_session.add(native)
    light_slugs = [
        "article", "preposition", "pronoun", "determiner", "conjunction",
        "interjection", "numeral", "composite", "particle",
    ]
    for slug in light_slugs:
        db_session.add(WordCategory(name=slug.title(), slug=slug))
    db_session.commit()
    db_session.refresh(native)

    def collect_and_close(slug):
        collected = admin_client.post(
            "/api/admin/word-ingestion/inventories/collect",
            json={
                "language_id": str(language.id),
                "native_language_id": str(native.id),
                "category_slug": slug,
            },
        ).json()
        admin_client.post(
            f"/api/admin/word-ingestion/inventories/{collected['inventory_id']}/close",
            json={"closed": True},
        )

    collect_and_close("article")
    steps = {s["step_key"]: s for s in admin_client.get("/api/admin/word-ingestion/sequence").json()["steps"]}
    assert steps["closed_class_inventories"]["done"] is False
    assert steps["closed_class_inventories"]["can_proceed"] is False
    assert "1 of 9 categories closed" in steps["closed_class_inventories"]["blocking_reason"]

    for slug in light_slugs[1:]:
        collect_and_close(slug)
    steps = {s["step_key"]: s for s in admin_client.get("/api/admin/word-ingestion/sequence").json()["steps"]}
    assert steps["closed_class_inventories"]["done"] is True
    assert steps["closed_class_inventories"]["status"] == "completed"
    assert steps["open_class_words"]["unlocked"] is True


def test_run_unknown_language_422(admin_client, db_session):
    response = admin_client.post(
        "/api/admin/word-ingestion/run",
        json={"text": "mesa", "language_id": str(uuid.uuid4())},
    )
    assert response.status_code == 422


def _native(db_session):
    native = Language(code="en", name="English")
    db_session.add(native)
    db_session.commit()
    db_session.refresh(native)
    return native


def test_categories_and_queue_endpoints(admin_client, db_session, language):
    from models.word_categories import WordCategory
    from crud.table_data import get_or_create_base_word
    from crud.word_tasks import get_or_create_task

    native = _native(db_session)
    noun = WordCategory(name="Nouns", slug="noun")
    db_session.add(noun)
    db_session.commit()
    db_session.refresh(noun)

    cats = admin_client.get("/api/admin/word-ingestion/categories").json()["categories"]
    by_slug = {c["slug"]: c for c in cats}
    assert by_slug["noun"]["pipeline_mode"] == "full"

    word = get_or_create_base_word(db_session, "mesa", language.id, noun.id)
    get_or_create_task(db_session, word.id, "manual_form", reason="awaiting paradigm")
    queue = admin_client.get("/api/admin/word-ingestion/queue").json()["queue"]
    assert len(queue) == 1
    assert queue[0]["word_text"] == "mesa"
    assert queue[0]["status"] == "pending"

    # Words already through Step 4 (paradigms generated) leave the Step-3
    # picker even though their task stays partial; a pending sentence stub
    # remains listed.
    from models.word_tasks import WordTask

    done_word = get_or_create_base_word(db_session, "abrir", language.id, noun.id)
    db_session.add(WordTask(
        base_word_id=done_word.id, trigger="manual_form", depth=1, status="partial",
        details={"paradigm_ensure": {
            "totals": {"rules": 1, "complete": 1},
            "rules": [{"rule_name": "Present", "status": "complete"}],
        }},
    ))
    stub_word = get_or_create_base_word(db_session, "hoy", language.id, noun.id)
    get_or_create_task(
        db_session, stub_word.id, "sentence_stub", depth=1,
        reason="sentence segment 'hoy.'",
    )
    db_session.commit()
    queue = admin_client.get("/api/admin/word-ingestion/queue").json()["queue"]
    texts = {q["word_text"] for q in queue}
    assert texts == {"mesa", "hoy"}
    hoy_row = next(q for q in queue if q["word_text"] == "hoy")
    assert hoy_row["trigger"] == "sentence_stub"


def test_confirm_stub_word(admin_client, db_session, language):
    from models.word_categories import WordCategory
    from models.base_words import BaseWord

    native = _native(db_session)
    cat = WordCategory(name="Proper nouns", slug="proper_noun")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)

    resp = admin_client.post("/api/admin/word-ingestion/confirm", json={
        "lemma_text": "Madrid", "language_id": str(language.id),
        "word_category_id": str(cat.id), "native_language_id": str(native.id),
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["mode"] == "stub" and data["complete_for_class"] is True
    assert db_session.query(BaseWord).filter_by(text="Madrid").count() == 1


def test_confirm_full_word_stays_partial(admin_client, db_session, language):
    from models.word_categories import WordCategory

    native = _native(db_session)
    cat = WordCategory(name="Nouns", slug="noun")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)

    resp = admin_client.post("/api/admin/word-ingestion/confirm", json={
        "lemma_text": "mesa", "language_id": str(language.id),
        "word_category_id": str(cat.id), "native_language_id": str(native.id),
        "translation": "table",
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["mode"] == "full"
    assert data["task_status"] == "partial"
    assert "assignment" in data["missing"]
    queue = admin_client.get("/api/admin/word-ingestion/queue").json()["queue"]
    assert [q["word_text"] for q in queue] == ["mesa"]


def test_confirm_light_word_assigns_single_rule(admin_client, db_session, language):
    from models.word_categories import WordCategory
    from models.grammar_rules import GrammarRule

    native = _native(db_session)
    cat = WordCategory(name="Articles", slug="article")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    from models.canonical_rules import CanonicalRule

    canon = CanonicalRule(
        native_language_id=native.id, target_language_id=language.id,
        word_category_id=cat.id, level="A1", name="Definite articles",
        description="Articles", position=1, slug="definite-articles", is_active=True,
    )
    db_session.add(canon)
    db_session.commit()
    db_session.refresh(canon)
    db_session.add(GrammarRule(
        name="Definite articles", language_id=language.id,
        word_category_id=cat.id, canonical_rule_id=canon.id,
    ))
    db_session.commit()

    resp = admin_client.post("/api/admin/word-ingestion/confirm", json={
        "lemma_text": "el", "language_id": str(language.id),
        "word_category_id": str(cat.id), "native_language_id": str(native.id),
        "translation": "the",
    })
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["mode"] == "light"
    assert data["grammar_rule_name"] == "Definite articles"
    assert data["complete_for_class"] is True


def test_ensure_paradigms_endpoint(admin_client, db_session, language, monkeypatch):
    from models.canonical_rules import CanonicalRule
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from crud.table_data import get_or_create_base_word

    native = Language(code="en", name="English")
    db_session.add(native)
    db_session.commit()
    db_session.refresh(native)
    cat = WordCategory(name="Nouns", slug="noun")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    canon = CanonicalRule(
        native_language_id=native.id, target_language_id=language.id,
        word_category_id=cat.id, level="A1", name="Noun Gender",
        description="gender", position=1, slug="noun-gender", is_active=True,
    )
    db_session.add(canon)
    db_session.commit()
    db_session.refresh(canon)
    rule = GrammarRule(
        name="Noun Gender", description="gender", language_id=language.id,
        word_category_id=cat.id, canonical_rule_id=canon.id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleRow(
        grammar_rule_id=rule.id, label="singular", description=None, table_no=0, position=0,
    ))
    db_session.commit()

    word = get_or_create_base_word(db_session, "mesa", language.id, cat.id)
    task = WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1, status="partial",
        details={"suitability_review": {"chosen": [{
            "grammar_rule_id": str(rule.id), "blueprint_index": 0,
            "step_id": str(uuid.uuid4()), "kind": "table", "band": "accept",
            "probability": 0.95,
        }]}},
    )
    db_session.add(task)
    db_session.commit()

    from crud.word_ingestion_sequence import complete_step

    complete_step(db_session, "table_creation", overridden=True)
    complete_step(db_session, "closed_class_inventories", overridden=True)

    monkeypatch.setattr(
        "services.word_light_generation.make_generative_forms_generator",
        lambda **kw: (lambda w, rows: {(0, 0): "mesa"}),
    )
    resp = admin_client.post(
        f"/api/admin/word-ingestion/words/{word.id}/ensure-paradigms", json={}
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["totals"]["forms_created"] == 1
    assert data["rules"][0]["status"] == "complete"

    db_session.refresh(task)
    assert task.details["paradigm_ensure"]["totals"]["forms_created"] == 1

    task_id_value = task.id
    monkeypatch.setattr(
        word_ingestion_router_module, "SessionLocal", lambda: db_session
    )
    with admin_client.stream(
        "POST", f"/api/admin/word-ingestion/words/{word.id}/ensure-paradigms/stream", json={}
    ) as streamed:
        assert streamed.status_code == 200
        text = "".join(streamed.iter_text())
    assert "event: rule" in text
    assert "event: done" in text
    # Stream closes its session (the shared test session here): re-query fresh.
    from models.word_tasks import WordTask as _WordTask

    task = db_session.query(_WordTask).filter_by(id=task_id_value).one()
    assert task.details["paradigm_ensure"]["totals"]["rules"] == 1
    assert "partial" not in task.details["paradigm_ensure"]

    missing = admin_client.post(
        f"/api/admin/word-ingestion/words/{uuid.uuid4()}/ensure-paradigms", json={}
    )
    assert missing.status_code == 404
