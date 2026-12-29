import pytest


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
        return {
            "answers": answers,
            "escalation_trail": [{"tier": 1, "status": "ok"}],
            "primary_model": "fake-decider",
        }

    return decide


@pytest.fixture()
def categories(db_session):
    from models.word_categories import WordCategory

    cats = {}
    for name, slug in [("Nouns", "noun"), ("Verbs", "verb"), ("Adjectives", "adjective")]:
        cat = WordCategory(name=name, slug=slug)
        db_session.add(cat)
        db_session.commit()
        db_session.refresh(cat)
        cats[slug] = cat
    return cats


class TestClassifyWord:
    def test_confident_primary_and_language_target(
        self, db_session, language_es, language_en, categories
    ):
        from services.word_classification import classify_word

        report = classify_word(
            db_session,
            "mesa",
            language_id=language_es.id,
            native_language_id=language_en.id,
            decider=fake_decider({"is_noun": 0.93, "in_target_language": 0.97}),
        )
        assert report["primary_slug"] == "noun"
        assert report["status"] == "confident"
        assert report["candidates"][0]["slug"] == "noun"
        assert report["language_check"]["status"] == "target"

        from models.word_ingestion_decisions import WordIngestionDecision

        rows = db_session.query(WordIngestionDecision).all()
        families = {(r.family, r.question_key) for r in rows}
        assert ("classification", "is_noun") in families
        assert ("language_check", "in_target_language") in families
        noun_row = next(r for r in rows if r.question_key == "is_noun")
        assert noun_row.word_category_id == categories["noun"].id
        assert noun_row.probability == 0.93

    def test_close_margin_is_review(self, db_session, language_es, language_en, categories):
        from services.word_classification import classify_word

        report = classify_word(
            db_session,
            "banco",
            language_id=language_es.id,
            native_language_id=language_en.id,
            decider=fake_decider(
                {"is_noun": 0.54, "is_adjective": 0.41, "in_target_language": 0.95}
            ),
        )
        assert report["status"] == "review"
        assert report["primary_slug"] == "noun"
        assert report["margin"] == pytest.approx(0.13)

    def test_native_suspected_language(self, db_session, language_es, language_en, categories):
        from services.word_classification import classify_word

        report = classify_word(
            db_session,
            "house",
            language_id=language_es.id,
            native_language_id=language_en.id,
            decider=fake_decider({"is_noun": 0.9, "in_target_language": 0.05}),
        )
        assert report["language_check"]["status"] == "native_suspected"

    def test_gloss_guides_category_questions(self, db_session, language_es, language_en, categories):
        from services.word_classification import classify_word

        seen = {}

        def capturing_decider(state, questions):
            seen.update(questions)
            return fake_decider({"is_verb": 0.95, "in_target_language": 0.95})(state, questions)

        classify_word(
            db_session,
            "militar",
            language_id=language_es.id,
            native_language_id=language_en.id,
            gloss="to serve in the military (verb)",
            decider=capturing_decider,
            log_decisions=False,
        )
        assert "specific sense" in seen["is_verb"]["instructions"]
        # The language check gets the same gloss guidance: a lemma spelled
        # identically in both languages is judged in the given sense.
        assert "specific sense" in seen["in_target_language"]["instructions"]

        seen.clear()
        classify_word(
            db_session,
            "mesa",
            language_id=language_es.id,
            native_language_id=language_en.id,
            decider=capturing_decider,
            log_decisions=False,
        )
        assert "specific sense" not in seen["is_noun"]["instructions"]
        assert "specific sense" not in seen["in_target_language"]["instructions"]

    def test_uncertain_language(self, db_session, language_es, language_en, categories):
        from services.word_classification import classify_word

        report = classify_word(
            db_session,
            "mesa",
            language_id=language_es.id,
            native_language_id=language_en.id,
            decider=fake_decider({"is_noun": 0.9, "in_target_language": 0.7}),
        )
        assert report["language_check"]["status"] == "uncertain"
