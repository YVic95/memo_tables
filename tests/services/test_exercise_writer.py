import pytest


def _step(db_session, language_es, language_en, word_category, *, number, title="Step"):
    from models.language_pairs import LanguagePair
    from models.video_scenario_steps import VideoScenarioStep
    from models.video_scenarios import VideoScenario

    pair = db_session.query(LanguagePair).first()
    if pair is None:
        pair = LanguagePair(
            native_language_id=language_en.id, target_language_id=language_es.id
        )
        db_session.add(pair)
        db_session.commit()
        db_session.refresh(pair)
    scenario = db_session.query(VideoScenario).first()
    if scenario is None:
        scenario = VideoScenario(
            language_pair_id=pair.pair_id, lesson_order=1, name="Lesson 1"
        )
        db_session.add(scenario)
        db_session.commit()
        db_session.refresh(scenario)
    step = VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=word_category.id,
        step_key=f"step-{number}",
        step_number=number,
        title=title,
        description="...",
    )
    db_session.add(step)
    db_session.commit()
    db_session.refresh(step)
    return step


@pytest.fixture()
def table_env(db_session, language_es, language_en, word_category, grammar_rule):
    from crud.table_data import get_or_create_base_word, get_or_create_word_form, get_or_create_word_rule_assignment
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow

    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=grammar_rule.id,
            version=3,
            template={
                "schema_version": 1,
                "learning_objective": "future",
                "exercise_blueprints": [
                    {
                        "kind": "table",
                        "priority": "high",
                        "word_types": ["noun"],
                        "rationale": "future table",
                        "blueprint": "grid of future forms",
                        "sources": [],
                        "example": {
                            "table": {
                                "rows": [
                                    {"id": "r-Yo", "label": "Yo", "translation": "I"},
                                    {"id": "r-Tú", "label": "Tú", "translation": "you"},
                                ],
                                "columns": [{"id": "c-mesa", "label": "mesa"}],
                                "cells": [],
                                "kinds": ["table"],
                                "baseWords": ["mesa"],
                            }
                        },
                        "annotations": [],
                        "image_hints": [],
                        "image_assets": [],
                    }
                ],
            },
        )
    )
    db_session.commit()
    rows = []
    for position, label in enumerate(["Yo", "Tú"]):
        row = GrammarRuleRow(
            grammar_rule_id=grammar_rule.id, label=label, description=None,
            table_no=0, position=position,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, word.id, grammar_rule.id)
    forms = [
        get_or_create_word_form(db_session, assignment.id, rows[0].id, "mesaré"),
        get_or_create_word_form(db_session, assignment.id, rows[1].id, "mesarás"),
    ]
    step = _step(db_session, language_es, language_en, word_category, number=1)
    return {"word": word, "rows": rows, "forms": forms, "step": step}


def test_write_table_exercise_draft_and_idempotent_idempotency(
    db_session, grammar_rule, table_env
):
    from models.exercise_axes import ExerciseAxis
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    result = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    assert result["created"] is True
    assert result["status"] == "draft"
    assert result["cells"] == 2
    assert result["position"] == 0

    import uuid as _uuid

    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    assert exercise.source_template_version == 3
    axes = (
        db_session.query(ExerciseAxis)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseAxis.side, ExerciseAxis.position)
        .all()
    )
    assert [(a.side, a.position) for a in axes] == [
        ("column", 0), ("row", 0), ("row", 1),
    ]
    cells = (
        db_session.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseTableCell.value)
        .all()
    )
    assert [c.value for c in cells] == ["mesarás", "mesaré"]
    assert all(c.word_form_id is not None for c in cells)

    again = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    assert again["created"] is False
    assert again["exercise_id"] == result["exercise_id"]
    assert db_session.query(Exercise).count() == 1


def test_write_table_exercise_per_step_fanout(
    db_session, language_es, language_en, word_category, grammar_rule, table_env
):
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    other_step = _step(db_session, language_es, language_en, word_category, number=2)
    first = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    second = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=other_step.id,
    )
    assert first["exercise_id"] != second["exercise_id"]
    assert first["content_hash"] != second["content_hash"]
    assert db_session.query(Exercise).count() == 2


def test_write_table_exercise_requires_complete_forms(
    db_session, grammar_rule, table_env
):
    from models.exercises import Exercise
    from models.word_forms import WordForm
    from services.exercise_writer import write_table_exercise

    db_session.query(WordForm).filter_by(form="mesarás").delete()
    db_session.commit()
    with pytest.raises(ValueError, match="incomplete paradigm"):
        write_table_exercise(
            db_session, table_env["word"], grammar_rule,
            blueprint_index=0, step_id=table_env["step"].id,
        )
    assert db_session.query(Exercise).count() == 0


def _compound_env(db_session, language_es, language_en, word_category, grammar_rule):
    """haber (aux) + correr (participle) + compound rule, parts-based cells."""
    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    def _row(rule, label, position):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=position,
        )
        db_session.add(row)
        db_session.commit()
        db_session.refresh(row)
        return row

    aux_rule = _rule("Present conjugation of haber as auxiliary")
    aux_rows = [_row(aux_rule, "Yo", 0), _row(aux_rule, "Tú", 1)]
    participle_rule = _rule("Regular past participle endings -ado and -ido")
    participle_row = _row(participle_rule, "correr", 0)
    compound_rule = _rule("Formation of pretérito perfecto with haber + participle")
    compound_rows = [_row(compound_rule, "Yo", 0), _row(compound_rule, "Tú", 1)]
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=compound_rule.id,
            version=2,
            template={"exercise_blueprints": [{
                "kind": "wordTransformation",
                "example": {"table": {
                    "rows": [{"label": "Yo"}, {"label": "Tú"}],
                    "columns": [{"label": "correr"}],
                    "cells": [[
                        {"slots": [
                            {"kind": "wordTransformation", "parts": [
                                {"mode": "transformation", "role": "verb", "index": 0,
                                 "value": "he", "baseWord": "haber"}], "value": "he"},
                            {"kind": "wordTransformation", "parts": [
                                {"mode": "transformation", "role": "participle", "index": 0,
                                 "value": "corrido", "baseWord": "correr"}], "value": "corrido"},
                        ], "value": ["he", "corrido"]},
                    ]],
                }},
            }]},
        )
    )
    db_session.commit()

    haber = get_or_create_base_word(db_session, "haber", language_es.id, word_category.id)
    aux_assignment = get_or_create_word_rule_assignment(db_session, haber.id, aux_rule.id)
    get_or_create_word_form(db_session, aux_assignment.id, aux_rows[0].id, "he")
    get_or_create_word_form(db_session, aux_assignment.id, aux_rows[1].id, "has")

    correr = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    part_assignment = get_or_create_word_rule_assignment(db_session, correr.id, participle_rule.id)
    participle_form = get_or_create_word_form(
        db_session, part_assignment.id, participle_row.id, "corrido"
    )
    step = _step(db_session, language_es, language_en, word_category, number=7)
    return {
        "haber": haber, "correr": correr, "compound_rule": compound_rule,
        "aux_rule": aux_rule, "participle_form": participle_form, "step": step,
    }


def test_write_compound_exercise_assembles_ordered_parts(
    db_session, language_es, language_en, word_category, grammar_rule
):
    import uuid as _uuid

    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    env = _compound_env(db_session, language_es, language_en, word_category, grammar_rule)
    result = write_table_exercise(
        db_session, env["correr"], env["compound_rule"],
        blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    assert exercise.kind == "wordTransformation"

    cells = (
        db_session.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseTableCell.value)
        .all()
    )
    assert [c.value for c in cells] == ["has corrido", "he corrido"]  # aux first, not glued/reversed

    yo_cell = next(c for c in cells if c.value == "he corrido")
    parts = (
        db_session.query(ExerciseTableCellPart)
        .filter_by(cell_id=yo_cell.id)
        .order_by(ExerciseTableCellPart.part_index)
        .all()
    )
    assert [(p.part_index, p.role, p.value) for p in parts] == [
        (0, "verb", "he"),
        (1, "participle", "corrido"),
    ]
    assert parts[0].base_word_id == env["haber"].id
    assert parts[1].base_word_id == env["correr"].id
    assert parts[1].word_form_id == env["participle_form"].id

    again = write_table_exercise(
        db_session, env["correr"], env["compound_rule"],
        blueprint_index=0, step_id=env["step"].id,
    )
    assert again["created"] is False
    assert db_session.query(Exercise).count() == 1


def test_write_chosen_batch_and_approve_word_drafts(
    db_session, grammar_rule, table_env
):
    from models.exercises import Exercise
    from services.exercise_writer import (
        approve_word_drafts,
        write_chosen_table_exercises,
    )

    word = table_env["word"]
    step_id = str(table_env["step"].id)
    chosen = [
        {"grammar_rule_id": str(grammar_rule.id), "blueprint_index": 0,
         "step_id": step_id, "kind": "table", "band": "accept", "probability": 0.95},
        {"grammar_rule_id": str(grammar_rule.id), "blueprint_index": 0,
         "step_id": step_id, "kind": "table", "band": "accept", "probability": 0.95},  # dup
        {"grammar_rule_id": str(grammar_rule.id), "blueprint_index": 0,
         "step_id": step_id, "kind": "translationChoice", "band": "accept",
         "probability": 0.95},  # non-table: skipped by batch filter
    ]
    report = write_chosen_table_exercises(db_session, word, chosen)
    assert report["triples_considered"] == 1
    assert len(report["created"]) == 1
    assert report["errors"] == []

    again = write_chosen_table_exercises(db_session, word, chosen)
    assert len(again["created"]) == 0
    assert len(again["reused"]) == 1

    outcome = approve_word_drafts(db_session, word.id)
    assert outcome["approved"] == [report["created"][0]["exercise_id"]]
    assert db_session.query(Exercise).one().status == "approved"


def test_batch_ensures_prerequisites_then_assembles_compound(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Generate exercises on a compound triple: haber + participle forms are
    ensured in the background first, then parts are assembled ("he corrido")."""
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.word_forms import WordForm
    from models.word_rule_assignments import WordRuleAssignment
    from services.exercise_writer import write_chosen_table_exercises

    env = _compound_env(db_session, language_es, language_en, word_category, grammar_rule)
    # Wipe haber forms: prerequisites must be re-ensured by the batch itself.
    haber_assignment = (
        db_session.query(WordRuleAssignment).filter_by(base_word_id=env["haber"].id).one()
    )
    db_session.query(WordForm).filter_by(word_rule_assignment_id=haber_assignment.id).delete()
    db_session.commit()

    def fake_generator(word_text, rows):
        if word_text == "haber":
            return {(r["table_no"], r["position"]): f for r, f in zip(rows, ["he", "has"])}
        return {(0, 0): "corrido"}

    chosen = [{
        "grammar_rule_id": str(env["compound_rule"].id), "blueprint_index": 0,
        "step_id": str(env["step"].id), "kind": "wordTransformation",
        "band": "accept", "probability": 0.95,
    }]
    report = write_chosen_table_exercises(
        db_session, env["correr"], chosen, forms_generator=fake_generator
    )
    assert len(report["created"]) == 1, report["errors"]
    assert report["errors"] == []
    assert db_session.query(WordForm).filter_by(
        word_rule_assignment_id=haber_assignment.id
    ).count() == 2
    exercise = db_session.query(Exercise).one()
    values = sorted(
        c.value for c in db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    )
    assert values == ["has corrido", "he corrido"]


def test_write_simple_word_transformation_exercise(
    db_session, grammar_rule, table_env
):
    """Non-compound wordTransformation blueprints write like table, plus one
    transformation part per cell."""
    import uuid as _uuid

    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from services.exercise_writer import write_table_exercise

    template_row = (
        db_session.query(GrammarRuleExerciseTemplate)
        .filter_by(grammar_rule_id=grammar_rule.id)
        .one()
    )
    template = dict(template_row.template)
    wt_bp = dict(template["exercise_blueprints"][0])
    wt_bp["kind"] = "wordTransformation"
    wt_bp["example"] = {"table": {
        "rows": [{"label": "Yo"}, {"label": "Tú"}],
        "columns": [{"label": "mesa"}],
        "cells": [[{"slots": [{"kind": "wordTransformation", "parts": [
            {"mode": "transformation", "role": "form", "index": 0, "value": "mesaré"},
        ], "value": "mesaré"}], "value": ["mesaré"]}]],
    }}
    template["exercise_blueprints"] = template["exercise_blueprints"] + [wt_bp]
    template_row.template = template
    db_session.commit()

    result = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=1, step_id=table_env["step"].id,
    )
    assert result["created"] is True
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    assert exercise.kind == "wordTransformation"
    cells = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    assert len(cells) == 2
    parts = (
        db_session.query(ExerciseTableCellPart)
        .join(ExerciseTableCell, ExerciseTableCellPart.cell_id == ExerciseTableCell.id)
        .filter(ExerciseTableCell.exercise_id == exercise.id)
        .all()
    )
    assert len(parts) == 2
    assert all(p.mode == "transformation" and p.part_index == 0 for p in parts)


def test_approve_exercises_bulk(db_session, grammar_rule, table_env):
    import uuid

    from models.exercises import Exercise
    from services.exercise_writer import approve_exercises, write_table_exercise

    result = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    exercise_id = uuid.UUID(result["exercise_id"])
    outcome = approve_exercises(db_session, [exercise_id, uuid.uuid4()])
    assert outcome["approved"] == [str(exercise_id)]
    assert outcome["already_approved"] == []
    assert len(outcome["not_found"]) == 1
    assert db_session.get(Exercise, exercise_id).status == "approved"

    again = approve_exercises(db_session, [exercise_id])
    assert again["already_approved"] == [str(exercise_id)]
    assert again["approved"] == []


def _neg_cmd_env(db_session, language_es, language_en, word_category, grammar_rule):
    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    def _rows(rule, labels):
        out = []
        for pos, label in enumerate(labels):
            row = GrammarRuleRow(
                grammar_rule_id=rule.id, label=label, description=None,
                table_no=0, position=pos,
            )
            db_session.add(row)
            out.append(row)
        db_session.commit()
        for row in out:
            db_session.refresh(row)
        return out

    subj_rule = _rule("Regular formation of the present subjunctive")
    subj_rows = _rows(subj_rule, ["Tú", "Vosotros"])
    neg_rule = _rule("Negative tú and vosotros commands")
    _rows(neg_rule, ["Tú", "Vosotros"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=neg_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "table",
            "example": {"table": {
                "rows": [{"label": "Tú"}, {"label": "Vosotros"}],
                "columns": [{"label": "correr"}],
                "cells": [[{"slots": [{"kind": "table", "value": "no corras"}],
                             "value": ["no corras"]}]],
            }},
        }]},
    ))
    refl_rule = _rule("Regular reflexive -ar verbs in the present tense")
    _rows(refl_rule, ["Yo", "Tú"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=refl_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "lavar"}],
                "cells": [[{"slots": [
                    {"kind": "wordTransformation", "parts": [
                        {"mode": "selection", "role": "pronoun", "index": 0,
                         "value": "me"},
                        {"mode": "transformation", "role": "verb", "index": 1,
                         "value": "lavo", "baseWord": "lavar"}],
                     "value": "me lavo"},
                ], "value": ["me lavo"]}]],
            }},
        }]},
    ))
    db_session.commit()

    correr = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, correr.id, subj_rule.id)
    get_or_create_word_form(db_session, assignment.id, subj_rows[0].id, "corras")
    get_or_create_word_form(db_session, assignment.id, subj_rows[1].id, "corráis")
    step = _step(db_session, language_es, language_en, word_category, number=8)
    return {"correr": correr, "neg_rule": neg_rule, "refl_rule": refl_rule, "step": step}


def test_write_negative_command_assembles_no_plus_subjunctive(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Regression: negative commands wrote 'corrido corrido' via the
    role=None own-token fallback; now literal 'no' + subjunctive form."""
    import uuid as _uuid

    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    env = _neg_cmd_env(db_session, language_es, language_en, word_category, grammar_rule)
    result = write_table_exercise(
        db_session, env["correr"], env["neg_rule"],
        blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = (
        db_session.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseTableCell.value)
        .all()
    )
    assert sorted(c.value for c in cells) == ["no corras", "no corráis"]
    tu_cell = next(c for c in cells if c.value == "no corras")
    parts = (
        db_session.query(ExerciseTableCellPart)
        .filter_by(cell_id=tu_cell.id)
        .order_by(ExerciseTableCellPart.part_index)
        .all()
    )
    assert [(p.part_index, p.role, p.value) for p in parts] == [
        (0, "literal", "no"),
        (1, "verb", "corras"),
    ]


def test_write_reflexive_pronoun_rule_is_blocked_not_wrong(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Reflexive pronoun parts are not supported yet: the writer must
    refuse clearly instead of assembling a duplicated/wrong form."""
    import pytest

    from services.exercise_writer import write_table_exercise

    env = _neg_cmd_env(db_session, language_es, language_en, word_category, grammar_rule)
    with pytest.raises(ValueError, match="pronoun parts"):
        write_table_exercise(
            db_session, env["correr"], env["refl_rule"],
            blueprint_index=0, step_id=env["step"].id,
        )


def test_write_reflexive_and_progressive_from_agent_decomposition(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Composite word + cached agent decomposition: reflexive cells are
    [clitic, stem verb]; progressive cells insert the clitic before the
    auxiliary ([clitic, aux, gerund stem]) — separate pieces, no gluing."""
    import uuid as _uuid

    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule
    from models.word_tasks import WordTask
    from services.exercise_writer import write_table_exercise

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    def _rows(rule, labels):
        out = []
        for pos, label in enumerate(labels):
            row = GrammarRuleRow(
                grammar_rule_id=rule.id, label=label, description=None,
                table_no=0, position=pos,
            )
            db_session.add(row)
            out.append(row)
        db_session.commit()
        for row in out:
            db_session.refresh(row)
        return out

    def _cell(pronoun, verb_form, base_word):
        return {"slots": [{"kind": "table", "parts": [
            {"mode": "selection", "role": "pronoun", "index": 0, "value": pronoun},
            {"mode": "transformation", "role": "verb", "index": 1,
             "value": verb_form, "baseWord": base_word},
        ], "value": f"{pronoun} {verb_form}"}], "value": [f"{pronoun} {verb_form}"]}

    present_rule = _rule("Regular present tense endings for -ar, -er, -ir verbs")
    present_rows = _rows(present_rule, ["Yo", "Tú"])
    refl_rule = _rule("Regular reflexive -ar verbs in the present tense")
    _rows(refl_rule, ["Yo", "Tú"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=refl_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "table",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "lavar"}],
                "cells": [[_cell("me", "lavo", "lavar"), _cell("te", "lavas", "lavar")]],
            }},
        }]},
    ))
    estar_rule = _rule("Present conjugation of estar as auxiliary")
    estar_rows = _rows(estar_rule, ["Yo", "Tú"])
    gerund_rule = _rule("Regular formation of the gerundio")
    gerund_row = _rows(gerund_rule, ["levantar"])[0]
    prog_rule = _rule("Present progressive with estar + gerundio")
    _rows(prog_rule, ["Yo", "Tú"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=prog_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "hablar"}],
                "cells": [[
                    {"slots": [
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                             "value": "estoy", "baseWord": "estar"}], "value": "estoy"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "gerund", "index": 0,
                             "value": "hablando", "baseWord": "hablar"}], "value": "hablando"},
                    ], "value": ["estoy", "hablando"]},
                    {"slots": [
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                             "value": "estás", "baseWord": "estar"}], "value": "estás"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "gerund", "index": 0,
                             "value": "hablando", "baseWord": "hablar"}], "value": "hablando"},
                    ], "value": ["estás", "hablando"]},
                ]],
            }},
        }]},
    ))
    db_session.commit()

    levantarse = get_or_create_base_word(db_session, "levantarse", language_es.id, word_category.id)
    levantar = get_or_create_base_word(db_session, "levantar", language_es.id, word_category.id)
    stem_assignment = get_or_create_word_rule_assignment(db_session, levantar.id, present_rule.id)
    get_or_create_word_form(db_session, stem_assignment.id, present_rows[0].id, "levanto")
    get_or_create_word_form(db_session, stem_assignment.id, present_rows[1].id, "levantas")
    gerund_assignment = get_or_create_word_rule_assignment(db_session, levantar.id, gerund_rule.id)
    get_or_create_word_form(db_session, gerund_assignment.id, gerund_row.id, "levantando")
    estar = get_or_create_base_word(db_session, "estar", language_es.id, word_category.id)
    estar_assignment = get_or_create_word_rule_assignment(db_session, estar.id, estar_rule.id)
    get_or_create_word_form(db_session, estar_assignment.id, estar_rows[0].id, "estoy")
    get_or_create_word_form(db_session, estar_assignment.id, estar_rows[1].id, "estás")
    db_session.add(WordTask(
        base_word_id=levantarse.id, trigger="manual_form", depth=1, status="partial",
        details={"lexeme_decomposition": {
            "stem_word": "levantar", "is_composite": True,
            "clitic_by_label": {"Yo": "me", "Tú": "te"},
        }},
    ))
    db_session.commit()
    step = _step(db_session, language_es, language_en, word_category, number=9)

    result = write_table_exercise(
        db_session, levantarse, refl_rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    assert sorted(c.value for c in cells) == ["me levanto", "te levantas"]
    yo_cell = next(c for c in cells if c.value == "me levanto")
    parts = (
        db_session.query(ExerciseTableCellPart)
        .filter_by(cell_id=yo_cell.id)
        .order_by(ExerciseTableCellPart.part_index)
        .all()
    )
    assert [(p.role, p.value) for p in parts] == [("pronoun", "me"), ("verb", "levanto")]
    assert parts[1].base_word_id == levantar.id

    result2 = write_table_exercise(
        db_session, levantarse, prog_rule, blueprint_index=0, step_id=step.id,
    )
    assert result2["created"] is True
    exercise2 = db_session.get(Exercise, _uuid.UUID(result2["exercise_id"]))
    cells2 = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise2.id).all()
    assert sorted(c.value for c in cells2) == ["me estoy levantando", "te estás levantando"]
