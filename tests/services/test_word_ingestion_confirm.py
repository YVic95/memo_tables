import pytest


def _fake_decider(probabilities):
    def decide(state, questions):
        answers = {}
        for key in questions:
            probability = probabilities.get(key, 0.01)
            answers[key] = {
                "probability": probability,
                "label": probability >= 0.5,
                "confident": probability >= 0.9 or probability <= 0.1,
                "source_model": "fake-decider",
                "tier": 2,
                "raw": {"type": "noul", "noul": probability},
            }
        return {
            "answers": answers,
            "escalation_trail": [{"tier": 2, "status": "ok"}],
            "primary_model": "fake-decider",
        }

    return decide


@pytest.fixture()
def report_env(db_session, language_es, language_en, word_category, grammar_rule):
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
    from models.language_pairs import LanguagePair
    from models.video_scenario_steps import VideoScenarioStep
    from models.video_scenarios import VideoScenario

    pair = LanguagePair(
        native_language_id=language_en.id, target_language_id=language_es.id
    )
    db_session.add(pair)
    db_session.commit()
    db_session.refresh(pair)
    scenario = VideoScenario(
        language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1"
    )
    db_session.add(scenario)
    db_session.commit()
    db_session.refresh(scenario)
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
                        "blueprint": "two-row gender table",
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
    steps = []
    for number in (1, 2, 3):
        step = VideoScenarioStep(
            scenario_id=scenario.id,
            word_category_id=word_category.id,
            step_key=f"step-{number}",
            step_number=number,
            title=f"Step {number}",
            description="Teaches the thing",
        )
        db_session.add(step)
        db_session.commit()
        db_session.refresh(step)
        db_session.add(
            GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=step.id)
        )
        db_session.commit()
        steps.append(step)
    return steps


def test_confirm_persists_suitability_choices_and_overrides(
    db_session, language_es, language_en, word_category, grammar_rule, report_env
):
    from models.word_ingestion_decisions import WordIngestionDecision
    from models.word_tasks import WordTask
    from services.word_ingestion_confirm import confirm_word
    from services.word_suitability import build_suitability_report

    report = build_suitability_report(
        db_session,
        "mesa",
        word_category_slug="noun",
        language_id=language_es.id,
        properties={"has_translation": False},
        decider=_fake_decider({"cand_000": 0.95, "cand_001": 0.6, "cand_002": 0.05}),
    )
    assert [c["band"] for c in report["candidates"]] == ["accept", "review", "skip"]

    # Admin ticks: untick the accept, tick the review, leave the skip unticked.
    ticks = {"cand_000": False, "cand_001": True, "cand_002": False}
    choices = [
        {
            "key": c["key"],
            "grammar_rule_id": c["grammar_rule_id"],
            "blueprint_index": c["blueprint_index"],
            "step_id": c["step_id"],
            "kind": c["kind"],
            "band": c["band"],
            "probability": c["probability"],
            "accepted": ticks[c["key"]],
        }
        for c in report["candidates"]
    ]
    result = confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="table",
        suitability_choices=choices,
    )

    review = result["suitability_review"]
    assert review["candidate_count"] == 3
    assert review["chosen_count"] == 1
    assert review["chosen_by_band"] == {"accept": 0, "review": 1, "skip": 0}
    assert review["override_count"] == 2
    assert review["chosen"] == [
        {
            "key": "cand_001",
            "grammar_rule_id": str(grammar_rule.id),
            "blueprint_index": 0,
            "step_id": str(report["candidates"][1]["step_id"]),
            "kind": "table",
            "band": "review",
            "probability": 0.6,
        }
    ]

    task = db_session.query(WordTask).one()
    assert task.details["suitability_review"]["chosen_count"] == 1

    rows = (
        db_session.query(WordIngestionDecision)
        .filter_by(family="suitability")
        .order_by(WordIngestionDecision.question_key)
        .all()
    )
    assert rows[0].admin_override == {
        "band": "skip",
        "accepted": False,
        "decider_band": "accept",
        "probability": 0.95,
    }
    assert rows[1].admin_override == {
        "band": "accept",
        "accepted": True,
        "decider_band": "review",
        "probability": 0.6,
    }
    assert rows[2].admin_override is None


def test_confirm_override_matches_candidate_key_not_rule_step(
    db_session, language_es, language_en, word_category, grammar_rule, report_env
):
    """Two candidates sharing (rule, step): overrides must land on the row
    whose question_key matches, not collapse onto one sibling row."""
    from crud.word_ingestion_decisions import log_decision_result
    from models.word_ingestion_decisions import WordIngestionDecision
    from services.word_ingestion_confirm import confirm_word

    step = report_env[0]
    for key, kind, probability in (
        ("cand_000", "table", 0.6),
        ("cand_001", "translationChoice", 0.7),
    ):
        log_decision_result(
            db_session,
            {
                "answers": {
                    key: {
                        "probability": probability,
                        "label": True,
                        "confident": False,
                        "source_model": "fake-decider",
                        "tier": 2,
                        "raw": {"type": "noul", "noul": probability},
                    }
                },
                "escalation_trail": [],
                "primary_model": "fake-decider",
            },
            family="suitability",
            word_text="mesa",
            language_id=language_es.id,
            grammar_rule_id=grammar_rule.id,
            scenario_step_id=step.id,
            exercise_kind=kind,
            state={"probe": key},
        )

    confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="table",
        suitability_choices=[
            {
                "key": "cand_000",
                "grammar_rule_id": str(grammar_rule.id),
                "blueprint_index": 0,
                "step_id": str(step.id),
                "kind": "table",
                "band": "review",
                "probability": 0.6,
                "accepted": True,
            },
            {
                "key": "cand_001",
                "grammar_rule_id": str(grammar_rule.id),
                "blueprint_index": 1,
                "step_id": str(step.id),
                "kind": "translationChoice",
                "band": "review",
                "probability": 0.7,
                "accepted": True,
            },
        ],
    )

    rows = (
        db_session.query(WordIngestionDecision)
        .filter_by(family="suitability")
        .order_by(WordIngestionDecision.question_key)
        .all()
    )
    assert [r.admin_override["probability"] for r in rows] == [0.6, 0.7]


def test_confirm_rejects_malformed_suitability_choice(
    db_session, language_es, language_en, word_category
):
    from services.word_ingestion_confirm import confirm_word

    with pytest.raises(ValueError):
        confirm_word(
            db_session,
            lemma_text="mesa",
            language_id=language_es.id,
            word_category_id=word_category.id,
            native_language_id=language_en.id,
            translation="table",
            suitability_choices=[{"band": "bogus", "accepted": True}],
        )


def test_confirm_light_rule_less_category_translation_only_complete(
    db_session, language_es, language_en
):
    """Conjunction has no covering rules: confirm completes on the
    translation alone (simplified light pipeline)."""
    from models.word_categories import WordCategory
    from services.word_ingestion_confirm import confirm_word

    conj = WordCategory(name="Conjunctions", slug="conjunction")
    db_session.add(conj)
    db_session.commit()
    db_session.refresh(conj)
    result = confirm_word(
        db_session,
        lemma_text="pero",
        language_id=language_es.id,
        word_category_id=conj.id,
        native_language_id=language_en.id,
        translation="but",
    )
    assert result["complete_for_class"] is True
    assert result["missing"] == []
    assert result["details"]["accepted_translation_only"] is True
    assert result["details"]["no_covering_rules"] is True


def test_confirm_reports_completion_gaps(
    db_session, language_es, language_en, word_category, grammar_rule, report_env
):
    """Full words accepted only for row-less rules / only
    wordTransformation triples surface completion_gaps at confirm
    (report-only; bands are captured unchanged)."""
    from services.word_ingestion_confirm import confirm_word
    from services.word_suitability import build_suitability_report

    report = build_suitability_report(
        db_session,
        "mesa",
        word_category_slug="noun",
        language_id=language_es.id,
        properties={"has_translation": False},
        decider=_fake_decider({"cand_000": 0.95}),
    )
    candidate = report["candidates"][0]

    def choice(kind, accepted=True):
        return {
            "key": candidate["key"],
            "grammar_rule_id": candidate["grammar_rule_id"],
            "blueprint_index": candidate["blueprint_index"],
            "step_id": candidate["step_id"],
            "kind": kind,
            "band": candidate["band"],
            "probability": candidate["probability"],
            "accepted": accepted,
        }

    junk_only = confirm_word(
        db_session,
        lemma_text="mesa",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="table",
        suitability_choices=[choice("wordTransformation")],
    )
    assert junk_only["completion_gaps"] == [
        "no_form_bearing_rule_accepted",
        "only_word_transformation_accepts",
    ]
    assert junk_only["details"]["completion_gaps"] == junk_only["completion_gaps"]

    table_only = confirm_word(
        db_session,
        lemma_text="silla",
        language_id=language_es.id,
        word_category_id=word_category.id,
        native_language_id=language_en.id,
        translation="chair",
        suitability_choices=[choice("table")],
    )
    assert table_only["completion_gaps"] == ["no_form_bearing_rule_accepted"]
