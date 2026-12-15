from io import BytesIO

from fastapi import HTTPException
import pytest

from models.grammar_rules import GrammarRule
from models.language_pairs import LanguagePair
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from services import lesson_rule_mapping


def make_lesson(db, native, target, category):
    pair = LanguagePair(native_language_id=native.id, target_language_id=target.id)
    db.add(pair)
    db.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson", description="Description")
    db.add(scenario)
    db.flush()
    step = VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=category.id,
        step_key="step-1",
        step_number=1,
        title="Step one",
        description="Step description",
    )
    db.add(step)
    db.commit()
    return scenario, step


def test_context_uses_the_global_target_language_rule_catalog(db_session, language_en, language_es, word_category, canonical_rule):
    other_category = type(word_category)(name="Verbs", slug="verbs")
    db_session.add(other_category)
    db_session.flush()
    scenario, _step = make_lesson(db_session, language_en, language_es, word_category)
    rules = [
        GrammarRule(
            name="Noun rule", description="Nouns", language_id=language_es.id,
            word_category_id=word_category.id, canonical_rule_id=canonical_rule.id,
        ),
        GrammarRule(
            name="Verb rule", description="Verbs", language_id=language_es.id,
            word_category_id=other_category.id, canonical_rule_id=canonical_rule.id,
        ),
    ]
    db_session.add_all(rules)
    db_session.commit()

    result = lesson_rule_mapping.get_mapping_lesson(db_session, scenario.id)

    assert {rule["name"] for rule in result["rules"]} == {"Noun rule", "Verb rule"}
    assert result["steps"][0]["status"] == "unreviewed"
    assert result["coverage"]["status"] == "unreviewed"


def test_markdown_is_loaded_from_the_lesson_private_storage_asset(db_session, language_en, language_es, word_category, monkeypatch):
    scenario, _step = make_lesson(db_session, language_en, language_es, word_category)
    asset = VideoScenarioAsset(
        scenario_id=scenario.id,
        asset_kind="other",
        storage_bucket="lesson-media",
        object_key="package-1/scenario/scenario.md",
        original_relative_path="scenario/scenario.md",
        content_type="text/markdown",
        file_size_bytes=19,
    )
    db_session.add(asset)
    db_session.commit()
    body = BytesIO(b"# Lesson\nHello world")
    monkeypatch.setattr(lesson_rule_mapping, "_storage_client", lambda: object())
    monkeypatch.setattr(
        lesson_rule_mapping,
        "_fetch_storage_object",
        lambda _client, _args: {"Body": body},
    )

    result = lesson_rule_mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)

    assert result["markdown"] == "# Lesson\nHello world"
    assert lesson_rule_mapping.public_lesson(result)["scenario_markdown"] == "# Lesson\nHello world"
    assert result["snapshot_token"]
    assert body.closed


def test_markdown_is_required_and_only_scenario_markdown_is_accepted(db_session, language_en, language_es, word_category):
    scenario, _step = make_lesson(db_session, language_en, language_es, word_category)
    db_session.add(VideoScenarioAsset(
        scenario_id=scenario.id,
        asset_kind="html_entry",
        storage_bucket="lesson-media",
        object_key="package-1/scenario/index.html",
        original_relative_path="scenario/index.html",
    ))
    db_session.commit()

    with pytest.raises(HTTPException) as error:
        lesson_rule_mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)

    assert error.value.status_code == 404
