import pytest

from crud.table_data import (
    create_grammar_rule_row,
    create_word_rule_assignment,
    get_or_create_base_word,
    get_or_create_word_form,
    get_or_create_word_translation,
)
from models.word_categories import WordCategory
from services.word_lemmatization import LemmaResult, make_generative_lemmatizer


def fake_decider(probabilities):
    def decide(state, questions):
        answers = {}
        for key in questions:
            probability = probabilities.get(key, 0.01)
            answers[key] = {
                "probability": probability,
                "label": probability >= 0.5,
                "confident": probability >= 0.9 or probability <= 0.1,
                "source_model": "fake-decider",
                "tier": 1,
                "raw": {"type": "noul", "noul": probability},
            }
        return {"answers": answers, "escalation_trail": [], "primary_model": "fake-decider"}

    return decide


class FakeStructuredModel:
    def __init__(self, result=None, raises=False):
        self.result = result
        self.raises = raises

    def with_structured_output(self, schema):
        assert schema is LemmaResult
        return self

    def invoke(self, prompt):
        if self.raises:
            raise RuntimeError("llm down")
        return self.result


def _seed_categories(db_session):
    cats = {}
    for name, slug in [
        ("Nouns", "noun"),
        ("Verbs", "verb"),
        ("Articles", "article"),
        ("Adjectives", "adjective"),
        ("Adverbs", "adverb"),
    ]:
        cat = db_session.query(WordCategory).filter_by(slug=slug).one_or_none()
        if cat is None:
            cat = WordCategory(name=name, slug=slug)
            db_session.add(cat)
            db_session.commit()
            db_session.refresh(cat)
        cats[slug] = cat
    return cats


def _events(db_session, request, **kwargs):
    from services.word_ingestion_run import run_word_ingestion_events

    return list(run_word_ingestion_events(db_session, request, **kwargs))


class TestLemmatizer:
    def test_returns_lemma(self):
        lemmatize = make_generative_lemmatizer(
            target_language_name="Spanish",
            model=FakeStructuredModel(LemmaResult(lemma="hablar", already_lemma=False)),
        )
        assert lemmatize("hablo") == "hablar"

    def test_llm_failure_returns_none(self):
        lemmatize = make_generative_lemmatizer(
            target_language_name="Spanish",
            model=FakeStructuredModel(raises=True),
        )
        assert lemmatize("hablo") is None


class TestRunEvents:
    def test_new_word_full_route(
        self, db_session, language_es, language_en, word_category, grammar_rule
    ):
        from tests.services.test_word_suitability import _link_step
        from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
        from models.language_pairs import LanguagePair
        from models.video_scenarios import VideoScenario

        cats = _seed_categories(db_session)
        pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
        db_session.add(pair)
        db_session.commit()
        db_session.refresh(pair)
        scenario = VideoScenario(
            language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1"
        )
        db_session.add(scenario)
        db_session.commit()
        db_session.refresh(scenario)
        _link_step(db_session, grammar_rule, scenario, number=1, category_id=cats["noun"].id)
        db_session.add(
            GrammarRuleExerciseTemplate(
                grammar_rule_id=grammar_rule.id,
                template={
                    "schema_version": 1,
                    "learning_objective": "gender",
                    "exercise_blueprints": [
                        {
                            "kind": "table",
                            "priority": "high",
                            "word_types": ["noun"],
                            "rationale": "gender table",
                            "blueprint": "two rows",
                            "sources": [],
                            "example": {},
                            "annotations": [],
                            "image_hints": [],
                            "image_assets": [],
                        }
                    ],
                },
            )
        )
        db_session.commit()

        suitability_states = []
        base_decider = fake_decider(
            {"is_noun": 0.93, "in_target_language": 0.97, "cand_000": 0.95}
        )

        def recording_decider(state, questions):
            if any(k.startswith("cand_") for k in questions):
                suitability_states.append(state)
            return base_decider(state, questions)

        events = _events(
            db_session,
            {
                "text": "mesa",
                "language_id": language_es.id,
                "native_language_id": language_en.id,
            },
            lemmatize=lambda text: text,
            decider=recording_decider,
            pattern_extractor=lambda word, slug: {
                "pattern": "gendered",
                "facts": "regular feminine noun ending -a (la mesa, las mesas)",
            },
        )
        done = events[-1]
        assert done[0] == "done"
        assert done[1]["route"] == "full"
        assert done[1]["category_slug"] == "noun"
        assert done[1]["suitability"]["counts"] == {"accept": 1, "review": 0, "skip": 0}
        stage_names = [d.get("stage") for name, d in events if name != "done"]
        # lookup x2, classify x2, pattern, suitability start, one streamed batch, suitability complete
        assert stage_names == ["lookup", "lookup", "classify", "classify", "pattern", "suitability", "suitability", "suitability"]
        assert done[1]["word_pattern"]["pattern"] == "gendered"
        # new word + known native language => translatable => true, never false
        assert suitability_states[0]["properties"]["has_translation"] is True
        assert suitability_states[0]["properties"]["word_pattern"]
        batches = [d["batch"] for name, d in events if name == "suitability_batch"]
        assert len(batches) == 1
        assert batches[0]["resolved"] == 1 and batches[0]["total"] == 1
        assert batches[0]["candidates"][0]["band"] == "accept"

    def test_light_route_skips_decider(
        self, db_session, language_es, language_en, word_category
    ):
        cats = _seed_categories(db_session)
        get_or_create_base_word(db_session, "la", language_es.id, cats["article"].id)

        calls = []

        def spy_decider(state, questions):
            calls.append(questions)
            raise AssertionError("decider must not run for light hinted word")

        events = _events(
            db_session,
            {
                "text": "la",
                "language_id": language_es.id,
                "native_language_id": language_en.id,
                "word_category_id": cats["article"].id,
            },
            lemmatize=lambda text: text,
            decider=spy_decider,
        )
        assert events[-1][0] == "done"
        assert events[-1][1]["route"] == "light"
        assert events[-1][1]["mode"] == "light"
        assert calls == []

    def test_exists_complete_short_circuit(
        self, db_session, language_es, language_en, word_category, grammar_rule
    ):
        word = get_or_create_base_word(
            db_session, "mesa", language_es.id, word_category.id
        )
        get_or_create_word_translation(db_session, word.id, language_en.id, "table")
        assignment = create_word_rule_assignment(db_session, word.id, grammar_rule.id)
        row = create_grammar_rule_row(db_session, grammar_rule.id, "sg", None, 1, 0)
        get_or_create_word_form(db_session, assignment.id, row.id, "mesa")

        events = _events(
            db_session,
            {"text": "mesa", "language_id": language_es.id},
            lemmatize=lambda text: pytest.fail("lemmatizer must not run"),
            decider=fake_decider({}),
        )
        assert events[-1][1]["route"] == "exists_complete"

    def test_native_language_stops_run(
        self, db_session, language_es, language_en, word_category
    ):
        _seed_categories(db_session)
        events = _events(
            db_session,
            {
                "text": "house",
                "language_id": language_es.id,
                "native_language_id": language_en.id,
            },
            lemmatize=lambda text: text,
            decider=fake_decider({"is_noun": 0.9, "in_target_language": 0.02}),
        )
        assert events[-1][1]["route"] == "stopped_language"

    def _stub_word(self, db_session, language_es, cats, *, classification=None):
        from models.word_tasks import WordTask

        word = get_or_create_base_word(
            db_session, "correr", language_es.id, cats["noun"].id
        )
        details = {"needs_review": True, "source": "test sentence"}
        if classification is not None:
            details["classification"] = classification
        db_session.add(WordTask(
            base_word_id=word.id, trigger="sentence_stub", depth=1,
            status="pending", reason="test sentence", details=details,
        ))
        db_session.commit()
        return word

    def test_stub_with_stored_classification_skips_decider(
        self, db_session, language_es, language_en, word_category
    ):
        """Classification ran at stub creation (Step 2): the full run reuses
        the stored report and must not call the decider again."""
        cats = _seed_categories(db_session)
        stored = {
            "primary_slug": "article", "status": "confident",
            "candidates": [{"slug": "article", "probability": 0.99}],
            "primary": {"slug": "article"}, "top_probability": 0.99,
            "margin": 0.9, "language_check": {"status": "target"},
        }
        self._stub_word(db_session, language_es, cats, classification=stored)
        calls = []

        def boom(state, questions):
            calls.append(1)
            raise AssertionError("decider must not run")

        events = _events(
            db_session,
            {"text": "correr", "language_id": language_es.id,
             "native_language_id": language_en.id},
            lemmatize=lambda text: text,
            decider=boom,
        )
        assert calls == []
        assert events[-1][1]["route"] == "light"
        assert events[-1][1]["classification"]["primary_slug"] == "article"
        classify_events = [d for _, d in events if d.get("reused")]
        assert classify_events and classify_events[0]["stage"] == "classify"

    def test_review_stored_stub_reclassifies_on_gloss_retry(
        self, db_session, language_es, language_en, word_category
    ):
        """A stored non-confident verdict must not be reused verbatim
        when the caller retries with gloss/context (batch 2: gloss
        retries on calma/camino reproduced identical probabilities
        because the stored report short-circuited the decider). The
        fresh decider call (with the gloss) decides."""
        cats = _seed_categories(db_session)
        stored = {
            "primary_slug": "noun", "status": "review",
            "candidates": [{"slug": "noun", "probability": 0.6}],
            "primary": {"slug": "noun"}, "top_probability": 0.6,
            "margin": 0.05, "language_check": {"status": "target"},
        }
        self._stub_word(db_session, language_es, cats, classification=stored)
        calls = []
        base_decider = fake_decider({"is_article": 0.99, "in_target_language": 0.99})

        def recording(state, questions):
            calls.append((state, questions))
            return base_decider(state, questions)

        events = _events(
            db_session,
            {"text": "correr", "language_id": language_es.id,
             "native_language_id": language_en.id, "gloss": "to run (verb)"},
            lemmatize=lambda text: text,
            decider=recording,
        )
        assert calls, "decider must run on a gloss retry of a review stub"
        assert events[-1][1]["route"] == "light"
        assert events[-1][1]["classification"]["primary_slug"] == "article"
        assert events[-1][1]["classification"]["status"] == "confident"
        assert not [d for _, d in events if d.get("reused")]

    def test_review_stored_stub_reused_without_context_retry(
        self, db_session, language_es, language_en, word_category
    ):
        """Without gloss/context the stored verdict stays authoritative
        (it was made in sentence context at stub creation): no second
        decider run on a bare-lemma retry."""
        cats = _seed_categories(db_session)
        stored = {
            "primary_slug": "article", "status": "review",
            "candidates": [{"slug": "article", "probability": 0.6}],
            "primary": {"slug": "article"}, "top_probability": 0.6,
            "margin": 0.05, "language_check": {"status": "target"},
        }
        self._stub_word(db_session, language_es, cats, classification=stored)

        def boom(state, questions):
            raise AssertionError("decider must not run without a context retry")

        events = _events(
            db_session,
            {"text": "correr", "language_id": language_es.id,
             "native_language_id": language_en.id},
            lemmatize=lambda text: text,
            decider=boom,
        )
        classify_events = [d for _, d in events if d.get("reused")]
        assert classify_events and classify_events[0]["stage"] == "classify"
        assert events[-1][1]["classification"]["primary_slug"] == "article"

    def test_legacy_stub_without_stored_classification_reclassifies(
        self, db_session, language_es, language_en, word_category
    ):
        """Legacy stubs have no stored report: their filed category is an
        untrusted guess, so the classify stage must run despite it."""
        cats = _seed_categories(db_session)
        self._stub_word(db_session, language_es, cats)
        events = _events(
            db_session,
            {"text": "correr", "language_id": language_es.id,
             "native_language_id": language_en.id},
            lemmatize=lambda text: text,
            decider=fake_decider({"is_article": 0.99, "in_target_language": 0.99}),
        )
        assert events[-1][1]["route"] == "light"
        assert events[-1][1]["classification"]["primary_slug"] == "article"
