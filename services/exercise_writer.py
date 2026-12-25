"""Phase 3 slice 2: learner-exercise writer, table-kind pilot (plan §6 Step 7/8).

Deterministic assembly from already-ensured paradigm data (slice 1): one
word x rule x blueprint x linked step -> one draft `table` exercise:
row axes from the rule's GrammarRuleRows (blueprint rows resolved by
(table_no, position) when present, else label+order — §11.8 fallback),
a single column axis for the word, cells from its WordForms.

Idempotency (Step 8.3): content_hash over canonical content incl.
scenario_step_id; an existing (rule, kind, content_hash) row is reused.
Completeness is strict for the pilot: every resolved row must have a form
(cells require a value) — incomplete paradigms raise instead of writing
a holey exercise.
"""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.base_words import BaseWord
from models.exercise_axes import ExerciseAxis
from models.exercise_table_cell_parts import ExerciseTableCellPart
from models.exercise_table_cells import ExerciseTableCell
from models.exercises import Exercise
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from services.exercise_content_hash import compute_content_hash
from services.word_paradigm_ensure import (
    AUXILIARY_WORDS,
    _ensure_multiword_prerequisites,
    _find_aux_rule,
    _rule_is_multiword_construction,
    _stem_word_for,
    cached_decomposition,
    clitic_for_label,
    find_form_by_row_label as _find_form_by_row_label,
    find_own_token_form as _find_own_token_form,
    find_present_subjunctive_rule,
    find_stem_form,
    is_negative_command_name,
    multiword_part_templates,
    person_key,
)


def _token_word_and_form(db, word, token):
    """(BaseWord, WordForm|None) for a selection token looked up by text."""
    token_word = (
        db.query(BaseWord)
        .filter_by(text=token, language_id=word.language_id)
        .first()
    )
    if token_word is None:
        return None, None
    form = (
        db.query(WordForm)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(
            WordRuleAssignment.base_word_id == token_word.id,
            WordForm.form == token,
        )
        .first()
    )
    return token_word, form


def _resolve_rows(db: Session, rule_id: uuid.UUID, blueprint: dict) -> list[GrammarRuleRow]:
    entries = ((blueprint.get("example") or {}).get("table") or {}).get("rows") or []
    if not entries:
        raise ValueError("blueprint example.table.rows is empty")
    db_rows = (
        db.query(GrammarRuleRow)
        .filter_by(grammar_rule_id=rule_id)
        .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
        .all()
    )
    by_key = {(r.table_no, r.position): r for r in db_rows}
    used: set[uuid.UUID] = set()
    resolved: list[GrammarRuleRow] = []
    for index, entry in enumerate(entries):
        row = None
        if isinstance(entry, dict) and entry.get("table_no") is not None and entry.get("position") is not None:
            candidate = by_key.get((entry["table_no"], entry["position"]))
            if candidate is not None and candidate.id not in used:
                row = candidate
        if row is None:
            label = entry.get("label") if isinstance(entry, dict) else None
            row = next(
                (r for r in db_rows if r.label == label and r.id not in used), None
            )
        if row is None and index < len(db_rows) and db_rows[index].id not in used:
            row = db_rows[index]  # label+order legacy fallback (§11.8)
        if row is None:
            raise ValueError(f"blueprint row {index} ({entry!r}) has no GrammarRuleRow")
        used.add(row.id)
        resolved.append(row)
    return resolved
    return None


def _write_compound_exercise(db, word, rule, blueprint, *, step_id, template_row) -> dict:
    """Assemble a multiword-cell exercise from ordered single-token parts."""
    kind = blueprint.get("kind")
    templates = multiword_part_templates(db, rule.id)
    if not templates:
        raise ValueError(f"rule {rule.name!r} has no multi-part blueprint template to assemble from")
    # Composite words (agent decomposition cached at ensure time): pronoun
    # parts resolve to clitic tokens, verb parts to stem-lexeme forms.
    decomp = cached_decomposition(db, word)
    stem_word = _stem_word_for(db, word, decomp) if decomp else None
    composite = stem_word is not None
    if any(t.get("role") == "pronoun" for t in templates) and not composite:
        raise ValueError(
            f"rule {rule.name!r} has pronoun parts but no agent decomposition "
            f"is cached for {word.text!r}; run Generate paradigms (step 4) first"
        )
    neg_cmd = is_negative_command_name(rule.name)
    subj_rule = find_present_subjunctive_rule(db) if neg_cmd else None
    rows = _resolve_rows(db, rule.id, blueprint)

    resolved_rows = []
    for row in rows:
        parts = []
        templates_for_row = templates
        if (row.label or "").strip().casefold().endswith(", no"):
            # Negated periphrastic rows: "no voy a abrir" — literal "no" first.
            templates_for_row = [
                {"role": "literal", "mode": None, "base_word": None, "value": "no"}
            ] + templates
        if neg_cmd:
            # Negative commands: literal 'no' + present-subjunctive form.
            # The blueprint's tokenized role=None parts carry no semantics.
            # Composite words insert their clitic part between the two.
            templates_for_row = [
                {"role": "literal", "mode": None, "base_word": None, "value": "no"},
            ]
            if composite:
                templates_for_row.append(
                    {"role": "pronoun", "mode": "selection", "base_word": None}
                )
            templates_for_row.append(
                {"role": "verb", "mode": "transformation",
                 "base_word": (stem_word or word).text}
            )
        elif composite and not any(
            t.get("role") == "pronoun" for t in templates_for_row
        ):
            # Blueprint specs for non-composite examples have no pronoun
            # part; insert the clitic before the finite part (after a
            # leading literal such as negated-row 'no').
            _clitic_spec = {"role": "pronoun", "mode": "selection", "base_word": None}
            if templates_for_row and templates_for_row[0].get("role") == "literal":
                templates_for_row = [templates_for_row[0], _clitic_spec] + templates_for_row[1:]
            else:
                templates_for_row = [_clitic_spec] + templates_for_row
        for part_index, template in enumerate(templates_for_row):
            base_text = (template.get("base_word") or "").lower()
            role = template.get("role")
            if role == "literal":
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": template.get("value") or "",
                    "word_form_id": None, "base_word_id": None,
                    "_form": None, "_word": None,
                })
            elif role == "pronoun":
                token = clitic_for_label(decomp, row.label) if decomp else None
                if not token:
                    raise ValueError(
                        f"missing clitic token for {word.text!r} at row {row.label!r} "
                        "in agent decomposition; run Generate paradigms (step 4) first"
                    )
                token_word, token_form = _token_word_and_form(db, word, token)
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode") or "selection", "value": token,
                    "word_form_id": str(token_form.id) if token_form else None,
                    "base_word_id": str(token_word.id) if token_word else None,
                    "_form": token_form, "_word": token_word,
                })
            elif base_text in AUXILIARY_WORDS and base_text != word.text.lower():
                aux_word = (
                    db.query(BaseWord)
                    .filter(
                        BaseWord.text == base_text,
                        BaseWord.language_id == word.language_id,
                    )
                    .first()
                )
                aux_rule = _find_aux_rule(db, base_text, rule) if aux_word else None
                form = (
                    _find_form_by_row_label(
                        db, aux_word.id, row.label,
                        preferred_rule_id=aux_rule.id if aux_rule else None,
                    )
                    if aux_word else None
                )
                if form is None:
                    raise ValueError(
                        f"missing auxiliary form: {base_text!r} at row {row.label!r}; "
                        "run Generate paradigms (step 4) so prerequisites are ensured"
                    )
                parts.append({
                    "part_index": part_index, "role": role or "verb",
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(aux_word.id),
                    "_form": form, "_word": aux_word,
                })
            elif neg_cmd and role == "verb":
                verb_word = stem_word or word
                form = _find_form_by_row_label(
                    db, verb_word.id, row.label,
                    preferred_rule_id=subj_rule.id if subj_rule else None,
                )
                if form is None:
                    raise ValueError(
                        f"missing present-subjunctive form for {verb_word.text!r} at row "
                        f"{row.label!r}; run Generate paradigms (step 4) first"
                    )
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(verb_word.id),
                    "_form": form, "_word": verb_word,
                })
            elif role == "verb" and composite:
                form = find_stem_form(db, stem_word, rule.name, row.label)
                if form is None:
                    raise ValueError(
                        f"missing stem form for {stem_word.text!r} at row {row.label!r} "
                        f"in rule {rule.name!r}; run Generate paradigms (step 4) first"
                    )
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(stem_word.id),
                    "_form": form, "_word": stem_word,
                })
            elif role == "infinitive":
                infinitive_word = stem_word or word
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": infinitive_word.text,
                    "word_form_id": None, "base_word_id": str(infinitive_word.id),
                    "_form": None, "_word": infinitive_word,
                })
            elif role not in ("participle", "gerund"):
                # role=None tokenized parts (and any unhandled role) must
                # never fall back to an unrelated own-token form.
                raise ValueError(
                    f"unsupported part role {role!r} in rule {rule.name!r} "
                    f"at row {row.label!r}; assembly is blocked for this rule"
                )
            else:
                form = _find_own_token_form(db, stem_word or word, role)
                if form is None:
                    raise ValueError(
                        f"missing own-token form for {word.text!r} at row {row.label!r} "
                        f"(role={role!r}); run Generate paradigms (step 4) first"
                    )
                parts.append({
                    "part_index": part_index, "role": role or "form",
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(word.id),
                    "_form": form, "_word": word,
                })
        resolved_rows.append((row, parts))

    content = {
        "kind": kind,
        "grammar_rule_id": str(rule.id),
        "scenario_step_id": str(step_id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "parts_template": [
            {"role": t.get("role"), "base_word": t.get("base_word")} for t in templates
        ],
        "rows": [
            {
                "grammar_rule_row_id": str(row.id),
                "label": row.label,
                "parts": [
                    {k: p[k] for k in ("part_index", "role", "value", "word_form_id", "base_word_id")}
                    for p in parts
                ],
            }
            for row, parts in resolved_rows
        ],
    }
    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(resolved_rows),
        }

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=f"{word.text} — {rule.name}",
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    try:
        db.flush()
        row_axes = []
        for index, row in enumerate(rows):
            axis = ExerciseAxis(
                exercise_id=exercise.id, side="row", position=index,
                grammar_rule_row_id=row.id,
            )
            db.add(axis)
            row_axes.append(axis)
        column_axis = ExerciseAxis(
            exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
        )
        db.add(column_axis)
        db.flush()
        for axis, (row, parts) in zip(row_axes, resolved_rows):
            own_form = next(
                (p["_form"] for p in parts if p["_word"] is not None and p["_word"].id == word.id and p["_form"]),
                None,
            )
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=own_form.id if own_form else None,
                base_word_id=word.id,
                value=" ".join(p["value"] for p in parts),
            )
            db.add(cell)
            db.flush()
            for part in parts:
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=part["part_index"],
                    role=part["role"],
                    mode=part["mode"],
                    value=part["value"],
                    word_form_id=part["_form"].id if part["_form"] else None,
                    base_word_id=part["_word"].id if part["_word"] is not None else None,
                ))
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(resolved_rows),
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": len(resolved_rows),
        "parts_per_cell": len(templates),
    }


def write_table_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    *,
    blueprint_index: int,
    step_id: uuid.UUID,
) -> dict:
    """Write (or reuse) one draft table exercise for word x rule x step."""
    template_row = (
        db.query(GrammarRuleExerciseTemplate)
        .filter_by(grammar_rule_id=rule.id)
        .one_or_none()
    )
    if template_row is None:
        raise LookupError(f"rule {rule.name!r} has no exercise template")
    blueprints = (template_row.template or {}).get("exercise_blueprints") or []
    if not (0 <= blueprint_index < len(blueprints)):
        raise ValueError(f"blueprint_index {blueprint_index} out of range")
    blueprint = blueprints[blueprint_index]
    if _rule_is_multiword_construction(db, rule.id):
        # Multiword cells ("he corrido") are assembled from ordered
        # single-token parts, each part a form of its own word (plan §8).
        if blueprint.get("kind") not in ("table", "wordTransformation"):
            raise ValueError(
                f"compound writer supports kinds 'table'/'wordTransformation', "
                f"blueprint is {blueprint.get('kind')!r}"
            )
        return _write_compound_exercise(
            db, word, rule, blueprint, step_id=step_id, template_row=template_row
        )
    kind = blueprint.get("kind")
    if kind not in ("table", "wordTransformation"):
        raise ValueError(
            f"pilot writer supports kinds 'table'/'wordTransformation' only, blueprint is {kind!r}"
        )

    assignment = (
        db.query(WordRuleAssignment)
        .filter_by(base_word_id=word.id, grammar_rule_id=rule.id)
        .one_or_none()
    )
    if assignment is None:
        raise LookupError(
            f"no WordRuleAssignment for {word.text!r} x {rule.name!r}; run ensure-paradigms first"
        )

    rows = _resolve_rows(db, rule.id, blueprint)
    forms = {
        f.grammar_rule_row_id: f
        for f in db.query(WordForm)
        .filter_by(word_rule_assignment_id=assignment.id)
        .all()
    }

    # Composite words (agent decomposition): cells are clitic + stem form
    # as separate parts, never the composite word's own stored form alone.
    # Composite assignments stay form-less (except enclitic imperatives),
    # so completeness is judged on stem forms too.
    _decomp_simple = cached_decomposition(db, word)
    _stem_simple = _stem_word_for(db, word, _decomp_simple) if _decomp_simple else None
    stem_forms: dict = {}
    if _stem_simple is not None:
        _stem_assignment_all = (
            db.query(WordRuleAssignment)
            .filter_by(base_word_id=_stem_simple.id, grammar_rule_id=rule.id)
            .one_or_none()
        )
        if _stem_assignment_all is not None:
            stem_forms = {
                f.grammar_rule_row_id: f
                for f in db.query(WordForm)
                .filter_by(word_rule_assignment_id=_stem_assignment_all.id)
                .all()
            }
    missing = [
        r.label for r in rows if r.id not in forms and r.id not in stem_forms
    ]
    if missing:
        raise ValueError(f"incomplete paradigm for {word.text!r}: no form for rows {missing}")

    def _simple_cell(row, form):
        if _stem_simple is not None:
            clitic = clitic_for_label(_decomp_simple, row.label)
            stem_assignment = (
                db.query(WordRuleAssignment)
                .filter_by(base_word_id=_stem_simple.id, grammar_rule_id=rule.id)
                .one_or_none()
            )
            stem_form = (
                db.query(WordForm)
                .filter_by(
                    word_rule_assignment_id=stem_assignment.id,
                    grammar_rule_row_id=row.id,
                )
                .first()
                if stem_assignment
                else None
            )
            enclitic = bool(
                clitic
                and form.form.endswith(clitic)
                and len(form.form) > len(clitic)
            )
            if clitic and stem_form and not enclitic:
                return f"{clitic} {stem_form.form}", stem_form, _stem_simple, clitic
        return form.form, form, word, None

    content = {
        "kind": kind,
        "grammar_rule_id": str(rule.id),
        "scenario_step_id": str(step_id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "rows": [
            {
                "grammar_rule_row_id": str(row.id),
                "label": row.label,
                "value": _simple_cell(row, forms.get(row.id) or stem_forms[row.id])[0],
                "word_form_id": str(_simple_cell(row, forms.get(row.id) or stem_forms[row.id])[1].id),
            }
            for row in rows
        ],
    }
    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(rows),
        }

    # wordTransformation cells carry one transformation part per cell
    # (role/mode from the blueprint example's first slot part when present).
    part_role, part_mode = "form", "transformation"
    if kind == "wordTransformation":
        example_cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
        first_slots = (example_cells[0][0].get("slots") or []) if example_cells and example_cells[0] else []
        first_parts = (first_slots[0].get("parts") or []) if first_slots else []
        if first_parts and isinstance(first_parts[0], dict):
            part_role = first_parts[0].get("role") or part_role
            part_mode = first_parts[0].get("mode") or part_mode

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    title = f"{word.text} — {rule.name}"
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=title,
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    try:
        db.flush()
        row_axes = []
        for index, row in enumerate(rows):
            axis = ExerciseAxis(
                exercise_id=exercise.id,
                side="row",
                position=index,
                grammar_rule_row_id=row.id,
            )
            db.add(axis)
            row_axes.append(axis)
        column_axis = ExerciseAxis(
            exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
        )
        db.add(column_axis)
        db.flush()
        for axis, row in zip(row_axes, rows):
            form = forms.get(row.id) or stem_forms[row.id]
            cell_value, main_form, main_word, clitic = _simple_cell(row, form)
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=main_form.id,
                base_word_id=word.id,
                value=cell_value,
            )
            db.add(cell)
            if clitic:
                db.flush()
                token_word, token_form = _token_word_and_form(db, word, clitic)
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=0,
                    role="pronoun",
                    mode="selection",
                    value=clitic,
                    word_form_id=token_form.id if token_form else None,
                    base_word_id=token_word.id if token_word else None,
                ))
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=1,
                    role=part_role,
                    mode=part_mode,
                    value=main_form.form,
                    word_form_id=main_form.id,
                    base_word_id=main_word.id,
                ))
            elif kind == "wordTransformation":
                db.flush()
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=0,
                    role=part_role,
                    mode=part_mode,
                    value=form.form,
                    word_form_id=form.id,
                    base_word_id=word.id,
                ))
        db.commit()
    except IntegrityError:
        db.rollback()  # concurrent writer won the unique race: reuse its row
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(rows),
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": len(rows),
    }


def write_chosen_table_exercises(
    db: Session, word: BaseWord, chosen: list[dict], *, forms_generator=None
) -> dict:
    """Write/reuse draft table exercises for every chosen table-kind triple.

    Per-triple failures (no assignment yet, incomplete paradigm, non-table
    blueprint) are reported, not fatal — the batch continues with the rest.
    Multiword-construction triples first ensure their parts in the
    background (auxiliary forms + this word's own token), then assemble.
    """
    if forms_generator is None:
        from services.word_light_generation import make_generative_forms_generator

        language = db.get(Language, word.language_id)
        forms_generator = make_generative_forms_generator(
            target_language_name=(language.name if language else "") or "the target language"
        )
    created: list[dict] = []
    reused: list[dict] = []
    errors: list[dict] = []
    seen: set[tuple[str, int, str]] = set()
    prerequisites_done: set[str] = set()
    for entry in chosen:
        if entry.get("kind") not in ("table", "wordTransformation"):
            continue
        triple = (
            str(entry.get("grammar_rule_id")),
            int(entry.get("blueprint_index") or 0),
            str(entry.get("step_id")),
        )
        if triple in seen:
            continue
        seen.add(triple)
        rule_id, blueprint_index, step_id = triple
        try:
            rule = db.get(GrammarRule, uuid.UUID(rule_id))
            if rule is None:
                raise LookupError(f"grammar rule {rule_id} not found")
            if rule_id not in prerequisites_done and _rule_is_multiword_construction(db, rule.id):
                # Background: ensure auxiliary + own-token forms first,
                # then assemble this compound exercise from ordered parts.
                prerequisites_done.add(rule_id)
                _ensure_multiword_prerequisites(db, word, rule, forms_generator)
            result = write_table_exercise(
                db, word, rule,
                blueprint_index=blueprint_index, step_id=uuid.UUID(step_id),
            )
        except (LookupError, ValueError) as exc:
            errors.append({
                "grammar_rule_id": rule_id,
                "blueprint_index": blueprint_index,
                "step_id": step_id,
                "error": str(exc)[:300],
            })
            continue
        (created if result["created"] else reused).append(result)
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "triples_considered": len(seen),
        "created": created,
        "reused": reused,
        "errors": errors,
    }


def approve_word_drafts(db: Session, word_id: uuid.UUID) -> dict:
    """Approve all draft exercises whose column axis is this word."""
    exercise_ids = [
        row[0]
        for row in db.query(Exercise.id)
        .join(ExerciseAxis, ExerciseAxis.exercise_id == Exercise.id)
        .filter(
            ExerciseAxis.base_word_id == word_id,
            ExerciseAxis.side == "column",
            Exercise.status == "draft",
        )
        .all()
    ]
    outcome = approve_exercises(db, exercise_ids)
    return {"base_word_id": str(word_id), **outcome}


def approve_exercises(db: Session, exercise_ids: list[uuid.UUID]) -> dict:
    """Bulk-approve draft exercises (generate-then-review-all-drafts, §12 Q6)."""
    approved: list[str] = []
    already_approved: list[str] = []
    not_found: list[str] = []
    for exercise_id in dict.fromkeys(exercise_ids):
        exercise = db.get(Exercise, exercise_id)
        if exercise is None:
            not_found.append(str(exercise_id))
        elif exercise.status == "approved":
            already_approved.append(str(exercise_id))
        elif exercise.status == "draft":
            exercise.status = "approved"
            approved.append(str(exercise_id))
        else:
            not_found.append(str(exercise_id))
    db.commit()
    return {
        "approved": approved,
        "already_approved": already_approved,
        "not_found": not_found,
    }
