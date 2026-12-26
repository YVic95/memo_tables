from crud.table_data import (
    get_or_create_base_word,
    get_or_create_word_form,
    get_or_create_word_rule_assignment,
)
from models.exercise_axes import ExerciseAxis
from models.exercises import Exercise
from models.grammar_rule_rows import GrammarRuleRow
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from models.word_tasks import WordTask
from services.word_backfill import backfill_report


def _step(db_session, language_es, language_en, word_category, *, number):
    pair = db_session.query(LanguagePair).first()
    if pair is None:
        pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
        db_session.add(pair)
        db_session.commit()
        db_session.refresh(pair)
    scenario = db_session.query(VideoScenario).first()
    if scenario is None:
        scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1")
        db_session.add(scenario)
        db_session.commit()
        db_session.refresh(scenario)
    step = VideoScenarioStep(
        scenario_id=scenario.id, word_category_id=word_category.id,
        step_key=f"backfill-step-{number}", step_number=number,
        title="Step", description="...",
    )
    db_session.add(step)
    db_session.commit()
    db_session.refresh(step)
    return step


def test_backfill_report_ranks_ready_words_and_excludes_covered_and_light(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 5 backfill sizing: mesa already has a linked exercise (not a
    candidate), article 'la' is light-class (excluded by design), casa is
    paradigms-generated (ranked first, next step 5), libro is bare."""
    article_category = WordCategory(name="Articles", slug="article")
    db_session.add(article_category)
    db_session.commit()
    db_session.refresh(article_category)

    step = _step(db_session, language_es, language_en, word_category, number=31)
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    exercise = Exercise(
        grammar_rule_id=grammar_rule.id, scenario_step_id=step.id, kind="table",
        title="mesa table", position=0, status="draft",
        source_template_version=1, content_hash="backfill-test-hash",
    )
    db_session.add(exercise)
    db_session.flush()
    db_session.add(ExerciseAxis(
        exercise_id=exercise.id, side="column", position=0, base_word_id=mesa.id,
    ))

    casa = get_or_create_base_word(db_session, "casa", language_es.id, word_category.id)
    row = GrammarRuleRow(
        grammar_rule_id=grammar_rule.id, label="cell-0", description=None,
        table_no=0, position=0,
    )
    db_session.add(row)
    db_session.flush()
    assignment = get_or_create_word_rule_assignment(db_session, casa.id, grammar_rule.id)
    get_or_create_word_form(db_session, assignment.id, row.id, "casas")
    db_session.add(WordTask(
        base_word_id=casa.id, trigger="manual_form", depth=1, status="partial",
        details={"paradigm_ensure": {"rules": [{"grammar_rule_id": str(grammar_rule.id)}]}},
    ))

    get_or_create_base_word(db_session, "libro", language_es.id, word_category.id)
    get_or_create_base_word(db_session, "la", language_es.id, article_category.id)
    db_session.commit()

    report = backfill_report(db_session, language_id=language_es.id, limit=100)

    assert report["total_words"] == 4
    assert report["with_exercises"] == 1
    assert report["excluded_light"] == 1
    assert report["candidate_total"] == 2
    assert [c["word_text"] for c in report["candidates"]] == ["casa", "libro"]

    casa_row, libro_row = report["candidates"]
    assert casa_row["paradigms_generated"] is True
    assert casa_row["next_step"] == "step5"
    assert casa_row["forms_count"] == 1
    assert "paradigms_generated" in casa_row["reasons"]
    assert "has_forms" in casa_row["reasons"]
    assert libro_row["paradigms_generated"] is False
    assert libro_row["next_step"] == "step3"
    assert libro_row["forms_count"] == 0
