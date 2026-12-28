import pytest
from types import SimpleNamespace

from models.language import Language
from models.language_ingestion_profiles import LanguageIngestionProfile
from services.language_profiles import (
    get_profile,
    validate_blueprint_profile_parts,
    validate_profile_payload,
)


def test_missing_profile_has_only_generic_defaults(db_session):
    language = Language(code="de", name="German")
    db_session.add(language)
    db_session.commit()

    profile = get_profile(db_session, language.id)
    assert profile.seed_inventories == {}
    assert profile.auxiliary_words == frozenset()
    assert profile.person_aliases == {}
    assert profile.reflexive_pronouns == frozenset()
    assert profile.pattern_guidance == {}
    assert profile.light_categories == ()

    from services.word_paradigm_ensure import person_key
    assert person_key("ella") == "ella"


def test_seed_script_waits_for_language_rows_and_is_idempotent(db_session):
    from scripts.seed_language_profiles import seed

    assert seed(db_session) is False
    language = Language(code="es", name="Spanish")
    db_session.add(language)
    db_session.commit()
    assert seed(db_session) is True
    assert seed(db_session) is False
    assert get_profile(db_session, language.id).seed_inventories["article"]


def test_spanish_profile_data_is_normalized_and_disjoint(db_session, language_es):
    profile = get_profile(db_session, language_es.id)
    assert "haber" in profile.auxiliary_words
    assert "las" in profile.seed_inventories["article"]
    assert profile.person_aliases["ella"] == "él"
    assert profile.reflexive_pronouns == {"me", "te", "se", "nos", "os"}
    assert profile.reflexive_lemma_suffixes == ("se",)
    assert "-mente" in profile.pattern_guidance["adverb"]


def test_profile_payload_rejects_cross_category_seed_overlap():
    with pytest.raises(ValueError, match="belongs to both"):
        validate_profile_payload({
            "seed_inventories": {"article": ["the"], "pronoun": ["THE"]},
        })


def test_profile_payload_rejects_bad_subtype_slug():
    with pytest.raises(ValueError, match="word_subtypes"):
        validate_profile_payload({"word_subtypes": {"verb": ["bad-tag"]}})


def test_profile_json_round_trip_is_valid(db_session, language_en):
    payload = {
        "seed_inventories": {"article": ["the", "a"]},
        "auxiliary_words": ["be"],
        "person_aliases": {"i": "i"},
        "reflexive_pronoun_by_person": {},
        "reflexive_lemma_suffixes": [],
        "pattern_guidance": {},
        "word_subtypes": {},
        "light_categories": ["article"],
        "lemma_form_note": None,
    }
    normalized = validate_profile_payload(payload)
    row = LanguageIngestionProfile(language_id=language_en.id, **normalized)
    db_session.add(row)
    db_session.commit()
    db_session.info.pop("language_ingestion_profiles", None)
    assert "the" in get_profile(db_session, language_en.id).seed_inventories["article"]


def test_language_aware_part_validation_uses_profile_not_pydantic(db_session, language_es):
    profile = get_profile(db_session, language_es.id)
    blueprint = SimpleNamespace(example={"table": {
        "rows": [{"id": "r1", "label": "Tú"}],
        "baseWords": ["lavarse"],
        "cells": [[{"slots": [{
            "baseWordIndex": 0,
            "parts": [{"role": "pronoun", "value": "me"}],
        }]}]],
    }})
    with pytest.raises(ValueError, match="expected 'te'"):
        validate_blueprint_profile_parts(blueprint, profile)

    blueprint.example["table"]["cells"][0][0]["slots"][0]["parts"][0]["value"] = "te"
    validate_blueprint_profile_parts(blueprint, profile)


def test_spanish_profile_stub_rules_normalized(db_session, language_es):
    profile = get_profile(db_session, language_es.id)
    assert profile.stub_morphology_rules["explicit_words"]["lugar"] == "noun"
    assert profile.stub_morphology_rules["rules"]


def test_profile_payload_rejects_bad_stub_rules():
    with pytest.raises(ValueError, match="stub_morphology_rules"):
        validate_profile_payload({
            "stub_morphology_rules": {"rules": [{"slug": "bogus", "suffixes": ["x"]}]},
        })
