from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from models.canonical_rules import CanonicalRule
from models.grammar_rules import GrammarRule
from models.language import Language
from models.base_words import BaseWord
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.word_categories import WordCategory
from models.word_rule_assignments import WordRuleAssignment
from models.word_tasks import WordTask
from models.word_translations import WordTranslation
from routers.auth import require_admin
from serve import app


def _visit_jsonb(self, type_, **kw):
    return self.visit_JSON(type_, **kw)


SQLiteTypeCompiler.visit_JSONB = _visit_jsonb


def test_relationship_explorer_reads_live_database_records():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db_session = sessionmaker(bind=engine)()
    spanish = Language(code="es", name="Spanish")
    english = Language(code="en", name="English")
    category = WordCategory(name="Nouns", slug="noun")
    db_session.add_all([spanish, english, category])
    db_session.flush()
    canonical = CanonicalRule(
        native_language_id=english.id,
        target_language_id=spanish.id,
        word_category_id=category.id,
        level="A1",
        name="Noun Gender",
        description="Masculine vs feminine",
        position=1,
        slug="noun-gender",
        is_active=True,
    )
    db_session.add(canonical)
    db_session.flush()
    grammar_rule = GrammarRule(
        name="Noun Gender",
        description="Masculine vs feminine",
        language_id=spanish.id,
        word_category_id=category.id,
        canonical_rule_id=canonical.id,
    )
    db_session.add(grammar_rule)
    db_session.flush()
    word = BaseWord(
        text="casa",
        language_id=grammar_rule.language_id,
        word_category_id=grammar_rule.word_category_id,
    )
    db_session.add(word)
    db_session.flush()
    # Gap 2 fixtures: 'hoy' is a pending sentence stub with a sense hint;
    # 'casa' has only a done stub task (negative control for the badge).
    stub_word = BaseWord(
        text="hoy",
        language_id=grammar_rule.language_id,
        word_category_id=grammar_rule.word_category_id,
        sense_hint="today",
    )
    db_session.add(stub_word)
    db_session.flush()
    db_session.add_all([
        WordTask(base_word_id=stub_word.id, trigger="sentence_stub", depth=1, status="pending"),
        WordTask(base_word_id=word.id, trigger="sentence_stub", depth=1, status="done"),
    ])
    db_session.flush()
    db_session.add_all([
        WordTranslation(base_word_id=word.id, language_id=grammar_rule.language_id, translation="house"),
        WordRuleAssignment(base_word_id=word.id, grammar_rule_id=grammar_rule.id),
        GrammarRuleExerciseTemplate(
            grammar_rule_id=grammar_rule.id,
            version=2,
            template={
                "exercise_blueprints": [{
                    "kind": "translationChoice",
                    "priority": "high",
                    "word_types": ["noun"],
                    "rationale": "Recall the word meaning.",
                    "blueprint": "Show a support-language prompt and choices.",
                }]
            },
        ),
    ])
    db_session.commit()

    app.dependency_overrides[require_admin] = lambda: {
        "email": "admin@example.com",
        "app_metadata": {"role": "admin"},
    }

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app, follow_redirects=False)
        page = client.get("/admin-panel/exercise-relationships")
        assert page.status_code == 200
        assert "LIVE DATABASE DATA" in page.text
        assert "focused_relationship_explorer.js" in page.text

        catalog = client.get("/api/admin/exercise-relationships?mode=words")
        assert catalog.status_code == 200
        body = catalog.json()
        assert body["counts"]["words"] == 2
        assert body["counts"]["rules"] == 1
        assert body["counts"]["pendingStubs"] == 1
        items_by_title = {item["title"]: item for item in body["items"]}
        assert items_by_title["casa"]["translations"] == ["house"]
        assert items_by_title["casa"]["isStub"] is False
        assert items_by_title["casa"]["stubStatus"] is None
        assert items_by_title["casa"]["senseHint"] == ""
        assert items_by_title["hoy"]["isStub"] is True
        assert items_by_title["hoy"]["stubStatus"] == "pending"
        assert items_by_title["hoy"]["senseHint"] == "today"

        word_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=word&id={word.id}"
        )
        assert word_detail.status_code == 200
        assert word_detail.json()["rules"][0]["title"] == "Noun Gender"
        assert word_detail.json()["guidanceBlueprints"][0]["kind"] == "translationChoice"
        assert word_detail.json()["isStub"] is False

        stub_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=word&id={stub_word.id}"
        )
        assert stub_detail.status_code == 200
        assert stub_detail.json()["isStub"] is True
        assert stub_detail.json()["stubStatus"] == "pending"
        assert stub_detail.json()["senseHint"] == "today"

        exercise_catalog = client.get(
            "/api/admin/exercise-relationships?mode=exercises&exerciseSource=guidance"
        )
        assert exercise_catalog.status_code == 200
        assert exercise_catalog.json()["items"][0]["source"] == "guidance"
        assert exercise_catalog.json()["items"][0]["title"] == "Translation choice"

        guidance_id = exercise_catalog.json()["items"][0]["id"]
        guidance_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=guidance&id={guidance_id}"
        )
        assert guidance_detail.status_code == 200
        assert guidance_detail.json()["templateVersion"] == 2
        assert guidance_detail.json()["instructions"] == "Show a support-language prompt and choices."

        learner_catalog = client.get(
            "/api/admin/exercise-relationships?mode=exercises&exerciseSource=learner"
        )
        assert learner_catalog.status_code == 200
        assert learner_catalog.json()["items"] == []
        # Learner tables are registered ORM models now, so create_all
        # provides storage (previously the explorer reported not-ready).
        assert learner_catalog.json()["exerciseStorageReady"] is True

        # Word-detail learner linkage + exercise-detail word pills: seed a
        # minimal learner exercise linked to 'casa' via its column axis.
        from models.exercise_axes import ExerciseAxis
        from models.exercises import Exercise
        from models.language_pairs import LanguagePair
        from models.video_scenario_steps import VideoScenarioStep
        from models.video_scenarios import VideoScenario

        pair = LanguagePair(native_language_id=english.id, target_language_id=spanish.id)
        db_session.add(pair)
        db_session.flush()
        db_session.refresh(pair)
        scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1")
        db_session.add(scenario)
        db_session.flush()
        db_session.refresh(scenario)
        step = VideoScenarioStep(
            scenario_id=scenario.id, word_category_id=category.id,
            step_key="step-1", step_number=1, title="Step 1", description="...",
        )
        db_session.add(step)
        db_session.flush()
        learner = Exercise(
            grammar_rule_id=grammar_rule.id, scenario_step_id=step.id, kind="table",
            title="casa table", position=0, status="draft",
            source_template_version=2, content_hash="explorer-test-hash",
        )
        db_session.add(learner)
        db_session.flush()
        from models.exercise_table_cells import ExerciseTableCell
        from models.grammar_rule_rows import GrammarRuleRow

        rule_row = GrammarRuleRow(
            grammar_rule_id=grammar_rule.id, label="plural", table_no=1, position=0,
        )
        db_session.add(rule_row)
        db_session.flush()
        column_axis = ExerciseAxis(
            exercise_id=learner.id, side="column", position=0, base_word_id=word.id,
        )
        row_axis = ExerciseAxis(
            exercise_id=learner.id, side="row", position=0,
            grammar_rule_row_id=rule_row.id,
        )
        db_session.add_all([column_axis, row_axis])
        db_session.flush()
        db_session.add(ExerciseTableCell(
            exercise_id=learner.id, row_axis_id=row_axis.id,
            column_axis_id=column_axis.id, value="casas",
        ))
        # Sentence-occurrence regression: word detail must return ALL segments
        # of sentences containing the word, not just this word's tokens.
        from models.sentences import Sentence
        from models.sentence_segments import SentenceSegment

        sentence = Sentence(
            template="La casa es buena.",
            language_id=spanish.id,
            word_category_id=category.id,
            grammar_rule_id=grammar_rule.id,
            row_position=0,
        )
        db_session.add(sentence)
        db_session.flush()
        db_session.add_all([
            SentenceSegment(sentence_id=sentence.id, position=0, text="La", base_word_id=stub_word.id),
            SentenceSegment(sentence_id=sentence.id, position=1, text="casa", base_word_id=word.id),
            SentenceSegment(sentence_id=sentence.id, position=2, text="es buena.", base_word_id=stub_word.id),
        ])
        db_session.commit()

        word_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=word&id={word.id}"
        )
        assert word_detail.status_code == 200
        linked = word_detail.json()["learnerExercises"]
        assert [e["title"] for e in linked] == ["casa table"]
        # Full inline content: the word page renders every linked
        # exercise without a per-exercise click.
        full = word_detail.json()["learnerExerciseDetails"]
        assert [d["title"] for d in full] == ["casa table"]
        assert full[0]["kind"] == "table"
        assert full[0]["cells"][0]["value"] == "casas"
        assert full[0]["cells"][0]["row_label"] == "plural"
        assert "words" not in full[0]
        occurrences = word_detail.json()["sentenceSegments"]
        assert len(occurrences) == 1
        assert occurrences[0]["template"] == "La casa es buena."
        assert [s["text"] for s in occurrences[0]["segments"]] == ["La", "casa", "es buena."]

        exercise_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=exercise&id={learner.id}"
        )
        assert exercise_detail.status_code == 200
        assert exercise_detail.json()["words"] == [
            {"id": str(word.id), "text": "casa", "title": "casa"}
        ]
    finally:
        app.dependency_overrides.clear()
        db_session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
