import pytest
from sqlalchemy.exc import IntegrityError

from models.exercise_axes import ExerciseAxis
from models.exercise_items import ExerciseItem
from models.exercise_item_options import ExerciseItemOption
from models.exercise_pairs import ExercisePair
from models.exercise_table_cells import ExerciseTableCell
from models.exercise_table_cell_parts import ExerciseTableCellPart
from models.exercise_cell_part_options import ExerciseCellPartOption
from models.exercise_table_cell_sentences import ExerciseTableCellSentence
from models.exercises import Exercise
from models.language_pairs import LanguagePair
from models.sentences import Sentence
from models.sentence_segments import SentenceSegment
from models.sentence_wrong_variants import SentenceWrongVariant
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from services.exercise_content_hash import compute_content_hash


@pytest.fixture()
def scenario_step(db_session, language_en, language_es, word_category):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson one")
    db_session.add(scenario)
    db_session.flush()
    step = VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=word_category.id,
        step_key="step-1",
        step_number=1,
        title="Gender basics",
    )
    db_session.add(step)
    db_session.commit()
    db_session.refresh(step)
    return step


def _exercise(db_session, grammar_rule, scenario_step, **overrides):
    payload = {
        "grammar_rule_id": grammar_rule.id,
        "scenario_step_id": scenario_step.id,
        "kind": "table",
        "title": "Noun gender",
        "content_hash": compute_content_hash({"kind": "table", "cells": []}),
    }
    payload.update(overrides)
    exercise = Exercise(**payload)
    db_session.add(exercise)
    db_session.flush()
    return exercise


def test_table_family_graph_inserts_with_defaults(db_session, grammar_rule, scenario_step):
    exercise = _exercise(db_session, grammar_rule, scenario_step)
    assert exercise.position == 0
    assert exercise.status == "draft"

    row_axis = ExerciseAxis(exercise_id=exercise.id, side="row", position=0, label="Feminine")
    col_axis = ExerciseAxis(exercise_id=exercise.id, side="column", position=0, label="mesa")
    db_session.add_all([row_axis, col_axis])
    db_session.flush()
    cell = ExerciseTableCell(
        exercise_id=exercise.id, row_axis_id=row_axis.id, column_axis_id=col_axis.id, value="la mesa"
    )
    db_session.add(cell)
    db_session.flush()
    part = ExerciseTableCellPart(cell_id=cell.id, part_index=0, role="article", mode="selection", value="la")
    db_session.add(part)
    db_session.flush()
    db_session.add_all([
        ExerciseCellPartOption(cell_part_id=part.id, position=0, text="la"),
        ExerciseCellPartOption(cell_part_id=part.id, position=1, text="el"),
    ])
    db_session.commit()

    assert db_session.query(ExerciseTableCell).count() == 1
    assert db_session.query(ExerciseCellPartOption).count() == 2


def test_axis_exactly_one_source_check(db_session, grammar_rule, scenario_step, language_es, word_category):
    from crud.table_data import get_or_create_base_word

    exercise = _exercise(db_session, grammar_rule, scenario_step, kind="translationMatch",
                         content_hash="hash-axes")
    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    db_session.add(ExerciseAxis(
        exercise_id=exercise.id, side="row", position=0, base_word_id=word.id, label="both sources"
    ))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_exercise_unique_rule_kind_content_hash(db_session, grammar_rule, scenario_step):
    _exercise(db_session, grammar_rule, scenario_step, content_hash="duplicate-hash")
    db_session.commit()
    db_session.add(Exercise(
        grammar_rule_id=grammar_rule.id,
        scenario_step_id=scenario_step.id,
        kind="table",
        title="Copy",
        content_hash="duplicate-hash",
    ))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_item_family_graph_inserts(db_session, grammar_rule, scenario_step, language_es, word_category):
    from crud.table_data import get_or_create_base_word

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    exercise = _exercise(db_session, grammar_rule, scenario_step, kind="translationMatch",
                         content_hash="hash-items")
    item = ExerciseItem(
        exercise_id=exercise.id, position=0, prompt_kind="translation",
        response_kind="singleChoice", correct_option_key="a", prompt_base_word_id=word.id,
    )
    db_session.add(item)
    db_session.flush()
    db_session.add(ExerciseItemOption(item_id=item.id, position=0, option_key="a", text="table"))
    db_session.add(ExercisePair(
        exercise_id=exercise.id, position=0, base_word_id=word.id,
        word_snapshot="mesa", translation_snapshot="table",
    ))
    db_session.commit()

    assert db_session.query(ExerciseItemOption).count() == 1
    assert db_session.query(ExercisePair).count() == 1


def test_segment_and_wrong_variant_composite_fk(
    db_session, grammar_rule, scenario_step, language_es, word_category
):
    from crud.table_data import create_sentence, get_or_create_base_word

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    sentence = create_sentence(db_session, "La mesa es grande.", language_es.id, word_category.id, grammar_rule.id, 0)
    other = create_sentence(db_session, "La silla es grande.", language_es.id, word_category.id, grammar_rule.id, 1)
    segment = SentenceSegment(sentence_id=sentence.id, position=0, text="La", base_word_id=word.id)
    db_session.add(segment)
    db_session.commit()
    db_session.refresh(segment)

    # Wrong variant whose segment belongs to a different sentence must fail
    # the composite FK (sentence_id, target_segment_id) -> segments.
    db_session.add(SentenceWrongVariant(
        sentence_id=other.id,
        grammar_rule_id=grammar_rule.id,
        target_segment_id=segment.id,
        wrong_sentence_text="La mesa es grande.",
    ))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    db_session.add(SentenceWrongVariant(
        sentence_id=sentence.id,
        grammar_rule_id=grammar_rule.id,
        target_segment_id=segment.id,
        wrong_sentence_text="El mesa es grande.",
    ))
    db_session.commit()
    variant = db_session.query(SentenceWrongVariant).one()
    assert variant.reviewed is False
