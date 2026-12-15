import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from models.canonical_rules import CanonicalRule
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.grammar_rules import GrammarRule
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from services import lesson_rule_mapping as mapping
from services.lesson_rule_approval import approve_mapping


def seed_lesson(db, native, target, category, *, step_count=1):
    pair = LanguagePair(native_language_id=native.id, target_language_id=target.id)
    db.add(pair)
    db.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Present tense", description="Lesson")
    db.add(scenario)
    db.flush()
    steps = []
    for number in range(1, step_count + 1):
        step = VideoScenarioStep(
            scenario_id=scenario.id,
            word_category_id=category.id,
            step_key=f"step-{number}",
            step_number=number,
            title=f"Step {number}",
            description="Explain the form",
        )
        db.add(step)
        steps.append(step)
    db.commit()
    return scenario, steps


def test_approval_persists_explicit_no_rule_decision(db_session, language_en, language_es, word_category, monkeypatch):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "# Intro\nA transition step.")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)

    result = approve_mapping(
        db_session,
        scenario.id,
        lesson["snapshot_token"],
        [{"step_number": 1, "outcome": "no_rule", "rationale": "This is only an introduction."}],
    )

    assert result["coverage"] == {"status": "complete", "total_steps": 1, "accounted_steps": 1}
    assert db_session.get(VideoScenarioStep, steps[0].id).requires_grammar_rule is False
    assert db_session.query(GrammarRuleVideoScenarioStep).filter_by(step_id=steps[0].id).count() == 0
    assert result["steps"][0]["status"] == "no_rule"


def test_approval_creates_new_rule_and_links_step_atomically(
    db_session, language_en, language_es, word_category, canonical_rule, monkeypatch
):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "The scenario teaches present tense.")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)
    category_key = next(item["key"] for item in lesson["categories"] if item["id"] == str(word_category.id))
    canonical_key = next(item["key"] for item in lesson["canonical_rules"] if item["id"] == str(canonical_rule.id))

    result = approve_mapping(
        db_session,
        scenario.id,
        lesson["snapshot_token"],
        [{
            "step_number": 1,
            "outcome": "new_rule",
            "rationale": "The step teaches a distinct tense form.",
            "new_rule": {
                "name": "Present tense endings",
                "description": "Use these endings to form the present tense.",
                "category_key": category_key,
                "canonical_rule_key": canonical_key,
            },
        }],
    )

    created = db_session.query(GrammarRule).filter_by(name="Present tense endings").one()
    link = db_session.query(GrammarRuleVideoScenarioStep).filter_by(step_id=steps[0].id).one()
    assert link.grammar_rule_id == created.id
    assert created.canonical_rule_id == canonical_rule.id
    assert db_session.get(VideoScenarioStep, steps[0].id).requires_grammar_rule is True
    assert result["coverage"]["status"] == "complete"
    assert result["steps"][0]["linked_rule_name"] == "Present tense endings"
    assert result["steps"][0]["linked_rule_description"] == "Use these endings to form the present tense."


def test_approval_can_create_new_canonical_entry_with_grammar_rule_atomically(
    db_session, language_en, language_es, word_category, monkeypatch
):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "The scenario teaches a new construction.")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)
    category_key = next(item["key"] for item in lesson["categories"] if item["id"] == str(word_category.id))

    approve_mapping(
        db_session,
        scenario.id,
        lesson["snapshot_token"],
        [{
            "step_number": 1,
            "outcome": "new_rule",
            "rationale": "No catalog concept covers this construction.",
            "new_rule": {
                "name": "Present progressive construction",
                "description": "Use this construction for an action in progress.",
                "category_key": category_key,
                "new_canonical_rule": {
                    "name": "Present progressive",
                    "description": "Progressive aspect in the present tense.",
                    "level": "B1",
                },
            },
        }],
    )

    created_canonical = db_session.query(CanonicalRule).filter_by(name="Present progressive").one()
    created_rule = db_session.query(GrammarRule).filter_by(name="Present progressive construction").one()
    link = db_session.query(GrammarRuleVideoScenarioStep).filter_by(step_id=steps[0].id).one()
    assert created_canonical.slug == "present-progressive"
    assert created_canonical.level == "B1"
    assert created_rule.canonical_rule_id == created_canonical.id
    assert link.grammar_rule_id == created_rule.id


def test_stale_snapshot_is_rejected_without_writing(db_session, language_en, language_es, word_category, monkeypatch):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "Lesson content")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)
    db_session.get(VideoScenarioStep, steps[0].id).title = "Changed after analysis"
    db_session.commit()

    with pytest.raises(HTTPException) as error:
        approve_mapping(
            db_session,
            scenario.id,
            lesson["snapshot_token"],
            [{"step_number": 1, "outcome": "no_rule", "rationale": "Intro"}],
        )

    assert error.value.status_code == 409
    assert db_session.get(VideoScenarioStep, steps[0].id).requires_grammar_rule is None


def test_partial_approval_failure_rolls_back_new_rules(
    db_session, language_en, language_es, word_category, canonical_rule, monkeypatch
):
    scenario, _steps = seed_lesson(db_session, language_en, language_es, word_category, step_count=2)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "Two rule steps")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)
    category_key = next(item["key"] for item in lesson["categories"] if item["id"] == str(word_category.id))
    canonical_key = next(item["key"] for item in lesson["canonical_rules"] if item["id"] == str(canonical_rule.id))
    decisions = [
        {
            "step_number": number,
            "outcome": "new_rule",
            "rationale": "Distinct teaching point",
            "new_rule": {
                "name": "Same duplicate name",
                "description": f"Description {number}",
                "category_key": category_key,
                "canonical_rule_key": canonical_key,
            },
        }
        for number in (1, 2)
    ]

    with pytest.raises(HTTPException) as error:
        approve_mapping(db_session, scenario.id, lesson["snapshot_token"], decisions)

    assert error.value.status_code == 409
    assert db_session.query(GrammarRule).filter_by(name="Same duplicate name").count() == 0
    assert db_session.query(GrammarRuleVideoScenarioStep).count() == 0


def test_multiple_steps_can_share_one_new_rule_and_canonical(
    db_session, language_en, language_es, word_category, monkeypatch
):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category, step_count=2)
    monkeypatch.setattr(mapping, "_read_markdown", lambda _db, _scenario: "Two steps teach the same form.")
    lesson = mapping.get_mapping_lesson(db_session, scenario.id, include_markdown=True)
    category_key = next(item["key"] for item in lesson["categories"] if item["id"] == str(word_category.id))
    decisions = [
        {
            "step_number": number,
            "outcome": "new_rule",
            "rationale": "Both steps teach the same grammatical form.",
            "new_rule": {
                "name": "Present progressive construction",
                "description": "Use this construction for an action in progress.",
                "category_key": category_key,
                "new_canonical_rule": {
                    "name": "Present progressive",
                    "description": "Progressive aspect in the present tense.",
                    "level": "B1",
                },
            },
        }
        for number in (1, 2)
    ]

    approve_mapping(db_session, scenario.id, lesson["snapshot_token"], decisions)

    rule = db_session.query(GrammarRule).filter_by(name="Present progressive construction").one()
    canonical = db_session.query(CanonicalRule).filter_by(name="Present progressive").one()
    links = db_session.query(GrammarRuleVideoScenarioStep).filter(
        GrammarRuleVideoScenarioStep.step_id.in_([step.id for step in steps])
    ).all()
    assert rule.canonical_rule_id == canonical.id
    assert len(links) == 2
    assert {link.grammar_rule_id for link in links} == {rule.id}


def test_one_rule_per_step_constraint_is_enforced(db_session, language_en, language_es, word_category, canonical_rule):
    scenario, steps = seed_lesson(db_session, language_en, language_es, word_category)
    one = GrammarRule(
        id=uuid.uuid4(), name="First", description="First", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=canonical_rule.id,
    )
    two = GrammarRule(
        id=uuid.uuid4(), name="Second", description="Second", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=canonical_rule.id,
    )
    db_session.add_all([one, two])
    db_session.flush()
    db_session.add_all([
        GrammarRuleVideoScenarioStep(grammar_rule_id=one.id, step_id=steps[0].id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=two.id, step_id=steps[0].id),
    ])
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
