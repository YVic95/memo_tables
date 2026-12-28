import pytest

from crud.table_data import get_or_create_base_word
from crud.word_tasks import get_or_create_task
from services.word_pattern import derive_word_pattern, make_generative_pattern_extractor


class _FakeChainModel:
    def __init__(self, result):
        self.result = result
        self.prompts = []

    def with_structured_output(self, schema):
        outer = self

        class _Chain:
            def invoke(self, prompt):
                outer.prompts.append(prompt)
                return outer.result

        return _Chain()


def test_generative_extractor_prompt_and_parse():
    fake = _FakeChainModel(
        {"pattern": "regular_ar", "facts": "regular -ar verb, no stem change, no irregular yo form", "tags": ["regular"]}
    )
    extract = make_generative_pattern_extractor(
        target_language_name="Spanish", model=fake
    )
    result = extract("hablar", "verb")
    assert result == {
        "pattern": "regular_ar",
        "facts": "regular -ar verb, no stem change, no irregular yo form",
        "tags": ["regular"],
    }
    assert "hablar" in fake.prompts[0]
    assert "language-specific" in fake.prompts[0]


def test_missing_profile_pattern_prompt_has_no_spanish_guidance_or_tags():
    fake = _FakeChainModel({
        "pattern": "regular",
        "facts": "This verb follows the regular conjugation pattern.",
        "tags": ["stem_o_ue"],
    })
    extract = make_generative_pattern_extractor(
        target_language_name="German",
        pattern_guidance={},
        allowed_subtypes={},
        model=fake,
    )
    result = extract("machen", "verb")
    assert result["tags"] == []
    assert "-ar" not in fake.prompts[0]
    assert "no subtype vocabulary is configured" in fake.prompts[0].casefold()


def test_derive_prefers_stored_task_pattern(db_session, language_es, word_category):
    word = get_or_create_base_word(db_session, "hablar", language_es.id, word_category.id)
    task = get_or_create_task(db_session, word.id, "manual_form")
    task.details = {
        "word_pattern": {"pattern": "regular_ar", "facts": "stored facts", "source": "generative"}
    }
    db_session.commit()

    def exploding_extractor(word, slug):  # pragma: no cover - must not be called
        raise AssertionError("extractor called despite stored pattern")

    result = derive_word_pattern(
        db_session, "hablar", category_slug="verb", language_id=language_es.id,
        base_word=word, extractor=exploding_extractor,
    )
    assert result == {"pattern": "regular_ar", "facts": "stored facts", "tags": [], "source": "stored"}


def test_derive_generative_fallback_and_fail_open(db_session, language_es):
    calls = []

    def fake_extractor(word, slug):
        calls.append((word, slug))
        return {"pattern": "stem_ue", "facts": "o->ue stem-changing verb"}

    result = derive_word_pattern(
        db_session, "poder", category_slug="verb", language_id=language_es.id,
        extractor=fake_extractor,
    )
    assert result["source"] == "generative"
    assert result["pattern"] == "stem_ue"
    assert calls == [("poder", "verb")]

    def failing_extractor(word, slug):
        raise RuntimeError("llm down")

    assert derive_word_pattern(
        db_session, "poder", category_slug="verb", language_id=language_es.id,
        extractor=failing_extractor,
    ) is None


def test_confirm_stores_word_pattern_on_task(
    db_session, language_es, language_en, word_category
):
    from services.word_ingestion_confirm import confirm_word

    result = confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="table",
        word_pattern={
            "pattern": "gendered",
            "facts": "regular feminine noun ending -a",
            "source": "generative",
        },
    )
    assert result["task_status"] == "partial"
    from models.base_words import BaseWord

    import uuid as _uuid

    word = db_session.get(BaseWord, _uuid.UUID(result["base_word_id"]))
    stored = derive_word_pattern(
        db_session, "mesa", category_slug="noun", language_id=language_es.id,
        base_word=word, extractor=lambda w, s: (_ for _ in ()).throw(AssertionError("called")),
    )
    assert stored is not None and stored["source"] == "stored"
    assert stored["facts"] == "regular feminine noun ending -a"


def test_confirm_full_word_generates_missing_translation(
    db_session, language_es, language_en, word_category
):
    from services.word_ingestion_confirm import confirm_word
    from models.word_translations import WordTranslation

    result = confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translator=lambda word, slug: "table",
    )
    assert result["translation"] == "table"
    assert "translation" not in result["missing"]
    assert result["missing"] == ["assignment", "forms"]
    rows = db_session.query(WordTranslation).filter_by(translation="table").all()
    assert len(rows) == 1


def test_reconfirm_merges_details_into_existing_task(
    db_session, language_es, language_en, word_category
):
    from services.word_ingestion_confirm import confirm_word
    from crud.word_tasks import get_or_create_task
    from models.word_tasks import WordTask

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    task = get_or_create_task(db_session, word.id, "manual_form", details={"stale": True})
    result = confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="table",
        word_pattern={"pattern": "gendered", "facts": "regular feminine noun ending -a"},
    )
    assert result["task_status"] == "partial"
    stored = db_session.get(WordTask, task.id)
    assert stored.details["word_pattern"]["pattern"] == "gendered"
    assert stored.details["missing"] == ["assignment", "forms"]
    assert stored.details["translation"] == "table"
    assert stored.details["stale"] is True  # merged, not replaced
