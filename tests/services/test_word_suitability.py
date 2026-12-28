import pytest

from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.grammar_rules import GrammarRule
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory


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
                "tier": 2,
                "raw": {"type": "noul", "noul": probability},
            }
        return {
            "answers": answers,
            "escalation_trail": [{"tier": 2, "status": "ok"}],
            "primary_model": "fake-decider",
        }

    return decide


def _link_step(db_session, rule, scenario, *, number, category_id):
    step = VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=category_id,
        step_key=f"step-{number}",
        step_number=number,
        title=f"Step {number}",
        description="Teaches the thing",
    )
    db_session.add(step)
    db_session.commit()
    db_session.refresh(step)
    db_session.add(
        GrammarRuleVideoScenarioStep(grammar_rule_id=rule.id, step_id=step.id)
    )
    db_session.commit()
    return step


@pytest.fixture()
def lesson(db_session, language_es, language_en):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.commit()
    db_session.refresh(pair)
    scenario = VideoScenario(
        language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1 — Articles & gender"
    )
    db_session.add(scenario)
    db_session.commit()
    db_session.refresh(scenario)
    return scenario


@pytest.fixture()
def noun_template(db_session, grammar_rule):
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
                    },
                    {
                        "kind": "translationMatch",
                        "priority": "medium",
                        "word_types": [],
                        "rationale": "unclassified blueprint",
                        "blueprint": "?",
                        "sources": [],
                        "example": {},
                        "annotations": [],
                        "image_hints": [],
                        "image_assets": [],
                    },
                    {
                        "kind": "sentenceGapChoice",
                        "priority": "medium",
                        "word_types": ["verb"],
                        "rationale": "verb-only blueprint",
                        "blueprint": "?",
                        "sources": [],
                        "example": {},
                        "annotations": [],
                        "image_hints": [],
                        "image_assets": [],
                    },
                ],
            },
        )
    )
    db_session.commit()


class TestSuitabilityReport:
    def test_fanout_bands_and_log(
        self, db_session, language_es, word_category, grammar_rule, lesson, noun_template
    ):
        from services.word_suitability import build_suitability_report

        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)
        _link_step(db_session, grammar_rule, lesson, number=2, category_id=word_category.id)

        report = build_suitability_report(
            db_session,
            "mesa",
            word_category_slug="noun",
            language_id=language_es.id,
            properties={"has_translation": False},
            decider=fake_decider({"cand_000": 0.95, "cand_001": 0.6}),
        )
        assert len(report["candidates"]) == 2
        assert [c["band"] for c in report["candidates"]] == ["accept", "review"]
        assert report["counts"] == {"accept": 1, "review": 1, "skip": 0}
        assert report["candidates"][0]["kind"] == "table"
        assert report["candidates"][0]["step_number"] == 1
        assert len(report["excluded_unclassified"]) == 1
        assert report["excluded_unclassified"][0]["kind"] == "translationMatch"
        assert report["blocked_no_step"] == []

        from models.word_ingestion_decisions import WordIngestionDecision

        rows = (
            db_session.query(WordIngestionDecision)
            .filter_by(family="suitability")
            .order_by(WordIngestionDecision.question_key)
            .all()
        )
        assert len(rows) == 2
        assert rows[0].exercise_kind == "table"
        assert rows[0].grammar_rule_id == grammar_rule.id
        assert rows[0].scenario_step_id is not None

    def test_exclude_from_suitability_blueprint_flag(
        self, db_session, language_es, word_category, grammar_rule, lesson, noun_template
    ):
        from services.word_suitability import build_suitability_report

        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)
        template_row = (
            db_session.query(GrammarRuleExerciseTemplate)
            .filter_by(grammar_rule_id=grammar_rule.id)
            .one()
        )
        import copy

        template = copy.deepcopy(template_row.template)
        template["exercise_blueprints"][0]["exclude_from_suitability"] = True
        template_row.template = template
        db_session.commit()

        report = build_suitability_report(
            db_session,
            "mesa",
            word_category_slug="noun",
            language_id=language_es.id,
            properties={"has_translation": False},
            decider=fake_decider({"cand_000": 0.95}),
        )
        assert report["candidates"] == []
        assert len(report["excluded_blueprint"]) == 1
        assert report["excluded_blueprint"][0]["kind"] == "table"
        assert report["excluded_blueprint"][0]["blueprint_index"] == 0
        assert "exclude_from_suitability" in report["excluded_blueprint"][0]["reason"]

    def test_rule_without_steps_is_blocked(
        self, db_session, language_es, language_en, word_category, canonical_rule
    ):
        from services.word_suitability import build_suitability_report

        verb_category = WordCategory(name="Verbs", slug="verb")
        db_session.add(verb_category)
        db_session.commit()
        db_session.refresh(verb_category)
        rule = GrammarRule(
            name="Present verbs",
            language_id=language_es.id,
            word_category_id=verb_category.id,
            canonical_rule_id=canonical_rule.id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        db_session.add(
            GrammarRuleExerciseTemplate(
                grammar_rule_id=rule.id,
                template={
                    "schema_version": 1,
                    "learning_objective": "present",
                    "exercise_blueprints": [
                        {
                            "kind": "table",
                            "priority": "high",
                            "word_types": ["verb"],
                            "rationale": "present table",
                            "blueprint": "6 persons",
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

        report = build_suitability_report(
            db_session,
            "hablar",
            word_category_slug="verb",
            language_id=language_es.id,
            decider=fake_decider({}),
        )
        assert report["candidates"] == []
        assert len(report["blocked_no_step"]) == 1
        assert "no linked lesson step" in report["blocked_no_step"][0]["reason"]

    def test_missing_probability_fails_closed_to_review(
        self, db_session, language_es, word_category, grammar_rule, lesson, noun_template
    ):
        from services.word_suitability import band_of, build_suitability_report

        assert band_of(None) == "review"
        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)

        def no_answers(state, questions):
            return {"answers": {}, "escalation_trail": [], "primary_model": "fake"}

        report = build_suitability_report(
            db_session,
            "mesa",
            word_category_slug="noun",
            language_id=language_es.id,
            decider=no_answers,
            log_decisions=False,
        )
        assert report["candidates"][0]["band"] == "review"
        assert report["candidates"][0]["probability"] is None


class TestBatchedSuitability:
    def test_chunks_per_rule_with_progress_and_pattern_criterion(
        self, db_session, language_es, word_category, grammar_rule, lesson, noun_template
    ):
        from services.word_suitability import build_suitability_report

        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)
        _link_step(db_session, grammar_rule, lesson, number=2, category_id=word_category.id)

        calls = []
        base = fake_decider({"cand_000": 0.95, "cand_001": 0.6})

        def recording(state, questions):
            calls.append((state, questions))
            return base(state, questions)

        progress = []
        report = build_suitability_report(
            db_session,
            "mesa",
            word_category_slug="noun",
            language_id=language_es.id,
            decider=recording,
            log_decisions=False,
            batch_size=1,
            progress_cb=progress.append,
        )
        # batch_size=1 splits the rule's 2 candidates into 2 decider calls
        assert [len(q) for _, q in calls] == [1, 1]
        # progress payloads stream resolved-so-far counters
        assert [(p["resolved"], p["total"], p["batch_total"]) for p in progress] == [(1, 2, 2), (2, 2, 2)]
        assert progress[0]["rule_name"] == grammar_rule.name
        # final report shape unchanged
        assert report["counts"] == {"accept": 1, "review": 1, "skip": 0}
        assert len(report["candidates"]) == 2
        # pattern-match requirement rides along in every false criterion
        for _, questions in calls:
            (question,) = questions.values()
            assert "does not exhibit the specific pattern" in question["criteria"]["false"]

    def test_iter_batches_yields_batch_then_done(
        self, db_session, language_es, word_category, grammar_rule, lesson, noun_template
    ):
        from services.word_suitability import iter_suitability_batches

        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)
        events = list(
            iter_suitability_batches(
                db_session,
                "mesa",
                word_category_slug="noun",
                language_id=language_es.id,
                decider=fake_decider({"cand_000": 0.95}),
                log_decisions=False,
            )
        )
        assert [name for name, _ in events] == ["batch", "done"]
        done = events[-1][1]
        assert done["counts"] == {"accept": 1, "review": 0, "skip": 0}
        assert done["batch_total"] == 1


def test_default_suitability_decider_disables_generative_judge(
    db_session, language_es, word_category, grammar_rule, lesson, noun_template, monkeypatch
):
    import graphs.llm as llm_module

    seen = {}

    def fake_escalation(state, questions, **kwargs):
        seen.update(kwargs)
        return {
            "answers": {
                key: {
                    "probability": 0.7,
                    "label": True,
                    "confident": False,
                    "source_model": "fake",
                    "tier": 1,
                }
                for key in questions
            },
            "escalation_trail": [],
            "primary_model": "fake",
        }

    monkeypatch.setattr(llm_module, "decide_with_escalation", fake_escalation)
    _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)

    from services.word_suitability import build_suitability_report

    report = build_suitability_report(
        db_session, "mesa", word_category_slug="noun",
        language_id=language_es.id, log_decisions=False,
    )
    assert seen["use_generative_judge"] is False
    # unsettled (0.7) with no judge => review band, not an accept
    assert report["candidates"][0]["band"] == "review"


class TestPatternExclusion:
    def _setup(self, db_session, grammar_rule, lesson, word_category):
        from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate

        db_session.add(
            GrammarRuleExerciseTemplate(
                grammar_rule_id=grammar_rule.id,
                template={
                    "schema_version": 1,
                    "learning_objective": "gender exceptions",
                    "exercise_blueprints": [
                        {
                            "kind": "table",
                            "priority": "high",
                            "word_types": ["noun"],
                            "word_subtypes": ["gender_exception"],
                            "rationale": "exception table",
                            "blueprint": "el problema / la mano",
                            "sources": [],
                            "example": {},
                            "annotations": [],
                            "image_hints": [],
                        }
                    ],
                },
            )
        )
        db_session.commit()
        _link_step(db_session, grammar_rule, lesson, number=1, category_id=word_category.id)

    def _report(self, db_session, language_es, word_tags):
        from services.word_suitability import build_suitability_report

        return build_suitability_report(
            db_session, "mesa", word_category_slug="noun",
            language_id=language_es.id, decider=fake_decider({}),
            log_decisions=False, word_tags=word_tags,
        )

    def test_mismatched_subtypes_excluded_without_decider(
        self, db_session, language_es, word_category, grammar_rule, lesson
    ):
        self._setup(db_session, grammar_rule, lesson, word_category)
        report = self._report(db_session, language_es, ["regular"])
        assert report["candidates"] == []
        assert len(report["excluded_pattern"]) == 1
        entry = report["excluded_pattern"][0]
        assert entry["word_subtypes"] == ["gender_exception"]
        assert entry["word_tags"] == ["regular"]

    def test_matching_subtypes_proceed(
        self, db_session, language_es, word_category, grammar_rule, lesson
    ):
        self._setup(db_session, grammar_rule, lesson, word_category)
        report = self._report(db_session, language_es, ["gender_exception"])
        assert len(report["candidates"]) == 1
        assert report["excluded_pattern"] == []

    def test_unknown_word_tags_fail_open(
        self, db_session, language_es, word_category, grammar_rule, lesson
    ):
        self._setup(db_session, grammar_rule, lesson, word_category)
        report = self._report(db_session, language_es, None)
        assert len(report["candidates"]) == 1
        assert report["excluded_pattern"] == []
