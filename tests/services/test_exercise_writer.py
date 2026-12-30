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
                                 "value": "he", "baseWord": "haber", "sourceRuleId": str(aux_rule.id)}], "value": "he"},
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


def test_exercise_preview_list_and_detail_order_parts(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Step-5 preview: list rows are cheap summaries ordered by rule name;
    detail carries ordered rows x cells x parts (compound exercise)."""
    import uuid as _uuid

    from services.exercise_writer import (
        get_word_exercise_detail,
        list_word_exercises,
        write_table_exercise,
    )

    env = _compound_env(db_session, language_es, language_en, word_category, grammar_rule)
    result = write_table_exercise(
        db_session, env["correr"], env["compound_rule"],
        blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True

    listing = list_word_exercises(db_session, env["correr"])
    assert listing["word_text"] == "correr"
    assert len(listing["exercises"]) == 1
    item = listing["exercises"][0]
    assert item["exercise_id"] == result["exercise_id"]
    assert item["rule_name"] == env["compound_rule"].name
    assert item["kind"] == "wordTransformation"
    assert item["status"] == "draft"
    assert item["cell_count"] == 2
    assert "rows" not in item

    # No exercises for the auxiliary word itself (column axis is correr).
    assert list_word_exercises(db_session, env["haber"])["exercises"] == []

    detail = get_word_exercise_detail(
        db_session, env["correr"], _uuid.UUID(result["exercise_id"])
    )
    assert [r["label"] for r in detail["rows"]] == ["Yo", "Tú"]
    assert detail["columns"][0]["base_word_text"] == "correr"
    yo = detail["rows"][0]["cells"][0]
    assert yo["value"] == "he corrido"
    assert [(p["part_index"], p["role"], p["value"]) for p in yo["parts"]] == [
        (0, "verb", "he"), (1, "participle", "corrido"),
    ]
    assert yo["parts"][0]["base_word_text"] == "haber"
    assert yo["parts"][1]["base_word_text"] == "correr"
    assert yo["parts"][1]["word_form_id"] == str(env["participle_form"].id)

    with pytest.raises(LookupError):
        get_word_exercise_detail(
            db_session, env["haber"], _uuid.UUID(result["exercise_id"])
        )


def test_write_composite_label_variants_usted_and_gendered_pairs(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Live levantarse failures: (1) reflexive-present rule rows are
    'nosotros/nosotras'/'vosotros/vosotras' while the stem rule rows are
    'nosotros'/'vosotros' — find_stem_form must match segment-wise;
    (2) negative-usted rows are standalone 'Usted'/'Ustedes' while the
    cached decomposition keys the clitic under 'él/ella'/'ellos' —
    clitic_for_label must resolve the formal group."""
    import uuid as _uuid

    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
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
        from models.grammar_rule_rows import GrammarRuleRow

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

    # Stem present rule: short labels. Reflexive rule: gendered-pair labels.
    present_rule = _rule("Regular present tense endings for -ar, -er, -ir verbs")
    present_rows = _rows(present_rule, ["nosotros", "vosotros"])
    refl_rule = _rule("Regular reflexive -ar verbs in the present tense")
    _rows(refl_rule, ["nosotros/nosotras", "vosotros/vosotras"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=refl_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "table",
            "example": {"table": {
                "rows": [{"label": "nosotros/nosotras"}, {"label": "vosotros/vosotras"}],
                "columns": [{"label": "levantar"}],
                "cells": [[
                    _cell("nos", "levantamos", "levantar"),
                    _cell("os", "levantáis", "levantar"),
                ]],
            }},
        }]},
    ))
    # Stem present-subjunctive rule: long labels. Negative-usted rule:
    # standalone Usted/Ustedes rows.
    subj_rule = _rule("Regular formation of the present subjunctive")
    subj_rows = _rows(subj_rule, ["Él/Ella/Usted", "Ellos"])
    neg_rule = _rule("Negative usted and ustedes commands")
    _rows(neg_rule, ["Usted", "Ustedes"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=neg_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "table",
            "example": {"table": {
                "rows": [{"label": "Usted"}, {"label": "Ustedes"}],
                "columns": [{"label": "levantar"}],
                "cells": [[{"slots": [{"kind": "table", "value": "no se levante"}],
                             "value": ["no se levante"]}]],
            }},
        }]},
    ))
    db_session.commit()

    levantarse = get_or_create_base_word(db_session, "levantarse", language_es.id, word_category.id)
    levantar = get_or_create_base_word(db_session, "levantar", language_es.id, word_category.id)
    a1 = get_or_create_word_rule_assignment(db_session, levantar.id, present_rule.id)
    get_or_create_word_form(db_session, a1.id, present_rows[0].id, "levantamos")
    get_or_create_word_form(db_session, a1.id, present_rows[1].id, "levantáis")
    a2 = get_or_create_word_rule_assignment(db_session, levantar.id, subj_rule.id)
    get_or_create_word_form(db_session, a2.id, subj_rows[0].id, "levante")
    get_or_create_word_form(db_session, a2.id, subj_rows[1].id, "levanten")
    db_session.add(WordTask(
        base_word_id=levantarse.id, trigger="manual_form", depth=1, status="partial",
        details={"lexeme_decomposition": {
            "stem_word": "levantar", "is_composite": True,
            # Old-style keys as persisted before segment canonicalization.
            "clitic_by_label": {"nosotros": "nos", "vosotros": "os", "él/ella": "se", "ellos": "se"},
        }},
    ))
    db_session.commit()
    step = _step(db_session, language_es, language_en, word_category, number=11)

    r1 = write_table_exercise(db_session, levantarse, refl_rule, blueprint_index=0, step_id=step.id)
    assert r1["created"] is True, r1
    ex1 = db_session.get(Exercise, _uuid.UUID(r1["exercise_id"]))
    values1 = sorted(
        c.value for c in db_session.query(ExerciseTableCell).filter_by(exercise_id=ex1.id).all()
    )
    assert values1 == ["nos levantamos", "os levantáis"]

    with pytest.raises(ValueError, match="unsupported part role"):
        write_table_exercise(db_session, levantarse, neg_rule, blueprint_index=0, step_id=step.id)


def test_write_template_driven_three_part_mixed_compound(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Template itself carries 3 parts (pronoun selection + auxiliary
    transformation + participle transformation): the writer assembles all
    three from template specs, and the preview detail is marked mixed."""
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
    from services.exercise_writer import (
        get_word_exercise_detail,
        write_table_exercise,
    )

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

    aux_rule = _rule("Future conjugation of haber")
    aux_rows = _rows(aux_rule, ["Yo"])
    participle_rule = _rule("Regular past participle endings -ado and -ido")
    part_rows = _rows(participle_rule, ["levantar"])
    compound_rule = _rule("Formation of the futuro perfecto with haber in the future tense")
    _rows(compound_rule, ["Yo"])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=compound_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}],
                "columns": [{"label": "levantarse"}],
                "cells": [[{"slots": [
                    {"kind": "wordTransformation", "parts": [
                        {"mode": "selection", "role": "pronoun", "index": 0, "value": "me"}],
                     "value": "me"},
                    {"kind": "wordTransformation", "parts": [
                        {"mode": "transformation", "role": "verb", "index": 0,
                         "value": "habré", "baseWord": "haber", "sourceRuleId": str(aux_rule.id)}], "value": "habré"},
                    {"kind": "wordTransformation", "parts": [
                        {"mode": "transformation", "role": "participle", "index": 0,
                         "value": "levantado", "baseWord": "levantar"}], "value": "levantado"},
                ], "value": ["me", "habré", "levantado"]}]],
            }},
        }]},
    ))
    db_session.commit()

    haber = get_or_create_base_word(db_session, "haber", language_es.id, word_category.id)
    aux_assignment = get_or_create_word_rule_assignment(db_session, haber.id, aux_rule.id)
    get_or_create_word_form(db_session, aux_assignment.id, aux_rows[0].id, "habré")
    levantar = get_or_create_base_word(db_session, "levantar", language_es.id, word_category.id)
    part_assignment = get_or_create_word_rule_assignment(db_session, levantar.id, participle_rule.id)
    get_or_create_word_form(db_session, part_assignment.id, part_rows[0].id, "levantado")
    levantarse = get_or_create_base_word(db_session, "levantarse", language_es.id, word_category.id)
    db_session.add(WordTask(
        base_word_id=levantarse.id, trigger="manual_form", depth=1, status="partial",
        details={"lexeme_decomposition": {
            "stem_word": "levantar", "is_composite": True,
            "clitic_by_label": {"yo": "me"},
        }},
    ))
    db_session.commit()
    step = _step(db_session, language_es, language_en, word_category, number=12)

    result = write_table_exercise(
        db_session, levantarse, compound_rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True, result
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cell = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).one()
    assert cell.value == "me habré levantado"
    parts = (
        db_session.query(ExerciseTableCellPart)
        .filter_by(cell_id=cell.id)
        .order_by(ExerciseTableCellPart.part_index)
        .all()
    )
    assert [(p.part_index, p.role, p.mode, p.value) for p in parts] == [
        (0, "pronoun", "selection", "me"),
        (1, "verb", "transformation", "habré"),
        (2, "participle", "transformation", "levantado"),
    ]
    assert parts[1].base_word_id == haber.id

    detail = get_word_exercise_detail(db_session, levantarse, exercise.id)
    assert detail["mixed_label"] == "mixed (selection + transformation + transformation)"

    from services.exercise_writer import list_word_exercises

    listing = list_word_exercises(db_session, levantarse)
    assert listing["exercises"][0]["mixed_label"] == (
        "mixed (selection + transformation + transformation)"
    )


def _combined_per_part_env(
    db_session, language_es, word_category, grammar_rule, *, distinct_frames=False
):
    """levantarse combined per-part sentence blueprint: slot 0
    variantSelection (pronoun, selection), slot 1 sentenceTransformation
    (verb, transformation), one shared both-blanks sentence."""
    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.grammar_rule_rows import GrammarRuleRow
    from models.word_tasks import WordTask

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

    def _cell(pronoun, verb_form):
        return {"slots": [
            {"kind": "variantSelection", "sentenceIndex": 0, "parts": [
                {"mode": "selection", "role": "pronoun", "index": 0, "value": pronoun}],
             "value": pronoun},
            {"kind": "sentenceTransformation",
             "sentenceIndex": 1 if distinct_frames else 0, "parts": [
                 {"mode": "transformation", "role": "verb", "index": 0,
                  "value": verb_form, "baseWord": "levantar"}],
             "value": verb_form},
        ], "value": [pronoun, verb_form]}

    present_rule = _rule("Regular present tense endings for -ar, -er, -ir verbs")
    present_rows = _rows(present_rule, ["Yo", "Nosotros"])
    refl_rule = _rule("Regular reflexive -ar verbs in the present tense, combined")
    _rows(refl_rule, ["Yo", "Nosotros"])
    shared_sentence = [
        {"kind": "word", "text": "Yo"},
        {"kind": "blank", "id": "b0", "partIndex": 0},
        {"kind": "blank", "id": "b1", "partIndex": 1},
        {"kind": "word", "text": "temprano"},
    ]
    sentences = [shared_sentence]
    if distinct_frames:
        sentences.append([
            {"kind": "word", "text": "Yo"},
            {"kind": "blank", "id": "b0", "partIndex": 0},
            {"kind": "word", "text": "tarde"},
        ])
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=refl_rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Nosotros"}],
                "columns": [{"label": "levantarse"}],
                "kinds": ["variantSelection", "sentenceTransformation"],
                "sentences": sentences,
                "cells": [[_cell("me", "levanto")], [_cell("nos", "levantamos")]],
            }},
        }]},
    ))
    db_session.commit()

    levantarse = get_or_create_base_word(db_session, "levantarse", language_es.id, word_category.id)
    levantar = get_or_create_base_word(db_session, "levantar", language_es.id, word_category.id)
    a1 = get_or_create_word_rule_assignment(db_session, levantar.id, present_rule.id)
    get_or_create_word_form(db_session, a1.id, present_rows[0].id, "levanto")
    get_or_create_word_form(db_session, a1.id, present_rows[1].id, "levantamos")
    db_session.add(WordTask(
        base_word_id=levantarse.id, trigger="manual_form", depth=1, status="partial",
        details={"lexeme_decomposition": {
            "stem_word": "levantar", "is_composite": True,
            "clitic_by_label": {"yo": "me", "nosotros": "nos"},
        }},
    ))
    db_session.commit()
    return levantarse, refl_rule


def test_write_combined_per_part_sentence_blueprint(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 3: combined per-part blueprint (variantSelection pronoun slot +
    sentenceTransformation verb slot, shared both-blanks sentence) writes
    per-part source_kinds, pronoun options only on the selection part,
    and one sentence with both blanks per cell."""
    import uuid as _uuid

    from models.exercise_cell_part_options import ExerciseCellPartOption
    from models.exercise_table_cell_blanks import ExerciseTableCellBlank
    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    levantarse, refl_rule = _combined_per_part_env(
        db_session, language_es, word_category, grammar_rule
    )
    step = _step(db_session, language_es, language_en, word_category, number=13)

    result = write_table_exercise(
        db_session, levantarse, refl_rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True, result
    assert result["sentences_created"] == 2
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = (
        db_session.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseTableCell.id)
        .all()
    )
    assert sorted(c.value for c in cells) == ["me levanto", "nos levantamos"]
    for cell in cells:
        parts = (
            db_session.query(ExerciseTableCellPart)
            .filter_by(cell_id=cell.id)
            .order_by(ExerciseTableCellPart.part_index)
            .all()
        )
        assert [(p.role, p.mode, p.source_kind) for p in parts] == [
            ("pronoun", "selection", "variantSelection"),
            ("verb", "transformation", "sentenceTransformation"),
        ]
        pronoun_options = [
            o.text
            for o in db_session.query(ExerciseCellPartOption)
            .filter_by(cell_part_id=parts[0].id)
            .order_by(ExerciseCellPartOption.position)
            .all()
        ]
        assert set(pronoun_options) == {"me", "nos"}
        assert db_session.query(ExerciseCellPartOption).filter_by(
            cell_part_id=parts[1].id
        ).count() == 0
        blanks = (
            db_session.query(ExerciseTableCellBlank)
            .filter_by(cell_id=cell.id)
            .order_by(ExerciseTableCellBlank.part_index)
            .all()
        )
        assert [b.part_index for b in blanks] == [0, 1]


def test_write_combined_distinct_slot_sentences_raises(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 3 guard: per-slot distinct sentence frames are unsupported
    (one sentence per cell) — explicit error, never slot 0 silently."""
    import pytest

    from services.exercise_writer import write_table_exercise

    levantarse, refl_rule = _combined_per_part_env(
        db_session, language_es, word_category, grammar_rule, distinct_frames=True
    )
    step = _step(db_session, language_es, language_en, word_category, number=14)

    with pytest.raises(ValueError, match="distinct per-slot sentences"):
        write_table_exercise(
            db_session, levantarse, refl_rule, blueprint_index=0, step_id=step.id,
        )
    db_session.rollback()


def test_multiword_part_templates_dedupes_whole_form_combined_slots(
    db_session, language_es, word_category, grammar_rule
):
    """Gap 3: whole-form combined slots repeat all parts per slot; the
    template derivation keeps only the scalar kind's slot (2 parts, not
    4), each part carrying that slot's kind as source_kind."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from services.word_paradigm_ensure import multiword_part_templates

    rule = GrammarRule(
        name="Combined whole-form (phase4 test)", description="combined",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}],
                "columns": [{"label": "levantarse"}],
                "kinds": ["sentenceTransformation", "variantSelection"],
                "cells": [[{"slots": [
                    {"kind": "sentenceTransformation", "parts": [
                        {"mode": "selection", "role": "pronoun", "index": 0, "value": "me"},
                        {"mode": "transformation", "role": "verb", "index": 1,
                         "value": "levanto", "baseWord": "levantar"}],
                     "value": "me levanto"},
                    {"kind": "variantSelection", "parts": [
                        {"mode": "selection", "role": "pronoun", "index": 0, "value": "me"},
                        {"mode": "selection", "role": "verb", "index": 1,
                         "value": "levanto", "baseWord": "levantar"}],
                     "value": "me levanto"},
                ], "value": ["me levanto", "me levanto"]}]],
            }},
        }]},
    ))
    db_session.commit()

    templates = multiword_part_templates(db_session, rule.id)
    assert [(t["role"], t["mode"], t["source_kind"]) for t in templates] == [
        ("pronoun", "selection", "sentenceTransformation"),
        ("verb", "transformation", "sentenceTransformation"),
    ]


def test_write_noun_example_row_word_transformation_single_target(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 4: noun-plural blueprint rows are example lexemes (mesa/libro);
    writing for mesa keeps only mesa's row (single-target-cell) instead
    of raising incomplete-paradigm for the libro row."""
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
    from services.exercise_writer import write_table_exercise

    rule = GrammarRule(
        name="Formation of Noun Plurals (phase4 test)", description="plurals",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for pos, label in enumerate(["mesa", "libro"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=pos,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    for row in rows:
        db_session.refresh(row)

    def _cell(value, base_word):
        return {"slots": [{"kind": "wordTransformation", "parts": [
            {"mode": "transformation", "role": "form", "index": 0,
             "value": value, "baseWord": base_word}], "value": value}],
            "value": [value]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation",
            "example": {"table": {
                "rows": [{"label": "mesa"}, {"label": "libro"}],
                "columns": [{"label": "plural"}],
                "cells": [[_cell("mesas", "mesa")], [_cell("libros", "libro")]],
            }},
        }]},
    ))
    db_session.commit()

    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    get_or_create_base_word(db_session, "libro", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, mesa.id, rule.id)
    get_or_create_word_form(db_session, assignment.id, rows[0].id, "mesas")
    # Deliberately no form at the libro row: the old writer skipped mesa
    # entirely with "incomplete paradigm ... rows ['libro']".
    step = _step(db_session, language_es, language_en, word_category, number=15)

    result = write_table_exercise(
        db_session, mesa, rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True, result
    assert result["cells"] == 1
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    assert [c.value for c in cells] == ["mesas"]
    parts = (
        db_session.query(ExerciseTableCellPart)
        .filter_by(cell_id=cells[0].id)
        .all()
    )
    assert [(p.part_index, p.mode, p.value) for p in parts] == [
        (0, "transformation", "mesas")
    ]


def test_write_noun_example_row_target_absent_from_blueprint(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 4 live mesa shape: blueprint rows are example lexemes
    (libro/papel/...) and the target word (mesa) is NOT among them; its
    only form under the rule sits at the first example row. The writer
    keeps just that row (single-target-cell) instead of skipping."""
    import uuid as _uuid

    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule
    from services.exercise_writer import write_table_exercise

    rule = GrammarRule(
        name="Formation of Noun Plurals live-shape (phase4 test)", description="plurals",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for pos, label in enumerate(["libro", "papel"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=pos,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    for row in rows:
        db_session.refresh(row)

    def _cell(value, base_word):
        return {"slots": [{"kind": "wordTransformation", "parts": [
            {"mode": "transformation", "role": "form", "index": 0,
             "value": value, "baseWord": base_word}], "value": value}],
            "value": [value]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation",
            "example": {"table": {
                "rows": [{"label": "libro"}, {"label": "papel"}],
                "columns": [{"label": "Plural"}],
                "baseWords": ["libro", "papel"],
                "cells": [[_cell("libros", "libro")], [_cell("papeles", "papel")]],
            }},
        }]},
    ))
    db_session.commit()

    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, mesa.id, rule.id)
    get_or_create_word_form(db_session, assignment.id, rows[0].id, "mesas")
    step = _step(db_session, language_es, language_en, word_category, number=16)

    result = write_table_exercise(
        db_session, mesa, rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True, result
    assert result["cells"] == 1
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    assert [c.value for c in cells] == ["mesas"]
    # Row axis is label-based ('mesa'), not the 'libro' GrammarRuleRow the
    # form happens to be stored at — preview must not label it 'libro'.
    from services.exercise_writer import get_word_exercise_detail

    detail = get_word_exercise_detail(db_session, mesa, exercise.id)
    assert [r["label"] for r in detail["rows"]] == ["mesa"]


def test_fallback_sentence_segments_inserts_missing_targets_in_part_order():
    """Gap (deterministic fallback): blueprint frames authored for a
    non-composite example have fewer blanks than this word's parts
    (pronoun inserted before the auxiliary). Missing targets slot in
    adjacent to the blanks in part order instead of erroring."""
    import pytest

    from services.exercise_writer import _fallback_sentence_segments

    def _t(part_index, text, role=None, base_word=None):
        return {"part_index": part_index, "text": text, "role": role,
                "base_word": base_word, "base_word_id": None, "word_form_id": None}

    # Missing before: pronoun (0) inserted before blank 1 (auxiliary).
    segments = _fallback_sentence_segments(
        [
            {"kind": "blank", "id": "b1", "partIndex": 1},
            {"kind": "blank", "id": "b2", "partIndex": 2},
            {"kind": "word", "text": "mucho"},
        ],
        [_t(0, "me", role="pronoun"), _t(1, "he"), _t(2, "levantado")],
    )
    assert [(s["text"], s["part_index"]) for s in segments] == [
        ("me", 0), ("he", 1), ("levantado", 2), ("mucho", -1),
    ]
    assert segments[0]["category_slug"] == "pronoun"

    # Missing after: trailing part emitted right after the last blank,
    # before following frame words.
    segments = _fallback_sentence_segments(
        [
            {"kind": "blank", "id": "b0", "partIndex": 0},
            {"kind": "blank", "id": "b1", "partIndex": 1},
            {"kind": "word", "text": "ayer"},
        ],
        [_t(0, "he"), _t(1, "levantado"), _t(2, "temprano")],
    )
    assert [(s["text"], s["part_index"]) for s in segments] == [
        ("he", 0), ("levantado", 1), ("temprano", 2), ("ayer", -1),
    ]

    # Excess/duplicate blanks still error explicitly.
    with pytest.raises(ValueError, match="blank"):
        _fallback_sentence_segments(
            [{"kind": "blank", "partIndex": 0}, {"kind": "blank", "partIndex": 0}],
            [_t(0, "he"), _t(1, "levantado")],
        )
    with pytest.raises(ValueError, match="blank"):
        _fallback_sentence_segments(
            [{"kind": "blank", "partIndex": 0}, {"kind": "blank", "partIndex": 1},
             {"kind": "blank", "partIndex": 2}],
            [_t(0, "he"), _t(1, "levantado")],
        )


def test_write_sentence_example_row_filter_keeps_original_blueprint_row(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 1 (sentence path): example-row blueprint (frame nouns agua/libro,
    target mesa absent, form only at the agua row) writes one cell using
    THAT row's blueprint sentence frame, labelled with the target word."""
    import uuid as _uuid

    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule
    from services.exercise_writer import get_word_exercise_detail, write_table_exercise

    rule = GrammarRule(
        name="Frame noun sentence (phase4 test)", description="frame nouns",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for pos, label in enumerate(["agua", "libro"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=pos,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    for row in rows:
        db_session.refresh(row)

    def _cell(word_text):
        return {"slots": [{"kind": "sentenceTransformation", "value": word_text,
                            "sentence": [
                                {"kind": "blank", "id": "b0", "partIndex": 0},
                                {"kind": "word", "text": "grande"}]}],
                "value": [word_text]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceTransformation",
            "example": {"table": {
                "rows": [{"label": "agua"}, {"label": "libro"}],
                "columns": [{"label": "mesa"}],
                "cells": [[_cell("mesa")], [_cell("libro")]],
            }},
        }]},
    ))
    db_session.commit()

    get_or_create_base_word(db_session, "agua", language_es.id, word_category.id)
    get_or_create_base_word(db_session, "libro", language_es.id, word_category.id)
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, mesa.id, rule.id)
    get_or_create_word_form(db_session, assignment.id, rows[0].id, "mesa")
    step = _step(db_session, language_es, language_en, word_category, number=17)

    result = write_table_exercise(
        db_session, mesa, rule, blueprint_index=0, step_id=step.id,
    )
    assert result["created"] is True, result
    assert result["cells"] == 1
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cells = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id).all()
    assert [c.value for c in cells] == ["mesa"]
    detail = get_word_exercise_detail(db_session, mesa, exercise.id)
    assert [r["label"] for r in detail["rows"]] == ["mesa"]
    assert detail["rows"][0]["cells"][0]["sentence"] == "mesa grande"


def test_write_reuses_identical_exercise_after_hash_drift(
    db_session, grammar_rule, table_env
):
    """Dedupe: if an existing draft's content_hash no longer matches
    (historical hash drift), the writer reuses the semantically identical
    exercise instead of duplicating it."""
    import uuid as _uuid

    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    first = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    assert first["created"] is True, first
    exercise = db_session.get(Exercise, _uuid.UUID(first["exercise_id"]))
    exercise.content_hash = "drifted-hash-from-older-code"
    db_session.commit()

    second = write_table_exercise(
        db_session, table_env["word"], grammar_rule,
        blueprint_index=0, step_id=table_env["step"].id,
    )
    assert second["created"] is False
    assert second["exercise_id"] == first["exercise_id"]
    assert db_session.query(Exercise).filter_by(
        grammar_rule_id=grammar_rule.id, scenario_step_id=table_env["step"].id
    ).count() == 1


def test_find_identical_skips_other_words_exercises(
    db_session, grammar_rule, table_env, language_es, word_category
):
    """Step E latency (Session 18 finding 3, applied): the identical-
    exercise second-chance scan must not compute a full DB signature for
    every exercise in the (rule, kind, step) bucket. A signature's column
    key is always this word, so other words' exercises can never match;
    pre-filtering candidates by their word axis is semantically identical
    but avoids the O(bucket) signature scan on every new exercise."""
    import uuid as _uuid

    from sqlalchemy import event

    from crud.table_data import get_or_create_base_word
    from models.exercise_axes import ExerciseAxis
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from services.exercise_writer import (
        _find_identical_table_exercise,
        _resolved_table_signature,
    )

    word = table_env["word"]
    row = table_env["rows"][0]
    step_id = table_env["step"].id

    def _exercise_for(owner, value, marker):
        ex = Exercise(
            grammar_rule_id=grammar_rule.id, kind="table", title="t",
            scenario_step_id=step_id, position=0,
            content_hash=f"hash-{marker}",
        )
        db_session.add(ex)
        db_session.flush()
        row_axis = ExerciseAxis(
            exercise_id=ex.id, side="row", position=0,
            grammar_rule_row_id=row.id,
        )
        col_axis = ExerciseAxis(
            exercise_id=ex.id, side="column", position=0,
            base_word_id=owner.id,
        )
        db_session.add_all([row_axis, col_axis])
        db_session.flush()
        db_session.add(ExerciseTableCell(
            exercise_id=ex.id, row_axis_id=row_axis.id,
            column_axis_id=col_axis.id, value=value,
        ))
        db_session.flush()
        return ex

    # 25 exercises for other words in the same bucket: never a match for
    # `word` (different column word id), identical cell value or not.
    for i in range(25):
        other = get_or_create_base_word(
            db_session, f"other{i}", language_es.id, word_category.id
        )
        _exercise_for(other, "mesaré", f"other-{i}")
    db_session.commit()

    signature = _resolved_table_signature(
        word, [(("row", str(row.id)), "mesaré", [])]
    )

    statements = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(db_session.bind, "before_cursor_execute", _count)
    try:
        found = _find_identical_table_exercise(
            db_session, grammar_rule.id, "table", step_id, signature
        )
    finally:
        event.remove(db_session.bind, "before_cursor_execute", _count)
    assert found is None
    # Pre-fix this computed 25 signatures (100+ statements); the
    # word-axis pre-filter leaves only the candidate query.
    assert len(statements) < 15, statements

    # Semantics preserved: an identical exercise for the same word is found.
    mine = _exercise_for(word, "mesaré", "mine")
    db_session.commit()
    found = _find_identical_table_exercise(
        db_session, grammar_rule.id, "table", step_id, signature
    )
    assert found is not None and found.id == mine.id


def test_write_flat_quantifiers_variant_selection_explicit_error(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 1 live shape: legacy flat-cell variantSelection (quantifiers):
    rows are frame nouns, target mesa has a form at one row only. The
    writer declines explicitly (no distractor rows) instead of the old
    misleading 'incomplete paradigm' error or a choice-less exercise."""
    import pytest

    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule
    from services.exercise_writer import write_table_exercise

    rule = GrammarRule(
        name="Quantifiers mucho, poco (phase4 test)", description="quantifiers",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for pos, label in enumerate(["agua", "libros"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=pos,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    for row in rows:
        db_session.refresh(row)

    def _flat(row_id, value, noun):
        return {"rowId": row_id, "value": value, "columnId": "c1",
                "sentence": [{"kind": "blank", "id": f"b-{row_id}"},
                             {"kind": "word", "text": noun}],
                "baseWordIndex": 0}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "variantSelection",
            "example": {"table": {
                "rows": [{"id": "r1", "label": "agua", "translation": "water"},
                         {"id": "r2", "label": "libros", "translation": "books"}],
                "columns": [{"id": "c1", "label": "mucho", "translation": "a lot of"}],
                "baseWords": ["mucho"],
                "cells": [_flat("r1", "mucha", "agua"), _flat("r2", "muchos", "libros")],
            }},
        }]},
    ))
    db_session.commit()

    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, mesa.id, rule.id)
    get_or_create_word_form(db_session, assignment.id, rows[0].id, "mesa")
    step = _step(db_session, language_es, language_en, word_category, number=18)

    with pytest.raises(ValueError, match="single target row"):
        write_table_exercise(
            db_session, mesa, rule, blueprint_index=0, step_id=step.id,
        )
    db_session.rollback()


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
                "cells": [[{"slots": [{"kind": "table", "parts": [
                    {"index": 0, "role": "literal", "mode": None, "value": "no"},
                    {"index": 1, "role": "verb", "mode": "transformation", "value": "corras",
                     "baseWord": "correr", "sourceRuleId": str(subj_rule.id)},
                ], "value": "no corras"}],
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


def test_write_negative_command_uses_explicit_source_rule_and_literal_parts(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """A negative construction assembles only from explicit blueprint parts."""
    import uuid as _uuid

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
    assert sorted(
        cell.value for cell in db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id)
    ) == ["no corras", "no corráis"]


def test_write_negative_command_resolves_example_lexeme_part_to_target_word(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """A verb part whose baseWord is the blueprint's example lexeme (not
    the target word) resolves the target word's own form under the
    part's explicit source rule — never the example word's form."""
    import json as _json
    import uuid as _uuid

    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from services.exercise_writer import write_table_exercise

    env = _neg_cmd_env(db_session, language_es, language_en, word_category, grammar_rule)
    template_row = (
        db_session.query(GrammarRuleExerciseTemplate)
        .filter_by(grammar_rule_id=env["neg_rule"].id)
        .one()
    )
    template = _json.loads(_json.dumps(template_row.template))
    parts = template["exercise_blueprints"][0]["example"]["table"]["cells"][0][0]["slots"][0]["parts"]
    parts[1]["baseWord"] = "hablar"  # example lexeme, not the target word
    template_row.template = template
    db_session.commit()

    result = write_table_exercise(
        db_session, env["correr"], env["neg_rule"],
        blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    assert sorted(
        cell.value for cell in db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id)
    ) == ["no corras", "no corráis"]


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
                            {"mode": "selection", "role": "pronoun", "index": 0,
                             "value": "me"}], "value": "me"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                                 "value": "estoy", "baseWord": "estar", "sourceRuleId": str(estar_rule.id)}], "value": "estoy"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "gerund", "index": 0,
                             "value": "hablando", "baseWord": "hablar"}], "value": "hablando"},
                    ], "value": ["me", "estoy", "hablando"]},
                    {"slots": [
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "selection", "role": "pronoun", "index": 0,
                             "value": "te"}], "value": "te"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                                 "value": "estás", "baseWord": "estar", "sourceRuleId": str(estar_rule.id)}], "value": "estás"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "gerund", "index": 0,
                             "value": "hablando", "baseWord": "hablar"}], "value": "hablando"},
                    ], "value": ["te", "estás", "hablando"]},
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


def _hablar_env(db_session, language_es, language_en, word_category, grammar_rule, *, number=20):
    """hablar with Yo/Tú present forms + a present-tense rule."""
    from crud.table_data import (
        get_or_create_base_word,
        get_or_create_word_form,
        get_or_create_word_rule_assignment,
    )
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rule_rows import GrammarRuleRow
    from models.grammar_rules import GrammarRule

    rule = GrammarRule(
        name="Present tense endings (phase4 test)", description="present",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    rows = []
    for pos, label in enumerate(["Yo", "Tú"]):
        row = GrammarRuleRow(
            grammar_rule_id=rule.id, label=label, description=None,
            table_no=0, position=pos,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    word = get_or_create_base_word(db_session, "hablar", language_es.id, word_category.id)
    assignment = get_or_create_word_rule_assignment(db_session, word.id, rule.id)
    forms = [
        get_or_create_word_form(db_session, assignment.id, rows[0].id, "hablo"),
        get_or_create_word_form(db_session, assignment.id, rows[1].id, "hablas"),
    ]
    step = _step(db_session, language_es, language_en, word_category, number=number)
    return {"rule": rule, "rows": rows, "word": word, "forms": forms, "step": step}


def test_write_sentence_transformation_persists_sentences_and_stubs(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4: sentenceTransformation reuses the blueprint sentence frame,
    substitutes the target form into the blank, persists segments/blanks,
    and stub-creates frame words missing from the lexicon (depth=1)."""
    import uuid as _uuid

    from models.base_words import BaseWord
    from models.exercise_table_cell_blanks import ExerciseTableCellBlank
    from models.exercise_table_cell_sentences import ExerciseTableCellSentence
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.sentence_segments import SentenceSegment
    from models.word_tasks import WordTask
    from services.exercise_writer import (
        get_word_exercise_detail,
        write_table_exercise,
    )

    env = _hablar_env(db_session, language_es, language_en, word_category, grammar_rule)

    def _cell(subject, form):
        return {"value": [form], "slots": [{
            "kind": "sentenceTransformation", "value": form, "baseWordIndex": 0,
            "parts": [{"index": 0, "role": "verb", "value": form, "mode": "transformation", "baseWord": "hablar"}],
            "sentence": [
                {"kind": "word", "text": subject},
                {"kind": "blank", "id": "b1", "partIndex": 0},
                {"kind": "word", "text": "hoy."},
            ],
        }]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=env["rule"].id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "hablar"}],
                "baseWords": ["hablar"],
                "kinds": ["sentenceTransformation"],
                "cells": [[_cell("Yo", "hablo")], [_cell("Tú", "hablas")]],
            }},
        }]},
    ))
    db_session.commit()

    result = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True, result
    assert result["sentences_created"] == 2
    assert result["stubs_created"], "frame word 'hoy.' must become a stub"

    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    assert exercise.kind == "sentenceTransformation"
    links = (
        db_session.query(ExerciseTableCellSentence)
        .join(ExerciseTableCell, ExerciseTableCell.id == ExerciseTableCellSentence.cell_id)
        .filter(ExerciseTableCell.exercise_id == exercise.id)
        .all()
    )
    assert len(links) == 2
    blanks = (
        db_session.query(ExerciseTableCellBlank, SentenceSegment)
        .join(SentenceSegment, SentenceSegment.id == ExerciseTableCellBlank.sentence_segment_id)
        .join(ExerciseTableCell, ExerciseTableCell.id == ExerciseTableCellBlank.cell_id)
        .filter(ExerciseTableCell.exercise_id == exercise.id)
        .all()
    )
    assert sorted(seg.text for _b, seg in blanks) == ["hablas", "hablo"]
    hoy = db_session.query(BaseWord).filter_by(text="hoy").one()
    hoy_task = (
        db_session.query(WordTask)
        .filter_by(base_word_id=hoy.id, trigger="sentence_stub")
        .one()
    )
    assert hoy_task.depth == 1 and hoy_task.status == "pending"

    detail = get_word_exercise_detail(db_session, env["word"], exercise.id)
    assert detail["rows"][0]["cells"][0]["sentence"] == "Yo hablo hoy."
    assert detail["mixed_label"] is None


def test_write_variant_selection_options_from_paradigm(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4: variantSelection parts are choices whose options are the
    other rows' forms (distractors), correct included once."""
    import uuid as _uuid

    from models.exercise_cell_part_options import ExerciseCellPartOption
    from models.exercise_table_cell_parts import ExerciseTableCellPart
    from models.exercise_table_cells import ExerciseTableCell
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from services.exercise_writer import write_table_exercise

    env = _hablar_env(db_session, language_es, language_en, word_category, grammar_rule, number=21)

    def _cell(form):
        return {"value": [form], "slots": [{
            "kind": "variantSelection", "value": form, "baseWordIndex": 0,
            "parts": [{"index": 0, "role": "verb", "value": form, "mode": "selection"}],
        }]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=env["rule"].id, version=1,
        template={"exercise_blueprints": [{
            "kind": "variantSelection",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "hablar"}],
                "baseWords": ["hablar"],
                "kinds": ["variantSelection"],
                "cells": [[_cell("hablo")], [_cell("hablas")]],
            }},
        }]},
    ))
    db_session.commit()

    result = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
    )
    assert result["created"] is True, result
    assert result["sentences_created"] == 0
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    cell = db_session.query(ExerciseTableCell).filter_by(exercise_id=exercise.id, value="hablo").one()
    part = db_session.query(ExerciseTableCellPart).filter_by(cell_id=cell.id).one()
    assert part.mode == "selection"
    options = [
        o.text for o in db_session.query(ExerciseCellPartOption)
        .filter_by(cell_part_id=part.id).order_by(ExerciseCellPartOption.position).all()
    ]
    assert set(options) == {"hablo", "hablas"}


def test_write_sentence_gap_choice_with_generator_and_stubs(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4: sentenceGapChoice needs the generative content (blueprint
    items are examples); writer validates target/options, persists
    sentence+segments+item, stub-creates missing frame lemmas."""
    import uuid as _uuid

    import pytest

    from crud.table_data import get_or_create_base_word
    from models.base_words import BaseWord
    from models.exercise_items import ExerciseItem
    from models.exercise_item_options import ExerciseItemOption
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.sentence_segments import SentenceSegment
    from models.sentences import Sentence
    from services.exercise_writer import (
        approve_word_drafts,
        get_word_exercise_detail,
        list_word_exercises,
        write_table_exercise,
    )

    rule = GrammarRule(
        name="Gender gap (phase4 test)", description="gender",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceGapChoice",
            "example": {"items": [{"id": "item-1", "prompt": {"kind": "sentence", "segments": []},
                                   "response": {"kind": "singleChoice", "options": [], "correctOptionId": "a"}}]},
        }]},
    ))
    db_session.commit()
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    step = _step(db_session, language_es, language_en, word_category, number=22)

    with pytest.raises(ValueError, match="requires a sentence generator"):
        write_table_exercise(
            db_session, mesa, rule, blueprint_index=0, step_id=step.id,
        )

    def fake_generator(context):
        assert context["target_text"] == "mesa"
        assert context["variation"]["scenario"]
        return {
            "segments": [
                {"text": "La", "base_word": "el", "category_slug": "article", "is_target": False, "part_index": -1},
                {"text": "mesa", "base_word": "mesa", "category_slug": "noun", "is_target": True, "part_index": 0},
                {"text": "es", "base_word": "ser", "category_slug": "verb", "is_target": False, "part_index": -1},
                {"text": "grande", "base_word": "grande", "category_slug": "adjective", "is_target": False, "part_index": -1},
            ],
            "options": ["mesa", "casa", "libro"],
            "wrong_sentences": [],
        }

    result = write_table_exercise(
        db_session, mesa, rule, blueprint_index=0, step_id=step.id,
        sentence_generator=fake_generator,
    )
    assert result["created"] is True, result
    assert result["sentences_created"] == 1
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    item = db_session.query(ExerciseItem).filter_by(exercise_id=exercise.id).one()
    assert item.prompt_kind == "sentence" and item.response_kind == "singleChoice"
    assert item.correct_option_key == "a"
    target_seg = db_session.get(SentenceSegment, item.target_segment_id)
    assert target_seg.text == "mesa" and target_seg.base_word_id == mesa.id
    sentence = db_session.get(Sentence, item.prompt_sentence_id)
    assert sentence.template == "La mesa es grande"
    # Frame lemmas missing from lexicon became stubs ('el', 'ser', 'grande').
    assert db_session.query(BaseWord).filter_by(text="ser").count() == 1
    options = db_session.query(ExerciseItemOption).filter_by(item_id=item.id).all()
    assert [o.text for o in sorted(options, key=lambda o: o.position)] == ["mesa", "casa", "libro"]

    # Step-5 linkage: listed for mesa via its sentence segments, approvable.
    listing = list_word_exercises(db_session, mesa)
    assert [e["exercise_id"] for e in listing["exercises"]] == [str(exercise.id)]
    detail = get_word_exercise_detail(db_session, mesa, exercise.id)
    assert detail["items"][0]["sentence"] == "La mesa es grande"
    assert detail["items"][0]["target_text"] == "mesa"
    assert detail["items"][0]["options"][0]["is_correct"] is True
    outcome = approve_word_drafts(db_session, mesa.id)
    assert outcome["approved"] == [str(exercise.id)]


def test_eligible_generation_words_counts_item_family_drafts(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Gap 5: picker drafts/approved counts use the full linkage union
    (item-family via sentence segments), not only the column axis — the
    gap-choice draft (no axes) counts once even though mesa is both
    target segment and frame segment of the same sentence."""
    from crud.table_data import get_or_create_base_word
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_tasks import WordTask
    from services.exercise_writer import approve_word_drafts, write_table_exercise
    from services.word_paradigm_ensure import eligible_generation_words

    rule = GrammarRule(
        name="Gender gap counts (phase4 test)", description="gender",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceGapChoice",
            "example": {"items": [{"id": "item-1", "prompt": {"kind": "sentence", "segments": []},
                                   "response": {"kind": "singleChoice", "options": [], "correctOptionId": "a"}}]},
        }]},
    ))
    db_session.commit()
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    step = _step(db_session, language_es, language_en, word_category, number=23)

    def fake_generator(context):
        return {
            "segments": [
                {"text": "La", "base_word": "el", "category_slug": "article", "is_target": False, "part_index": -1},
                {"text": "mesa", "base_word": "mesa", "category_slug": "noun", "is_target": True, "part_index": 0},
                {"text": "es", "base_word": "ser", "category_slug": "verb", "is_target": False, "part_index": -1},
            ],
            "options": ["mesa", "casa", "libro"],
            "wrong_sentences": [],
        }

    result = write_table_exercise(
        db_session, mesa, rule, blueprint_index=0, step_id=step.id,
        sentence_generator=fake_generator,
    )
    assert result["created"] is True, result
    db_session.add(WordTask(
        base_word_id=mesa.id, trigger="manual_form", depth=1, status="partial",
        details={"suitability_review": {"chosen": [{
            "grammar_rule_id": str(rule.id), "blueprint_index": 0,
            "step_id": str(step.id), "kind": "sentenceGapChoice",
            "band": "accept", "probability": 0.95,
        }]}},
    ))
    db_session.commit()

    (entry,) = [w for w in eligible_generation_words(db_session) if w["word_text"] == "mesa"]
    assert entry["drafts_count"] == 1
    assert entry["approved_count"] == 0

    approve_word_drafts(db_session, mesa.id)
    (entry,) = [w for w in eligible_generation_words(db_session) if w["word_text"] == "mesa"]
    assert entry["drafts_count"] == 0
    assert entry["approved_count"] == 1


def test_write_correct_error_with_generator(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4: correctError persists the correct sentence plus
    reviewed=False wrong variants differing only at the target segment."""
    import uuid as _uuid

    import pytest

    from models.exercise_items import ExerciseItem
    from models.exercise_item_options import ExerciseItemOption
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.sentence_wrong_variants import SentenceWrongVariant
    from services.exercise_writer import write_table_exercise

    env = _hablar_env(db_session, language_es, language_en, word_category, grammar_rule, number=23)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=env["rule"].id, version=1,
        template={"exercise_blueprints": [{
            "kind": "correctError",
            "example": {"items": [{"id": "item-1", "prompt": {"kind": "sentenceChoice", "options": []},
                                   "response": {"kind": "selectSentence", "correctOptionId": "a"}}]},
        }]},
    ))
    db_session.commit()
    hablar_form = env["forms"][1]  # hablas

    def fake_generator(context):
        return {
            "segments": [
                {"text": "Quiero", "base_word": "querer", "category_slug": "verb", "is_target": False, "part_index": -1},
                {"text": "hablar", "base_word": "hablar", "category_slug": "verb", "is_target": True, "part_index": 0},
                {"text": "mañana", "base_word": "mañana", "category_slug": "adverb", "is_target": False, "part_index": -1},
            ],
            "options": [],
            "wrong_sentences": ["Quiero hablas mañana"],
        }

    result = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=fake_generator,
    )
    assert result["created"] is True, result
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    item = db_session.query(ExerciseItem).filter_by(exercise_id=exercise.id).one()
    assert item.prompt_kind == "sentenceChoice" and item.correct_sentence_id is not None
    variants = db_session.query(SentenceWrongVariant).all()
    assert len(variants) == 1
    assert variants[0].reviewed is False
    assert variants[0].wrong_sentence_text == "Quiero hablas mañana"
    assert variants[0].wrong_word_form_id == hablar_form.id
    options = db_session.query(ExerciseItemOption).filter_by(item_id=item.id).all()
    correct = [o for o in options if o.option_key == item.correct_option_key][0]
    assert correct.sentence_id == item.correct_sentence_id
    wrong_opt = [o for o in options if o.option_key != item.correct_option_key][0]
    assert wrong_opt.wrong_variant_id == variants[0].id

    def bad_generator(context):
        generated = fake_generator(context)
        generated["wrong_sentences"] = ["Quiero hablas siempre"]
        return generated

    with pytest.raises(ValueError, match="differ only in the target"):
        write_table_exercise(
            db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
            sentence_generator=bad_generator,
        )
    db_session.rollback()


def test_write_translation_kinds_deterministic(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4 translations: match pairs, spelling item, and choice with
    distractors are built deterministically from stored translations."""
    import uuid as _uuid

    from crud.table_data import get_or_create_base_word, get_or_create_word_translation
    from models.exercise_items import ExerciseItem
    from models.exercise_pairs import ExercisePair
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from services.exercise_writer import (
        get_word_exercise_detail,
        write_table_exercise,
    )

    step = _step(db_session, language_es, language_en, word_category, number=24)
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    casa = get_or_create_base_word(db_session, "casa", language_es.id, word_category.id)
    libro = get_or_create_base_word(db_session, "libro", language_es.id, word_category.id)
    get_or_create_word_translation(db_session, mesa.id, language_en.id, "table")
    get_or_create_word_translation(db_session, casa.id, language_en.id, "house")
    get_or_create_word_translation(db_session, libro.id, language_en.id, "book")
    from models.grammar_rules import GrammarRule

    rule = GrammarRule(
        name="Gender translations (phase4 test)", description="gender",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [
            {"kind": "translationMatch", "example": {"pairs": []}},
            {"kind": "translationSpelling", "example": {"items": []}},
            {"kind": "translationChoice", "example": {"items": []}},
        ]},
    ))
    db_session.commit()

    r_match = write_table_exercise(db_session, mesa, rule, blueprint_index=0, step_id=step.id)
    assert r_match["created"] is True, r_match
    ex_match = db_session.get(Exercise, _uuid.UUID(r_match["exercise_id"]))
    pair = db_session.query(ExercisePair).filter_by(exercise_id=ex_match.id).one()
    assert (pair.word_snapshot, pair.translation_snapshot) == ("mesa", "table")

    r_spell = write_table_exercise(db_session, mesa, rule, blueprint_index=1, step_id=step.id)
    assert r_spell["created"] is True, r_spell
    ex_spell = db_session.get(Exercise, _uuid.UUID(r_spell["exercise_id"]))
    item = db_session.query(ExerciseItem).filter_by(exercise_id=ex_spell.id).one()
    assert (item.prompt_text, item.answer_text, item.response_kind) == ("table", "mesa", "letterTiles")

    r_choice = write_table_exercise(db_session, mesa, rule, blueprint_index=2, step_id=step.id)
    assert r_choice["created"] is True, r_choice
    ex_choice = db_session.get(Exercise, _uuid.UUID(r_choice["exercise_id"]))
    detail = get_word_exercise_detail(db_session, mesa, ex_choice.id)
    texts = [o["text"] for o in detail["items"][0]["options"]]
    assert set(texts) == {"mesa", "casa", "libro"}
    assert [o["text"] for o in detail["items"][0]["options"] if o["is_correct"]] == ["mesa"]


def test_process_sentence_stubs_batch_with_fake_runner(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Phase 4 stub batch: most-referenced pending sentence_stub tasks
    first; a failing word rolls back and stays queued, batch continues."""
    from crud.word_tasks import transition_task
    from models.sentence_segments import SentenceSegment
    from models.sentences import Sentence
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word
    from services.stub_processing import process_sentence_stubs

    popular, created1 = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="popular",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    quiet, created2 = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="quiet",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    assert created1 and created2
    db_session.commit()
    task_p = db_session.query(WordTask).filter_by(base_word_id=popular.id).one()
    task_q = db_session.query(WordTask).filter_by(base_word_id=quiet.id).one()
    # Give 'popular' a segment reference so it sorts first in the queue.
    sent = Sentence(
        template="popular", language_id=language_es.id,
        word_category_id=word_category.id, grammar_rule_id=grammar_rule.id, row_position=0,
    )
    db_session.add(sent)
    db_session.flush()
    db_session.add(SentenceSegment(sentence_id=sent.id, position=0, text="popular", base_word_id=popular.id))
    db_session.commit()

    def fake_runner(db, task, word):
        if word.text == "quiet":
            transition_task(db, task, "running")
            raise RuntimeError("boom")
        transition_task(db, task, "running")
        transition_task(db, task, "done")
        return {"status": "done"}

    summary = process_sentence_stubs(db_session, limit=20, runner=fake_runner)
    assert summary["processed"] == 2
    assert summary["succeeded"] == 1 and summary["failed"] == 1
    assert summary["results"][0]["word_text"] == "popular"  # most-referenced first
    db_session.refresh(task_p)
    db_session.refresh(task_q)
    assert task_p.status == "done"
    assert task_q.status == "pending" and "boom" in (task_q.last_error or "")


def _article_rule(db_session, language_es, article_category, canonical_rule_id, name):
    from models.grammar_rules import GrammarRule

    rule = GrammarRule(
        name=name, description=name, language_id=language_es.id,
        word_category_id=article_category.id, canonical_rule_id=canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    return rule


def test_sentence_stub_light_seed_token_assigns_single_covering_rule(
    db_session, language_es, word_category, grammar_rule
):
    """Gap 1 / §7.2 step 4: `la` (es article seed) missing from the lexicon
    is filed as article — not the suggested noun — assigned to the single
    covering article rule (assignment only, no forms), task stays
    pending/needs_review with suggested_rule_id."""
    from models.word_categories import WordCategory
    from models.word_rule_assignments import WordRuleAssignment
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word

    article = WordCategory(name="Articles", slug="article")
    db_session.add(article)
    db_session.commit()
    db_session.refresh(article)
    rule = _article_rule(
        db_session, language_es, article, grammar_rule.canonical_rule_id,
        "Definite articles (phase4 test)",
    )

    # Surface 'La' in a noun sentence: lemma 'la', suggested category noun.
    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="la", surface="La",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    db_session.commit()
    assert created is True
    assert word.word_category_id == article.id
    assignment = db_session.query(WordRuleAssignment).filter_by(base_word_id=word.id).one()
    assert assignment.grammar_rule_id == rule.id
    task = db_session.query(WordTask).filter_by(base_word_id=word.id).one()
    assert task.status == "pending" and task.trigger == "sentence_stub"
    assert task.suggested_rule_id == rule.id
    assert task.suggested_category_id == article.id
    assert task.details["needs_review"] is True
    assert task.details["light_assignment"] == {
        "category_slug": "article", "rule_id": str(rule.id),
    }


def test_sentence_stub_light_seed_token_multiple_rules_no_assignment(
    db_session, language_es, word_category, grammar_rule
):
    """Gap 1: with several covering rules the deterministic-only sub-path
    assigns nothing (no decider inside the writer transaction), but the
    stub is still filed under the LIGHT seed category."""
    from models.word_categories import WordCategory
    from models.word_rule_assignments import WordRuleAssignment
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word

    article = WordCategory(name="Articles", slug="article")
    db_session.add(article)
    db_session.commit()
    db_session.refresh(article)
    _article_rule(db_session, language_es, article, grammar_rule.canonical_rule_id, "Articles A")
    _article_rule(db_session, language_es, article, grammar_rule.canonical_rule_id, "Articles B")

    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="la",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    db_session.commit()
    assert created is True
    assert word.word_category_id == article.id
    assert db_session.query(WordRuleAssignment).filter_by(base_word_id=word.id).count() == 0
    task = db_session.query(WordTask).filter_by(base_word_id=word.id).one()
    assert task.status == "pending"
    assert task.suggested_rule_id is None
    assert task.details["light_assignment"] == {"category_slug": "article", "rule_id": None}


def test_sentence_stub_non_seed_token_unchanged(
    db_session, language_es, word_category, grammar_rule
):
    """Gap 1 regression: a non-seed open-class token keeps the old bare
    stub behaviour — suggested category stands, no assignment, no
    light_assignment details."""
    from models.word_rule_assignments import WordRuleAssignment
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word

    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="hoy",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    db_session.commit()
    assert created is True
    assert word.word_category_id == word_category.id
    assert db_session.query(WordRuleAssignment).filter_by(base_word_id=word.id).count() == 0
    task = db_session.query(WordTask).filter_by(base_word_id=word.id).one()
    assert task.status == "pending" and task.suggested_rule_id is None
    assert "light_assignment" not in (task.details or {})


def test_sentence_stub_profile_rule_files_infinitive_as_verb(
    db_session, language_es, word_category
):
    """Regression: an unknown infinitive token in a noun-rule sentence is
    filed by the language profile's stub rules (verb), not inherited from
    the suggested (rule) category."""
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word

    verb = WordCategory(name="Verbs", slug="verb")
    db_session.add(verb)
    db_session.commit()
    db_session.refresh(verb)
    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="correr",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    db_session.commit()
    assert created is True
    assert word.word_category_id == verb.id
    task = db_session.query(WordTask).filter_by(base_word_id=word.id).one()
    assert task.suggested_category_id == verb.id
    assert task.details["category_source"] == "profile_rules"


def test_sentence_stub_profile_rule_files_noun_suffix_as_noun(
    db_session, language_es, word_category
):
    """Profile noun-suffix rule wins over the suggested verb category."""
    from models.word_categories import WordCategory
    from services.sentence_persistence import ensure_segment_base_word

    verb = WordCategory(name="Verbs", slug="verb")
    db_session.add(verb)
    db_session.commit()
    db_session.refresh(verb)
    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="información",
        suggested_category_id=verb.id, reason="test sentence",
    )
    db_session.commit()
    assert created is True
    assert word.word_category_id == word_category.id


def test_sentence_stub_lookup_is_case_insensitive(
    db_session, language_es, word_category
):
    """Sentence-initial 'Camino' reuses the existing 'camino' row instead
    of creating a capitalized duplicate stub."""
    from crud.table_data import get_or_create_base_word
    from services.sentence_persistence import ensure_segment_base_word

    existing = get_or_create_base_word(
        db_session, "camino", language_es.id, word_category.id
    )
    db_session.commit()
    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="Camino", surface="Camino",
        suggested_category_id=word_category.id, reason="test sentence",
    )
    assert created is False
    assert word.id == existing.id


def test_sentence_stub_classifier_decides_over_profile_suggestion(
    db_session, language_es, word_category
):
    """Rules only suggest: the wired classifier (Step-2 decider) makes the
    actual category call, receives the profile suggestion, and its report
    is stored on the stub task for the later full run to reuse."""
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from services.sentence_persistence import ensure_segment_base_word

    verb = WordCategory(name="Verbs", slug="verb")
    db_session.add(verb)
    db_session.commit()
    db_session.refresh(verb)
    calls = []

    def fake_classifier(lemma, reason, suggestion):
        calls.append((lemma, suggestion))
        return {
            "primary_slug": "noun", "status": "confident",
            "candidates": [{"slug": "noun", "probability": 0.97}],
            "primary": {"slug": "noun"}, "top_probability": 0.97,
            "margin": 0.8, "language_check": {"status": "target"},
        }

    word, created = ensure_segment_base_word(
        db_session, language_id=language_es.id, lemma="correr",
        suggested_category_id=verb.id, reason="test sentence",
        classifier=fake_classifier,
    )
    db_session.commit()
    assert created is True
    assert calls == [("correr", "verb")]  # profile infinitive suggestion passed in
    assert word.word_category_id == word_category.id  # noun fixture: decider won
    task = db_session.query(WordTask).filter_by(base_word_id=word.id).one()
    assert task.details["category_source"] == "classifier"
    assert task.details["category_suggestion"] == "verb"
    assert task.details["classification"]["primary_slug"] == "noun"


# ---------------------------------------------------------------------------
# Sentence skeleton hash + per-word repetition cap (2026-12-30 handoff)
# ---------------------------------------------------------------------------


def test_skeleton_normalization():
    import hashlib
    from types import SimpleNamespace

    from services.sentence_persistence import (
        skeleton_hash_for_segments,
        skeleton_text_for_segments,
    )

    def seg(text, **kw):
        return {"text": text, **kw}

    ano = [
        seg("El"),
        seg("año", is_target=True, part_index=0),
        seg("es"),
        seg("bueno"),
        seg("hoy."),
    ]
    assert skeleton_text_for_segments(ano) == "el {} es bueno hoy"
    assert skeleton_hash_for_segments(ano) == hashlib.sha256(
        "el {} es bueno hoy".encode()
    ).hexdigest()

    # Gender agreement is real variety: a different frame, a different hash.
    casa = [
        seg("La"),
        seg("casa", is_target=True, part_index=0),
        seg("es"),
        seg("buena"),
        seg("hoy."),
    ]
    assert skeleton_text_for_segments(casa) == "la {} es buena hoy"
    assert skeleton_hash_for_segments(casa) != skeleton_hash_for_segments(ano)

    # Same frame, different target word: intended collision.
    tren = [
        seg("El"),
        seg("tren", is_target=True, part_index=0),
        seg("es"),
        seg("bueno"),
        seg("hoy."),
    ]
    assert skeleton_hash_for_segments(tren) == skeleton_hash_for_segments(ano)

    # part_index-only targets count as targets (writer blank semantics).
    part_only = [
        seg("El"),
        seg("tren", part_index=0),
        seg("es"),
        seg("bueno"),
        seg("hoy."),
    ]
    assert skeleton_text_for_segments(part_only) == "el {} es bueno hoy"

    # Multi-target: every target segment is replaced.
    multi = [
        seg("Yo"),
        seg("he", is_target=True, part_index=0),
        seg("hablado", is_target=True, part_index=1),
        seg("hoy."),
    ]
    assert skeleton_text_for_segments(multi) == "yo {} {} hoy"

    # No-target fallback: whole template, casefolded, trailing .!? stripped.
    plain = [seg("El"), seg("tren"), seg("llega!")]
    assert skeleton_text_for_segments(plain) == "el tren llega"

    # Whitespace collapses; object segments work too.
    objs = [SimpleNamespace(text="  El ", is_target=False, part_index=-1),
            SimpleNamespace(text="tren", is_target=True, part_index=0)]
    assert skeleton_text_for_segments(objs) == "el {}"


def test_persist_sentence_stores_skeleton_hash_both_styles(
    db_session, language_es, language_en, word_category, grammar_rule
):
    import hashlib

    from models.sentences import Sentence
    from services.sentence_persistence import persist_sentence

    env = _hablar_env(db_session, language_es, language_en, word_category, grammar_rule, number=31)
    word, rule = env["word"], env["rule"]

    def _segs(style):
        target = {"text": "hablo", "base_word_id": word.id, "part_index": 0}
        if style == "is_target":
            target["is_target"] = True
        return [
            {"text": "Yo", "base_word": "yo", "is_target": False, "part_index": -1},
            target,
            {"text": "hoy.", "base_word": "hoy", "is_target": False, "part_index": -1},
        ]

    first, _rows, _stubs = persist_sentence(
        db_session, language_id=language_es.id,
        word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
        segments=_segs("is_target"),
    )
    second, _rows, _stubs = persist_sentence(
        db_session, language_id=language_es.id,
        word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
        segments=_segs("part_index"),
    )
    db_session.commit()
    expected = hashlib.sha256("yo {} hoy".encode()).hexdigest()
    assert first.skeleton_hash == expected
    assert second.skeleton_hash == expected
    assert len(first.skeleton_hash) == 64
    assert db_session.query(Sentence).filter(Sentence.skeleton_hash.is_(None)).count() == 0


def _skeleton_gap_env(db_session, language_es, language_en, word_category, grammar_rule, *, word_text, number):
    from crud.table_data import get_or_create_base_word
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule

    rule = GrammarRule(
        name=f"Skeleton gap {number} (test)", description="gap",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceGapChoice",
            "example": {"items": [{"id": "item-1", "prompt": {"kind": "sentence", "segments": []},
                                   "response": {"kind": "singleChoice", "options": [], "correctOptionId": "a"}}]},
        }]},
    ))
    db_session.commit()
    word = get_or_create_base_word(db_session, word_text, language_es.id, word_category.id)
    step = _step(db_session, language_es, language_en, word_category, number=number)
    return {"rule": rule, "word": word, "step": step}


def _seed_skeleton_sentences(db_session, language_es, env, count):
    """Create `count` linked gap-choice sentences with skeleton
    'la {} es grande' for env word, through the writer itself (so the
    sentences carry item target links like production rows). Options
    rotate per call so each call is a distinct exercise."""
    from services.exercise_writer import write_table_exercise

    word, rule = env["word"], env["rule"]
    option_sets = [["mesa", "casa", "libro"], ["casa", "mesa", "libro"], ["libro", "casa", "mesa"]]
    calls = {"n": 0}

    def gen(context):
        options = option_sets[calls["n"] % len(option_sets)]
        calls["n"] += 1
        return {
            "segments": _gap_segments(word.text),
            "options": list(options),
            "wrong_sentences": [],
        }

    for _ in range(count):
        result = write_table_exercise(
            db_session, word, rule, blueprint_index=0, step_id=env["step"].id,
            sentence_generator=gen,
        )
        assert result["created"] is True, result
    db_session.commit()


def _gap_segments(word_text, extra=""):
    segs = [
        {"text": "La", "base_word": "el", "category_slug": "article", "is_target": False, "part_index": -1},
        {"text": word_text, "base_word": word_text, "category_slug": "noun", "is_target": True, "part_index": 0},
        {"text": "es", "base_word": "ser", "category_slug": "verb", "is_target": False, "part_index": -1},
    ]
    if extra:
        segs.append({"text": extra, "base_word": extra, "category_slug": "adverb", "is_target": False, "part_index": -1})
    segs.append({"text": "grande", "base_word": "grande", "category_slug": "adjective", "is_target": False, "part_index": -1})
    return segs


def test_skeleton_cap_retries_with_attempt_context(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """At cap (2 existing same-skeleton sentences for this word): attempt 0
    is re-asked with skeleton_attempt=1; the varied frame succeeds. The
    overused skeleton is passed as an avoid_skeletons hint."""
    import uuid as _uuid

    from models.exercises import Exercise
    from models.sentences import Sentence
    from services.exercise_writer import write_table_exercise

    env = _skeleton_gap_env(
        db_session, language_es, language_en, word_category, grammar_rule,
        word_text="mesa", number=41,
    )
    _seed_skeleton_sentences(db_session, language_es, env, 2)
    assert db_session.query(Sentence).count() == 2

    contexts = []

    def gen(context):
        contexts.append(context)
        extra = "muy" if context.get("skeleton_attempt", 0) > 0 else ""
        return {
            "segments": _gap_segments("mesa", extra),
            "options": ["mesa", "casa", "libro"],
            "wrong_sentences": [],
        }

    result = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=gen,
    )
    assert result["created"] is True, result
    assert [c["skeleton_attempt"] for c in contexts] == [0, 1]
    assert contexts[0]["avoid_skeletons"][0]["skeleton"] == "la {} es grande"
    assert contexts[0]["avoid_skeletons"][0]["count"] == 2
    exercise = db_session.get(Exercise, _uuid.UUID(result["exercise_id"]))
    templates = {s.template for s in db_session.query(Sentence).all()}
    assert "La mesa es muy grande" in templates
    assert templates == {"La mesa es grande", "La mesa es muy grande"}
    assert db_session.query(Exercise).count() == 3  # 2 seeded + 1 varied
    assert exercise is not None


def test_skeleton_cap_exhausted_fails_triple_without_partial_rows(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Generator always returning the capped frame: initial try + 2 retries,
    then the triple lands in errors (reported, not fatal) with no partial
    exercise/item/sentence rows left behind."""
    from models.exercise_items import ExerciseItem
    from models.exercises import Exercise
    from models.sentences import Sentence
    from services.exercise_writer import write_chosen_table_exercises

    env = _skeleton_gap_env(
        db_session, language_es, language_en, word_category, grammar_rule,
        word_text="mesa", number=42,
    )
    _seed_skeleton_sentences(db_session, language_es, env, 2)

    attempts = []

    def gen(context):
        attempts.append(context.get("skeleton_attempt"))
        return {
            "segments": _gap_segments("mesa"),
            "options": ["mesa", "casa", "libro"],
            "wrong_sentences": [],
        }

    report = write_chosen_table_exercises(
        db_session, env["word"],
        [{
            "grammar_rule_id": str(env["rule"].id), "blueprint_index": 0,
            "step_id": str(env["step"].id), "kind": "sentenceGapChoice",
        }],
        sentence_generator=gen,
    )
    assert attempts == [0, 1, 2]
    assert report["created"] == [] and report["reused"] == []
    assert len(report["errors"]) == 1
    assert "skeleton repeat cap" in report["errors"][0]["error"]
    assert "mesa" in report["errors"][0]["error"]
    assert db_session.query(Exercise).count() == 2  # only the seeded exercises
    assert db_session.query(ExerciseItem).count() == 2
    assert db_session.query(Sentence).count() == 2  # only the pre-seeded rows


def test_skeleton_cap_is_per_target_word(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """The same skeleton at cap for mesa does not block casa: the cap is
    scoped per target base word, not global."""
    from models.exercises import Exercise
    from services.exercise_writer import write_table_exercise

    env = _skeleton_gap_env(
        db_session, language_es, language_en, word_category, grammar_rule,
        word_text="mesa", number=43,
    )
    _seed_skeleton_sentences(db_session, language_es, env, 2)

    from crud.table_data import get_or_create_base_word

    casa = get_or_create_base_word(db_session, "casa", language_es.id, word_category.id)
    attempts = []

    def gen(context):
        attempts.append(context.get("skeleton_attempt"))
        return {
            "segments": _gap_segments(context["word_text"]),
            "options": [context["word_text"], "mesa", "libro"],
            "wrong_sentences": [],
        }

    result = write_table_exercise(
        db_session, casa, env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=gen,
    )
    assert result["created"] is True, result
    assert attempts == [0]
    assert db_session.query(Exercise).count() == 3  # 2 seeded for mesa + 1 for casa


def test_sentence_table_skeleton_distinct_and_reuse(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """Table kind: two different skeletons for the same word/rule/step
    produce two distinct exercises; the identical skeleton reuses."""
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.sentences import Sentence
    from services.exercise_writer import write_table_exercise

    env = _hablar_env(db_session, language_es, language_en, word_category, grammar_rule, number=44)

    def _cell(form):
        return {"value": [form], "slots": [{
            "kind": "sentenceTransformation", "value": form, "baseWordIndex": 0,
            "parts": [{"index": 0, "role": "verb", "value": form, "mode": "transformation", "baseWord": "hablar"}],
        }]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=env["rule"].id, version=1,
        template={"exercise_blueprints": [{
            "kind": "sentenceTransformation",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "hablar"}],
                "baseWords": ["hablar"],
                "kinds": ["sentenceTransformation"],
                "cells": [[_cell("hablo")], [_cell("hablas")]],
            }},
        }]},
    ))
    db_session.commit()

    def _gen(marker):
        def gen(context):
            label = context["row_label"]
            return {"segments": [
                {"text": label, "base_word": label.casefold(), "is_target": False, "part_index": -1},
                {"text": context["target_text"], "base_word": "hablar", "is_target": True, "part_index": 0},
                {"text": marker, "base_word": marker.rstrip(".!?"), "is_target": False, "part_index": -1},
            ]}
        return gen

    first = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=_gen("hoy."),
    )
    assert first["created"] is True, first
    assert first["sentences_created"] == 2

    again = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=_gen("hoy."),
    )
    assert again["created"] is False
    assert again["exercise_id"] == first["exercise_id"]
    assert db_session.query(Exercise).count() == 1
    assert db_session.query(Sentence).count() == 2

    varied = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=_gen("ayer."),
    )
    assert varied["created"] is True, varied
    assert varied["exercise_id"] != first["exercise_id"]
    assert db_session.query(Exercise).count() == 2
    templates = {s.template for s in db_session.query(Sentence).all()}
    assert templates == {"Yo hablo hoy.", "Tú hablas hoy.", "Yo hablo ayer.", "Tú hablas ayer."}
    hashes = {s.skeleton_hash for s in db_session.query(Sentence).all()}
    # yo/tú subjects differ per row; hoy vs ayer frames differ per exercise.
    assert len(hashes) == 4


def test_item_exercise_dedupes_across_steps_translation(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """P2: identical item-kind content under a different scenario step
    reuses the existing exercise instead of duplicating it (content
    hashes include the step, so the primary check misses; the
    step-ignoring second-chance check must hit)."""
    from crud.table_data import get_or_create_base_word, get_or_create_word_translation
    from models.exercises import Exercise
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from services.exercise_writer import write_table_exercise

    step1 = _step(db_session, language_es, language_en, word_category, number=51)
    step2 = _step(db_session, language_es, language_en, word_category, number=52)
    mesa = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    get_or_create_word_translation(db_session, mesa.id, language_en.id, "table")
    rule = GrammarRule(
        name="Dedupe translations (test)", description="dedupe",
        language_id=language_es.id, word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=rule.id, version=1,
        template={"exercise_blueprints": [
            {"kind": "translationSpelling", "example": {"items": []}},
            {"kind": "translationMatch", "example": {"pairs": []}},
        ]},
    ))
    db_session.commit()

    first = write_table_exercise(db_session, mesa, rule, blueprint_index=0, step_id=step1.id)
    assert first["created"] is True, first
    second = write_table_exercise(db_session, mesa, rule, blueprint_index=0, step_id=step2.id)
    assert second["created"] is False
    assert second["exercise_id"] == first["exercise_id"]
    assert db_session.query(Exercise).count() == 1

    match1 = write_table_exercise(db_session, mesa, rule, blueprint_index=1, step_id=step1.id)
    assert match1["created"] is True, match1
    match2 = write_table_exercise(db_session, mesa, rule, blueprint_index=1, step_id=step2.id)
    assert match2["created"] is False
    assert match2["exercise_id"] == match1["exercise_id"]
    assert db_session.query(Exercise).count() == 2


def test_item_exercise_dedupes_across_steps_sentence_gap_choice(
    db_session, language_es, language_en, word_category, grammar_rule
):
    """P2 (sentence kinds): same frame+options under another step reuses
    the existing exercise and leaves no duplicate sentence behind."""
    from models.exercises import Exercise
    from models.sentences import Sentence
    from services.exercise_writer import write_table_exercise

    env = _skeleton_gap_env(
        db_session, language_es, language_en, word_category, grammar_rule,
        word_text="mesa", number=53,
    )
    other_step = _step(db_session, language_es, language_en, word_category, number=54)

    def gen(context):
        return {
            "segments": _gap_segments("mesa"),
            "options": ["mesa", "casa", "libro"],
            "wrong_sentences": [],
        }

    first = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=env["step"].id,
        sentence_generator=gen,
    )
    assert first["created"] is True, first
    second = write_table_exercise(
        db_session, env["word"], env["rule"], blueprint_index=0, step_id=other_step.id,
        sentence_generator=gen,
    )
    assert second["created"] is False
    assert second["exercise_id"] == first["exercise_id"]
    assert db_session.query(Exercise).count() == 1
    assert db_session.query(Sentence).count() == 1
