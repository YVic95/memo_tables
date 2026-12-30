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

    def test_stub_classifier_caches_verdict_per_lemma_and_context(
        self, db_session, language_es, language_en, categories, monkeypatch
    ):
        """Session 16 finding 3 (applied): repeated stub classification of
        the same unknown token with the same reason/suggestion context
        within one classifier instance reuses the first verdict instead of
        re-paying a decider call; a different context is a new call, and a
        failed call is not cached (the next call retries)."""
        import services.word_classification as wc

        calls = []

        def fake_classify(db, lemma, **kw):
            calls.append((lemma, kw.get("context_sentence")))
            return {
                "primary_slug": "noun",
                "status": "confident",
                "candidates": [{"slug": "noun", "probability": 0.97}],
                "language_check": {"status": "target"},
            }

        monkeypatch.setattr(wc, "classify_word", fake_classify)
        classify = wc.make_stub_classifier(
            db_session, language_es.id, language_en.id
        )

        first = classify("mesa", "test sentence", "noun")
        second = classify("mesa", "test sentence", "noun")
        assert calls == [("mesa", "test sentence (profile/generator suggestion: noun)")]
        assert second == first and second is not first
        # Mutating a returned report must not poison the cached verdict.
        first["candidates"].append({"slug": "verb", "probability": 0.01})
        third = classify("mesa", "test sentence", "noun")
        assert third["candidates"] == [{"slug": "noun", "probability": 0.97}]
        assert len(calls) == 1

        # A different suggestion is a different context: new decider call.
        classify("mesa", "test sentence", "verb")
        assert len(calls) == 2

        # Failures are not cached: the next identical call retries.
        attempts = {"n": 0}

        def flaky_classify(db, lemma, **kw):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("decider down")
            return {"primary_slug": "noun", "status": "confident"}

        monkeypatch.setattr(wc, "classify_word", flaky_classify)
        classify2 = wc.make_stub_classifier(
            db_session, language_es.id, language_en.id
        )
        with pytest.raises(RuntimeError):
            classify2("silla", "test sentence", None)
        assert classify2("silla", "test sentence", None)["primary_slug"] == "noun"
        assert classify2("silla", "test sentence", None)["primary_slug"] == "noun"
        assert attempts["n"] == 2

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
