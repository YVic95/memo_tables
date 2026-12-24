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
        assert body["counts"]["words"] == 1
        assert body["counts"]["rules"] == 1
        assert body["items"][0]["title"] == "casa"
        assert body["items"][0]["translations"] == ["house"]

        word_detail = client.get(
            f"/api/admin/exercise-relationships/detail?type=word&id={word.id}"
        )
        assert word_detail.status_code == 200
        assert word_detail.json()["rules"][0]["title"] == "Noun Gender"
        assert word_detail.json()["guidanceBlueprints"][0]["kind"] == "translationChoice"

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
    finally:
        app.dependency_overrides.clear()
        db_session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
