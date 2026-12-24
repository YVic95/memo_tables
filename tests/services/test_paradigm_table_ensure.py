import pytest

from crud.table_data import create_grammar_rule_row
from crud.word_ingestion_sequence import get_sequence_status
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.word_categories import WordCategory
from services.paradigm_table_ensure import ensure_paradigm_tables


def _blueprint(kind, rows=None, word_types=None):
    example = {"table": {"rows": rows, "columns": [], "cells": []}} if rows is not None else {"items": []}
    return {
        "kind": kind,
        "priority": "high",
        "word_types": word_types or ["noun"],
        "rationale": "r",
        "blueprint": "b",
        "sources": [],
        "example": example,
        "annotations": [],
        "image_hints": [],
        "image_assets": [],
    }


def _template(db_session, rule, blueprints):
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=rule.id,
            template={
                "schema_version": 1,
                "learning_objective": "x",
                "exercise_blueprints": blueprints,
            },
        )
    )
    db_session.commit()


@pytest.fixture()
def verb_rule(db_session, language_es, canonical_rule):
    verb = WordCategory(name="Verbs", slug="verb")
    db_session.add(verb)
    db_session.commit()
    db_session.refresh(verb)
    rule = GrammarRule(
        name="Present verbs",
        language_id=language_es.id,
        word_category_id=verb.id,
        canonical_rule_id=canonical_rule.id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    return rule


class TestEnsureParadigmTables:
    def test_coordinates_rows_ensured_idempotently(
        self, db_session, grammar_rule
    ):
        _template(db_session, grammar_rule, [
            _blueprint("table", rows=[
                {"id": "r1", "label": "Masculino", "table_no": 1, "position": 0},
                {"id": "r2", "label": "Femenino", "table_no": 1, "position": 1},
            ]),
        ])

        dry = ensure_paradigm_tables(db_session, dry_run=True, rule_ids=[grammar_rule.id])
        assert dry["summary"]["rows_missing"] == 2
        assert dry["summary"]["rows_created"] == 0
        assert db_session.query(GrammarRuleRow).count() == 0

        ran = ensure_paradigm_tables(db_session, dry_run=False, rule_ids=[grammar_rule.id])
        assert ran["summary"]["rows_created"] == 2
        assert ran["summary"]["rows_missing"] == 0
        assert db_session.query(GrammarRuleRow).count() == 2

        again = ensure_paradigm_tables(db_session, dry_run=False, rule_ids=[grammar_rule.id])
        assert again["summary"]["rows_created"] == 0
        assert db_session.query(GrammarRuleRow).count() == 2

    def test_legacy_rows_union_by_label_order(
        self, db_session, verb_rule
    ):
        _template(db_session, verb_rule, [
            _blueprint("table", rows=[
                {"id": "a", "label": "yo"},
                {"id": "b", "label": "tú"},
            ], word_types=["verb"]),
            _blueprint("wordTransformation", rows=[
                {"id": "b", "label": "tú"},
                {"id": "c", "label": "él"},
            ], word_types=["verb"]),
        ])

        report = ensure_paradigm_tables(db_session, dry_run=False, rule_ids=[verb_rule.id])
        rule_report = report["rules"][0]
        assert rule_report["mode"] == "legacy_fallback"
        assert [m["label"] for m in rule_report["missing"]] == []
        rows = (
            db_session.query(GrammarRuleRow)
            .filter_by(grammar_rule_id=verb_rule.id)
            .order_by(GrammarRuleRow.position)
            .all()
        )
        assert [(r.table_no, r.position, r.label) for r in rows] == [
            (1, 0, "yo"), (1, 1, "tú"), (1, 2, "él"),
        ]

    def test_no_blueprint_rows_blocked(self, db_session, grammar_rule):
        _template(db_session, grammar_rule, [
            _blueprint("translationMatch"),
        ])
        report = ensure_paradigm_tables(db_session, dry_run=False, rule_ids=[grammar_rule.id])
        assert report["rules"][0]["status"] == "blocked_no_blueprint_rows"
        assert report["summary"]["blocked_no_blueprint_rows"] == 1
        assert report["sequence_step_completed"] is False

    def test_label_mismatch_reported_not_overwritten(
        self, db_session, grammar_rule
    ):
        _template(db_session, grammar_rule, [
            _blueprint("table", rows=[
                {"id": "r1", "label": "Masculino", "table_no": 1, "position": 0},
                {"id": "r2", "label": "Femenino", "table_no": 1, "position": 1},
            ]),
        ])
        create_grammar_rule_row(db_session, grammar_rule.id, "WRONG", None, 1, 0)

        report = ensure_paradigm_tables(db_session, dry_run=False, rule_ids=[grammar_rule.id])
        rule_report = report["rules"][0]
        assert rule_report["mismatches"] == [
            {"table_no": 1, "position": 0,
             "expected_label": "Masculino", "existing_label": "WRONG"}
        ]
        labels = {
            (r.table_no, r.position): r.label
            for r in db_session.query(GrammarRuleRow).all()
        }
        assert labels[(1, 0)] == "WRONG"
        assert labels[(1, 1)] == "Femenino"

    def test_rules_ordered_by_lesson_then_step(
        self, db_session, language_es, language_en, grammar_rule, canonical_rule
    ):
        from models.language_pairs import LanguagePair
        from models.video_scenario_steps import VideoScenarioStep
        from models.video_scenarios import VideoScenario

        # Alphabetically-first rule ("Aardvark rule") sits in Lesson 2; the
        # lesson-order sort must still place the Lesson 1 rule first.
        late_rule = GrammarRule(
            name="Aardvark rule",
            language_id=language_es.id,
            word_category_id=grammar_rule.word_category_id,
            canonical_rule_id=canonical_rule.id,
        )
        db_session.add(late_rule)
        db_session.commit()
        db_session.refresh(late_rule)

        pair = LanguagePair(
            native_language_id=language_en.id, target_language_id=language_es.id
        )
        db_session.add(pair)
        db_session.commit()
        db_session.refresh(pair)
        lesson1 = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson One")
        lesson2 = VideoScenario(language_pair_id=pair.pair_id, lesson_order=2, name="Lesson Two")
        db_session.add_all([lesson1, lesson2])
        db_session.commit()
        db_session.refresh(lesson1)
        db_session.refresh(lesson2)

        def link(rule, scenario, number):
            step = VideoScenarioStep(
                scenario_id=scenario.id,
                word_category_id=rule.word_category_id,
                step_key=f"s-{scenario.lesson_order}-{number}",
                step_number=number,
                title=f"Step {number}",
            )
            db_session.add(step)
            db_session.commit()
            db_session.refresh(step)
            from models.grammar_rule_video_scenario_steps import (
                GrammarRuleVideoScenarioStep,
            )

            db_session.add(
                GrammarRuleVideoScenarioStep(grammar_rule_id=rule.id, step_id=step.id)
            )
            db_session.commit()

        link(grammar_rule, lesson1, 3)   # Noun Gender (grammar_rule fixture)
        link(late_rule, lesson2, 1)      # Aardvark rule
        link(late_rule, lesson1, 9)      # also appears early in Lesson 1 -> wins

        report = ensure_paradigm_tables(db_session, dry_run=True)
        names = [r["rule_name"] for r in report["rules"]]
        # Earliest occurrence wins: Aardvark's Lesson 2 step 1 link is beaten
        # by its Lesson 1 step 9 link, but Noun Gender's Lesson 1 step 3 is
        # earlier still — lesson order beats alphabetical order.
        assert names[0] == grammar_rule.name
        assert names.index(grammar_rule.name) < names.index("Aardvark rule")
        first_by_name = {r["rule_name"]: r for r in report["rules"]}
        assert first_by_name["Aardvark rule"]["first_lesson_order"] == 1
        assert first_by_name["Aardvark rule"]["first_step_number"] == 9
        assert first_by_name[grammar_rule.name]["first_step_number"] == 3

    def test_blocked_rules_do_not_prevent_gate_completion(
        self, db_session, grammar_rule, verb_rule
    ):
        # grammar_rule: ready (blueprint rows). verb_rule: blocked (only a
        # non-table blueprint). Gate must complete despite the blocked rule.
        _template(db_session, grammar_rule, [
            _blueprint("table", rows=[
                {"id": "r1", "label": "Masculino", "table_no": 1, "position": 0},
            ]),
        ])
        _template(db_session, verb_rule, [
            _blueprint("translationMatch"),
        ])
        report = ensure_paradigm_tables(db_session, dry_run=False)
        assert report["gate"]["satisfied"] is True
        assert report["gate"]["ready_rules"] == 1
        assert report["sequence_step_completed"] is True

    def test_gate_blocked_by_mismatch(self, db_session, grammar_rule):
        _template(db_session, grammar_rule, [
            _blueprint("table", rows=[
                {"id": "r1", "label": "Masculino", "table_no": 1, "position": 0},
            ]),
        ])
        create_grammar_rule_row(db_session, grammar_rule.id, "WRONG", None, 1, 0)
        report = ensure_paradigm_tables(db_session, dry_run=False)
        assert report["gate"]["satisfied"] is False
        assert "still missing rows or mismatched" in report["gate"]["blocking_reason"]
        assert report["sequence_step_completed"] is False

    def test_clean_full_run_completes_sequence_step(
        self, db_session, grammar_rule
    ):
        _template(db_session, grammar_rule, [
            _blueprint("table", rows=[
                {"id": "r1", "label": "Masculino", "table_no": 1, "position": 0},
            ]),
        ])
        report = ensure_paradigm_tables(db_session, dry_run=False)
        assert report["sequence_step_completed"] is True
        status = {s["step_key"]: s for s in get_sequence_status(db_session)}
        assert status["table_creation"]["status"] == "completed"
        assert status["closed_class_inventories"]["unlocked"] is True
        assert status["open_class_words"]["unlocked"] is False
