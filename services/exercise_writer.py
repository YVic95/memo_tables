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
from models.exercise_cell_part_options import ExerciseCellPartOption
from models.exercise_item_options import ExerciseItemOption
from models.exercise_items import ExerciseItem
from models.exercise_pairs import ExercisePair
from models.exercise_table_cell_blanks import ExerciseTableCellBlank
from models.exercise_table_cell_parts import ExerciseTableCellPart
from models.exercise_table_cell_sentences import ExerciseTableCellSentence
from models.exercise_table_cells import ExerciseTableCell
from models.exercises import Exercise
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.sentence_wrong_variants import SentenceWrongVariant
from models.word_form_translations import WordFormTranslation
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from models.word_translations import WordTranslation
from services.exercise_content_hash import compute_content_hash
from services.sentence_persistence import persist_sentence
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


SENTENCE_TABLE_KINDS = ("sentenceTransformation", "variantSelection")
ITEM_KINDS = (
    "sentenceGapChoice",
    "sentenceGapLetters",
    "correctError",
    "translationChoice",
    "translationSpelling",
    "translationMatch",
)
WRITER_KINDS = ("table", "wordTransformation", *SENTENCE_TABLE_KINDS, *ITEM_KINDS)


def _variation_for(seed_text: str) -> dict:
    """Variation-first parameters (plan §7.4): rotated by seed, never
    conditioned on existing vocabulary."""
    import hashlib

    digest = int(hashlib.sha256(seed_text.encode()).hexdigest(), 16)
    scenarios = [
        "at home in the morning", "at school or work", "in a shop or market",
        "with friends in a park", "during a trip", "in the evening at home",
        "at a cafe", "in a classroom",
    ]
    lengths = ["short (4-6 words)", "medium (6-9 words)", "short (4-6 words)"]
    registers = ["neutral statement", "friendly statement", "neutral statement"]
    return {
        "scenario": scenarios[digest % len(scenarios)],
        "length": lengths[(digest // 7) % len(lengths)],
        "register": registers[(digest // 13) % len(registers)],
    }


def _normalize_generated_segments(raw_segments, expected_targets) -> list[dict]:
    """Validate generator segments against expected target tokens.

    expected_targets: [{part_index, text, base_word_id?, word_form_id?,
    base_word?}] in part order. Returns persist-ready segment dicts with
    is_target/part_index resolved. Raises ValueError on any mismatch."""
    if not isinstance(raw_segments, list) or not raw_segments:
        raise ValueError("generated sentence has no segments")
    segments: list[dict] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            raise ValueError("generated segment must be an object")
        text = str(seg.get("text") or "").strip()
        if not text or len(text.split()) != 1:
            raise ValueError(f"generated segment text must be one token: {text!r}")
        segments.append({
            "text": text,
            "base_word": str(seg.get("base_word") or "").strip() or None,
            "category_slug": str(seg.get("category_slug") or "").strip() or None,
            "is_target": bool(seg.get("is_target")),
            "part_index": seg.get("part_index", -1),
        })
    if expected_targets:
        targets = [s for s in segments if s["is_target"]]
        if len(targets) != len(expected_targets):
            raise ValueError(
                f"generated sentence must mark exactly {len(expected_targets)} target "
                f"segment(s), got {len(targets)}"
            )
        ordered = sorted(
            targets,
            key=lambda s: s["part_index"] if isinstance(s["part_index"], int) and s["part_index"] >= 0 else 0,
        )
        for seg, expected in zip(ordered, expected_targets):
            if seg["text"] != expected["text"]:
                raise ValueError(
                    f"generated target segment {seg['text']!r} != required form {expected['text']!r}"
                )
            seg["part_index"] = expected["part_index"]
            if expected.get("base_word_id") is not None:
                seg["base_word_id"] = expected["base_word_id"]
            if expected.get("word_form_id") is not None:
                seg["word_form_id"] = expected["word_form_id"]
            if expected.get("base_word"):
                seg["base_word"] = expected["base_word"]
    return segments


def _blueprint_slot_sentence(blueprint: dict, table: dict, row_index: int) -> list | None:
    """Sentence segments for one blueprint row's first slot (inline slot
    sentence, else shared table.sentences[sentenceIndex])."""
    cells = table.get("cells") if isinstance(table, dict) else None
    if not isinstance(cells, list) or row_index >= len(cells):
        return None
    row_cells = cells[row_index]
    if not isinstance(row_cells, list) or not row_cells or not isinstance(row_cells[0], dict):
        return None
    slots = row_cells[0].get("slots") or []
    if not slots or not isinstance(slots[0], dict):
        return None
    slot = slots[0]
    if isinstance(slot.get("sentence"), list):
        return slot["sentence"]
    sentences = table.get("sentences") if isinstance(table, dict) else None
    idx = slot.get("sentenceIndex")
    if isinstance(sentences, list) and isinstance(idx, int) and 0 <= idx < len(sentences):
        shared = sentences[idx]
        return shared if isinstance(shared, list) else None
    return None


def _fallback_sentence_segments(blueprint_segments: list, expected_targets: list[dict]) -> list[dict]:
    """Deterministic frame substitution: blueprint sentence segments with
    blank(s) replaced by the target part token(s)."""
    blanks = [s for s in blueprint_segments if isinstance(s, dict) and s.get("kind") == "blank"]
    if not blanks:
        raise ValueError("blueprint sentence has no blank for the target form")
    expand_single = len(blanks) == 1 and len(expected_targets) > 1
    if not expand_single and len(blanks) != len(expected_targets):
        raise ValueError(
            f"blueprint sentence has {len(blanks)} blank(s) for {len(expected_targets)} target part(s)"
        )
    by_part = {t["part_index"]: t for t in expected_targets}
    segments: list[dict] = []
    expanded = False
    for seg in blueprint_segments:
        if not isinstance(seg, dict):
            continue
        if seg.get("kind") == "blank":
            if expand_single:
                if expanded:
                    continue
                expanded = True
                for t in expected_targets:
                    segments.append({
                        "text": t["text"], "base_word": t.get("base_word"),
                        "base_word_id": t.get("base_word_id"),
                        "word_form_id": t.get("word_form_id"),
                        "is_target": True, "part_index": t["part_index"],
                        "category_slug": "pronoun" if t.get("role") == "pronoun" else None,
                    })
            else:
                part_index = seg.get("partIndex", 0)
                t = by_part.get(part_index)
                if t is None:
                    raise ValueError(f"blueprint blank partIndex {part_index} has no target part")
                segments.append({
                    "text": t["text"], "base_word": t.get("base_word"),
                    "base_word_id": t.get("base_word_id"),
                    "word_form_id": t.get("word_form_id"),
                    "is_target": True, "part_index": t["part_index"],
                    "category_slug": "pronoun" if t.get("role") == "pronoun" else None,
                })
        else:
            text = str(seg.get("text") or "").strip()
            if text:
                segments.append({
                    "text": text,
                    "base_word": text.strip(".,:;!?()¿¡"),
                    "is_target": False, "part_index": -1, "category_slug": None,
                })
    return segments


def _resolve_sentence_segments(
    db,
    *,
    word,
    rule,
    kind: str,
    blueprint: dict,
    row_index: int,
    expected_targets: list[dict],
    sentence_generator=None,
    row_label: str | None = None,
) -> list[dict]:
    """Segments for one cell sentence: generative when provided (validated
    against the required target tokens), else deterministic blueprint-frame
    substitution."""
    if sentence_generator is not None:
        generated = sentence_generator({
            "kind": kind,
            "word_text": word.text,
            "rule_name": rule.name,
            "target_text": expected_targets[0]["text"] if expected_targets else "",
            "targets": [
                {
                    "part_index": t["part_index"],
                    "text": t["text"],
                    "base_word": t.get("base_word") or word.text,
                }
                for t in expected_targets
            ],
            "row_label": row_label,
            "variation": _variation_for(f"{word.text}|{rule.id}|{row_label}|{kind}"),
            "blueprint_text": blueprint.get("blueprint") or "",
        })
        if not isinstance(generated, dict):
            raise ValueError("sentence generator must return a dict")
        return _normalize_generated_segments(generated.get("segments"), expected_targets)
    table = ((blueprint.get("example") or {}).get("table") or {})
    blueprint_segments = _blueprint_slot_sentence(blueprint, table, row_index)
    if not blueprint_segments:
        raise ValueError(
            f"blueprint for {rule.name!r} has no sentence segments for row {row_index} "
            "and no sentence generator was provided"
        )
    return _fallback_sentence_segments(blueprint_segments, expected_targets)


def _persist_cell_sentence(
    db,
    *,
    word,
    rule,
    kind: str,
    blueprint: dict,
    row_index: int,
    row_label: str | None,
    expected_targets: list[dict],
    cell_id,
    sentence_generator=None,
) -> tuple[int, list[str]]:
    """Persist one cell's sentence + blank links. Returns (1, stub_word_ids)."""
    segments = _resolve_sentence_segments(
        db,
        word=word, rule=rule, kind=kind, blueprint=blueprint,
        row_index=row_index, expected_targets=expected_targets,
        sentence_generator=sentence_generator, row_label=row_label,
    )
    sentence, rows, stub_ids = persist_sentence(
        db,
        language_id=word.language_id,
        word_category_id=rule.word_category_id,
        grammar_rule_id=rule.id,
        segments=segments,
    )
    db.add(ExerciseTableCellSentence(cell_id=cell_id, sentence_id=sentence.id))
    for seg, row in zip(segments, rows):
        if seg.get("is_target"):
            db.add(ExerciseTableCellBlank(
                cell_id=cell_id,
                sentence_segment_id=row.id,
                part_index=seg.get("part_index") if isinstance(seg.get("part_index"), int) and seg["part_index"] >= 0 else None,
            ))
    db.flush()
    return 1, [str(s) for s in stub_ids]


def _write_compound_exercise(db, word, rule, blueprint, *, step_id, template_row, sentence_generator=None) -> dict:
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

    if kind == "variantSelection":
        # Selection parts get options sampled from the other rows' values
        # for the same part (distractors from the paradigm grid);
        # transformation parts keep their template mode (hybrid cells).
        for row_index, (_row, parts) in enumerate(resolved_rows):
            for part in parts:
                if part.get("mode") == "transformation":
                    continue
                part["mode"] = "selection"
                others = []
                for other_index, (_orow, other_parts) in enumerate(resolved_rows):
                    if other_index == row_index:
                        continue
                    value = other_parts[part["part_index"]]["value"] if part["part_index"] < len(other_parts) else None
                    if value and value != part["value"] and value not in others:
                        others.append(value)
                options = others[:2] + [part["value"]]
                if len(options) < 2:
                    raise ValueError(
                        f"variantSelection needs at least one distractor form for part "
                        f"{part['value']!r} in rule {rule.name!r}; the paradigm has too few rows"
                    )
                part["_options"] = options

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
        sentences_created = 0
        stub_ids: list[str] = []
        for row_index, (axis, (row, parts)) in enumerate(zip(row_axes, resolved_rows)):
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
                translation=None if kind == "variantSelection" else None,
            )
            db.add(cell)
            db.flush()
            for part in parts:
                cell_part = ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=part["part_index"],
                    role=part["role"],
                    mode=part["mode"],
                    value=part["value"],
                    word_form_id=part["_form"].id if part["_form"] else None,
                    base_word_id=part["_word"].id if part["_word"] is not None else None,
                )
                db.add(cell_part)
                if part.get("_options"):
                    db.flush()
                    for opt_pos, opt_text in enumerate(part["_options"]):
                        db.add(ExerciseCellPartOption(
                            cell_part_id=cell_part.id, position=opt_pos, text=opt_text,
                        ))
            _bp_table = ((blueprint.get("example") or {}).get("table") or {})
            if kind in SENTENCE_TABLE_KINDS and (
                sentence_generator is not None
                or _blueprint_slot_sentence(blueprint, _bp_table, row_index)
            ):
                db.flush()
                expected_targets = [
                    {
                        "part_index": p["part_index"],
                        "text": p["value"],
                        "role": p["role"],
                        "base_word": p["_word"].text if p["_word"] is not None else None,
                        "base_word_id": p["_word"].id if p["_word"] is not None else None,
                        "word_form_id": p["_form"].id if p["_form"] else None,
                    }
                    for p in parts
                ]
                created_count, created_stubs = _persist_cell_sentence(
                    db,
                    word=word, rule=rule, kind=kind, blueprint=blueprint,
                    row_index=row_index, row_label=row.label,
                    expected_targets=expected_targets, cell_id=cell.id,
                    sentence_generator=sentence_generator,
                )
                sentences_created += created_count
                stub_ids.extend(created_stubs)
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
        "sentences_created": sentences_created if kind in SENTENCE_TABLE_KINDS else 0,
        "stubs_created": stub_ids if kind in SENTENCE_TABLE_KINDS else [],
    }


def _apply_variant_selection_options(resolved_rows, rule) -> None:
    """For selection-mode parts, attach distractor options sampled from
    the other rows' values for the same part index (deterministic order)."""
    for row_index, (_row, parts) in enumerate(resolved_rows):
        for part in parts:
            if part.get("mode") == "transformation":
                continue
            part["mode"] = "selection"
            others: list[str] = []
            for other_index, (_orow, other_parts) in enumerate(resolved_rows):
                if other_index == row_index:
                    continue
                value = (
                    other_parts[part["part_index"]]["value"]
                    if part["part_index"] < len(other_parts)
                    else None
                )
                if value and value != part["value"] and value not in others:
                    others.append(value)
            options = others[:2] + [part["value"]]
            if len(options) < 2:
                raise ValueError(
                    f"variantSelection needs at least one distractor form for part "
                    f"{part['value']!r} in rule {rule.name!r}; the paradigm has too few rows"
                )
            part["_options"] = options


def _write_sentence_table_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    blueprint: dict,
    *,
    step_id: uuid.UUID,
    template_row,
    sentence_generator=None,
) -> dict:
    """sentenceTransformation / variantSelection over the nested table
    shape: paradigm cells (+parts/options) plus a persisted sentence per
    row when the blueprint slot carries one (or a generator is given)."""
    kind = blueprint.get("kind")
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
    decomp = cached_decomposition(db, word)
    stem_word = _stem_word_for(db, word, decomp) if decomp else None
    stem_forms: dict = {}
    if stem_word is not None:
        stem_assignment = (
            db.query(WordRuleAssignment)
            .filter_by(base_word_id=stem_word.id, grammar_rule_id=rule.id)
            .one_or_none()
        )
        if stem_assignment is not None:
            stem_forms = {
                f.grammar_rule_row_id: f
                for f in db.query(WordForm)
                .filter_by(word_rule_assignment_id=stem_assignment.id)
                .all()
            }
    missing = [r.label for r in rows if r.id not in forms and r.id not in stem_forms]
    if missing:
        raise ValueError(f"incomplete paradigm for {word.text!r}: no form for rows {missing}")

    # Per-part role/mode defaults from the blueprint's first slot parts.
    part_role, part_mode = "form", "transformation"
    example_cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
    first_slots = (example_cells[0][0].get("slots") or []) if example_cells and example_cells[0] else []
    first_parts = (first_slots[0].get("parts") or []) if first_slots else []
    if first_parts and isinstance(first_parts[0], dict):
        part_role = first_parts[0].get("role") or part_role
        part_mode = first_parts[0].get("mode") or part_mode

    resolved_rows = []
    for row_index, row in enumerate(rows):
        form = forms.get(row.id) or stem_forms[row.id]
        slot = None
        try:
            slot = example_cells[row_index][0]["slots"][0]
        except Exception:
            slot = None
        slot_parts = (slot or {}).get("parts") or []
        clitic = clitic_for_label(decomp, row.label) if stem_word is not None else None
        stem_form = stem_forms.get(row.id)
        enclitic = bool(
            clitic and form.form.endswith(clitic) and len(form.form) > len(clitic)
        )
        if clitic and stem_form is not None and not enclitic:
            token_word, token_form = _token_word_and_form(db, word, clitic)
            parts = [
                {
                    "part_index": 0, "role": "pronoun", "mode": "selection",
                    "value": clitic, "word_form_id": str(token_form.id) if token_form else None,
                    "base_word_id": str(token_word.id) if token_word else None,
                    "_form": token_form, "_word": token_word,
                },
                {
                    "part_index": 1, "role": part_role, "mode": part_mode,
                    "value": stem_form.form, "word_form_id": str(stem_form.id),
                    "base_word_id": str(stem_word.id),
                    "_form": stem_form, "_word": stem_word,
                },
            ]
            main_form = stem_form
        else:
            parts = [{
                "part_index": 0, "role": part_role, "mode": part_mode,
                "value": form.form, "word_form_id": str(form.id),
                "base_word_id": str(word.id), "_form": form, "_word": word,
            }]
            main_form = form
        if len(slot_parts) == len(parts):
            for part, slot_part in zip(parts, slot_parts):
                if isinstance(slot_part, dict):
                    part["role"] = slot_part.get("role") or part["role"]
                    part["mode"] = slot_part.get("mode") or part["mode"]
        resolved_rows.append((row, parts, main_form))

    if kind == "variantSelection":
        _apply_variant_selection_options(
            [(row, parts) for row, parts, _f in resolved_rows], rule
        )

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
                "value": " ".join(p["value"] for p in parts),
                "parts": [
                    {k: p[k] for k in ("part_index", "role", "mode", "value", "word_form_id", "base_word_id")}
                    for p in parts
                ],
            }
            for row, parts, _f in resolved_rows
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
    sentences_created = 0
    stub_ids: list[str] = []
    try:
        db.flush()
        row_axes = []
        for index, (row, _parts, _f) in enumerate(resolved_rows):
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
        bp_table = ((blueprint.get("example") or {}).get("table") or {})
        for row_index, (axis, (row, parts, main_form)) in enumerate(zip(row_axes, resolved_rows)):
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=main_form.id,
                base_word_id=word.id,
                value=" ".join(p["value"] for p in parts),
            )
            db.add(cell)
            db.flush()
            for part in parts:
                cell_part = ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=part["part_index"],
                    role=part["role"],
                    mode=part["mode"],
                    value=part["value"],
                    word_form_id=part["_form"].id if part["_form"] else None,
                    base_word_id=part["_word"].id if part["_word"] is not None else None,
                )
                db.add(cell_part)
                if part.get("_options"):
                    db.flush()
                    for opt_pos, opt_text in enumerate(part["_options"]):
                        db.add(ExerciseCellPartOption(
                            cell_part_id=cell_part.id, position=opt_pos, text=opt_text,
                        ))
            if sentence_generator is not None or _blueprint_slot_sentence(blueprint, bp_table, row_index):
                expected_targets = [
                    {
                        "part_index": p["part_index"],
                        "text": p["value"],
                        "role": p["role"],
                        "base_word": p["_word"].text if p["_word"] is not None else None,
                        "base_word_id": p["_word"].id if p["_word"] is not None else None,
                        "word_form_id": p["_form"].id if p["_form"] else None,
                    }
                    for p in parts
                ]
                created_count, created_stubs = _persist_cell_sentence(
                    db,
                    word=word, rule=rule, kind=kind, blueprint=blueprint,
                    row_index=row_index, row_label=row.label,
                    expected_targets=expected_targets, cell_id=cell.id,
                    sentence_generator=sentence_generator,
                )
                sentences_created += created_count
                stub_ids.extend(created_stubs)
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
        "sentences_created": sentences_created,
        "stubs_created": stub_ids,
    }


def _native_language_id(db: Session, target_language_id) -> uuid.UUID:
    from models.language_pairs import LanguagePair

    pair = (
        db.query(LanguagePair)
        .filter_by(target_language_id=target_language_id)
        .order_by(LanguagePair.pair_id)
        .first()
    )
    if pair is None:
        raise ValueError(
            f"no language pair found for target language {target_language_id}; "
            "translation exercises need a native language"
        )
    return pair.native_language_id


def _word_translation_text(db: Session, word_id, native_language_id) -> str | None:
    row = (
        db.query(WordTranslation)
        .filter_by(base_word_id=word_id, language_id=native_language_id)
        .first()
    )
    return row.translation if row else None


def _form_for_text(db: Session, word: BaseWord, text: str):
    """(form, base_word) for an option text belonging to this word, else
    (None, existing word with that exact text in the language or None)."""
    form = (
        db.query(WordForm)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(WordRuleAssignment.base_word_id == word.id, WordForm.form == text)
        .first()
    )
    if form is not None:
        return form, word
    other = (
        db.query(BaseWord)
        .filter_by(text=text, language_id=word.language_id)
        .order_by(BaseWord.id)
        .first()
    )
    return None, other


def _write_item_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    blueprint: dict,
    *,
    step_id: uuid.UUID,
    template_row,
    sentence_generator=None,
) -> dict:
    """Item-family kinds (gap/letters/correctError/translations).

    Translation kinds are deterministic from the word's stored translation.
    Sentence kinds use the generative sentence generator (validated hard
    constraints) — there is no deterministic fallback, because blueprint
    item examples contain example words whose frames must not be copied.
    """
    kind = blueprint.get("kind")
    native_id = _native_language_id(db, word.language_id) if kind.startswith("translation") else None
    pairs_payload: list[dict] = []
    items_payload: list[dict] = []
    stubs_created: list[str] = []
    sentences_created = 0

    if kind == "translationMatch":
        translation = _word_translation_text(db, word.id, native_id)
        if not translation:
            raise ValueError(
                f"no translation for {word.text!r}; translationMatch needs the word's translation"
            )
        pairs_payload.append({
            "base_word_id": word.id, "word_form_id": None,
            "word_snapshot": word.text, "translation_snapshot": translation,
        })
        seen_translations = {translation}
        assignment_ids = [
            a.id for a in db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all()
        ]
        if assignment_ids:
            form_rows = (
                db.query(WordForm, WordFormTranslation.translation)
                .join(WordFormTranslation, WordFormTranslation.word_form_id == WordForm.id)
                .filter(
                    WordForm.word_rule_assignment_id.in_(assignment_ids),
                    WordFormTranslation.language_id == native_id,
                )
                .order_by(WordForm.id)
                .all()
            )
            for form, form_translation in form_rows:
                if form_translation in seen_translations:
                    continue
                seen_translations.add(form_translation)
                pairs_payload.append({
                    "base_word_id": word.id, "word_form_id": form.id,
                    "word_snapshot": form.form, "translation_snapshot": form_translation,
                })
        content = {
            "kind": kind, "grammar_rule_id": str(rule.id),
            "scenario_step_id": str(step_id), "base_word_id": str(word.id),
            "pairs": [
                {"word": p["word_snapshot"], "translation": p["translation_snapshot"]}
                for p in pairs_payload
            ],
        }
    elif kind in ("translationSpelling", "translationChoice"):
        translation = _word_translation_text(db, word.id, native_id)
        if not translation:
            raise ValueError(
                f"no translation for {word.text!r}; {kind} needs the word's translation"
            )
        if kind == "translationSpelling":
            items_payload.append({
                "prompt_kind": "translation", "response_kind": "letterTiles",
                "prompt_text": translation, "answer_text": word.text,
                "prompt_base_word_id": word.id, "options": [],
            })
        else:
            distractors = (
                db.query(BaseWord, WordTranslation.translation)
                .join(WordTranslation, WordTranslation.base_word_id == BaseWord.id)
                .filter(
                    BaseWord.language_id == word.language_id,
                    BaseWord.id != word.id,
                    WordTranslation.language_id == native_id,
                )
                .order_by(BaseWord.id)
                .limit(2)
                .all()
            )
            option_texts = [word.text] + [w.text for w, _t in distractors]
            if len(option_texts) < 2:
                raise ValueError(
                    f"translationChoice for {word.text!r} needs at least one distractor word with a translation"
                )
            # Deterministic rotation so the correct answer is not always first.
            import hashlib as _hashlib

            rotate = int(_hashlib.sha256(f"{word.id}|{rule.id}".encode()).hexdigest(), 16) % len(option_texts)
            rotated = option_texts[rotate:] + option_texts[:rotate]
            correct_key = chr(ord("a") + rotated.index(word.text))
            items_payload.append({
                "prompt_kind": "translation", "response_kind": "singleChoice",
                "prompt_text": translation, "answer_text": None,
                "prompt_base_word_id": word.id,
                "correct_option_key": correct_key,
                "options": [
                    {"key": chr(ord("a") + i), "text": text}
                    for i, text in enumerate(rotated)
                ],
            })
        content = {
            "kind": kind, "grammar_rule_id": str(rule.id),
            "scenario_step_id": str(step_id), "base_word_id": str(word.id),
            "items": [
                {
                    "prompt_text": it["prompt_text"], "answer_text": it.get("answer_text"),
                    "options": [o["text"] for o in it.get("options", [])],
                }
                for it in items_payload
            ],
        }
    elif kind in ("sentenceGapChoice", "sentenceGapLetters", "correctError"):
        if sentence_generator is None:
            raise ValueError(
                f"{kind} requires a sentence generator; pass sentence_generator "
                "(the endpoint supplies the generative one)"
            )
        target_form, _tw = _form_for_text(db, word, word.text)
        expected_targets = [{
            "part_index": 0, "text": word.text, "base_word": word.text,
            "base_word_id": word.id,
            "word_form_id": target_form.id if target_form else None,
        }]
        generated = sentence_generator({
            "kind": kind,
            "word_text": word.text,
            "rule_name": rule.name,
            "target_text": word.text,
            "targets": [{"part_index": 0, "text": word.text, "base_word": word.text}],
            "variation": _variation_for(f"{word.text}|{rule.id}|{kind}"),
            "blueprint_text": blueprint.get("blueprint") or "",
        })
        if not isinstance(generated, dict):
            raise ValueError("sentence generator must return a dict")
        segments = _normalize_generated_segments(generated.get("segments"), expected_targets)
        target_positions = [i for i, s in enumerate(segments) if s.get("is_target")]
        if kind == "sentenceGapChoice":
            options = [str(o).strip() for o in (generated.get("options") or [])]
            if len(options) < 2 or len(set(options)) != len(options) or options.count(word.text) != 1:
                raise ValueError(
                    "sentenceGapChoice options must be at least two distinct texts "
                    "including the target exactly once"
                )
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            items_payload.append({
                "prompt_kind": "sentence", "response_kind": "singleChoice",
                "prompt_sentence_id": sentence.id,
                "target_segment_id": seg_rows[target_positions[0]].id,
                "correct_option_key": chr(ord("a") + options.index(word.text)),
                "options": [{"key": chr(ord("a") + i), "text": text} for i, text in enumerate(options)],
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template,
                "options": options,
            }
        elif kind == "sentenceGapLetters":
            answer = word.text
            provided = generated.get("answer_text") or generated.get("options")
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            items_payload.append({
                "prompt_kind": "sentence", "response_kind": "letterTiles",
                "prompt_sentence_id": sentence.id,
                "target_segment_id": seg_rows[target_positions[0]].id,
                "answer_text": answer,
                "options": [],
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template, "answer_text": answer,
            }
        else:  # correctError
            correct_texts = [s["text"] for s in segments]
            wrong_texts = [str(w).strip() for w in (generated.get("wrong_sentences") or [])]
            if not wrong_texts or len(set(wrong_texts)) != len(wrong_texts):
                raise ValueError("correctError needs at least one distinct wrong sentence")
            for wrong in wrong_texts:
                wrong_tokens = wrong.split()
                if wrong == " ".join(correct_texts) or len(wrong_tokens) != len(correct_texts):
                    raise ValueError("correctError wrong variants must differ from the correct sentence")
                for pos, (wt, ct) in enumerate(zip(wrong_tokens, correct_texts)):
                    if pos not in target_positions and wt != ct:
                        raise ValueError(
                            "correctError wrong variants may differ only in the target segment"
                        )
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            target_row = seg_rows[target_positions[0]]
            variants = []
            for wrong in wrong_texts:
                wrong_tokens = wrong.split()
                differing = wrong_tokens[target_positions[0]]
                wform, _wb = _form_for_text(db, word, differing)
                variant = SentenceWrongVariant(
                    sentence_id=sentence.id,
                    grammar_rule_id=rule.id,
                    target_segment_id=target_row.id,
                    wrong_word_form_id=wform.id if wform else None,
                    wrong_sentence_text=wrong,
                    reviewed=False,
                )
                db.add(variant)
                variants.append(variant)
            db.flush()
            option_texts = list(wrong_texts)
            import hashlib as _hashlib2

            insert_at = int(_hashlib2.sha256(f"{word.id}|{rule.id}|correct".encode()).hexdigest(), 16) % (len(option_texts) + 1)
            option_texts.insert(insert_at, sentence.template)
            options_payload = []
            for i, text in enumerate(option_texts):
                if text == sentence.template:
                    options_payload.append({
                        "key": chr(ord("a") + i), "text": text,
                        "sentence_id": sentence.id, "wrong_variant_id": None,
                    })
                else:
                    variant = variants[wrong_texts.index(text)]
                    options_payload.append({
                        "key": chr(ord("a") + i), "text": text,
                        "sentence_id": None, "wrong_variant_id": variant.id,
                    })
            items_payload.append({
                "prompt_kind": "sentenceChoice", "response_kind": "selectSentence",
                "correct_sentence_id": sentence.id,
                "target_segment_id": target_row.id,
                "correct_option_key": chr(ord("a") + insert_at),
                "options": options_payload,
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template, "wrong_sentences": wrong_texts,
            }
    else:
        raise ValueError(f"item writer does not support kind {kind!r}")

    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        db.rollback()
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": 0,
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
        for pos, pair in enumerate(pairs_payload):
            db.add(ExercisePair(
                exercise_id=exercise.id, position=pos,
                base_word_id=pair["base_word_id"], word_form_id=pair["word_form_id"],
                word_snapshot=pair["word_snapshot"],
                translation_snapshot=pair["translation_snapshot"],
            ))
        for pos, item in enumerate(items_payload):
            row = ExerciseItem(
                exercise_id=exercise.id, position=pos,
                prompt_kind=item["prompt_kind"], response_kind=item["response_kind"],
                correct_option_key=item.get("correct_option_key"),
                answer_text=item.get("answer_text"),
                prompt_text=item.get("prompt_text"),
                prompt_base_word_id=item.get("prompt_base_word_id"),
                prompt_sentence_id=item.get("prompt_sentence_id"),
                target_segment_id=item.get("target_segment_id"),
                correct_sentence_id=item.get("correct_sentence_id"),
            )
            db.add(row)
            db.flush()
            for opos, option in enumerate(item.get("options") or []):
                opt_form, opt_word = (None, None)
                if option.get("sentence_id") is None and option.get("wrong_variant_id") is None:
                    opt_form, opt_word = _form_for_text(db, word, option["text"])
                db.add(ExerciseItemOption(
                    item_id=row.id, position=opos, option_key=option["key"],
                    text=option["text"],
                    base_word_id=opt_word.id if opt_word else None,
                    word_form_id=opt_form.id if opt_form else None,
                    sentence_id=option.get("sentence_id"),
                    wrong_variant_id=option.get("wrong_variant_id"),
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
            "cells": 0,
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": 0,
        "items": len(items_payload),
        "pairs": len(pairs_payload),
        "sentences_created": sentences_created,
        "stubs_created": stubs_created,
    }


def write_table_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    *,
    blueprint_index: int,
    step_id: uuid.UUID,
    sentence_generator=None,
) -> dict:
    """Write (or reuse) one draft exercise for word x rule x step.

    Dispatches by blueprint kind (Phase 4): table-family kinds assemble
    paradigm cells (compound rules from ordered parts); sentence kinds
    additionally persist sentences/segments/blanks with stub creation;
    item kinds persist items/options/pairs (gap/correctError content is
    generative, translation kinds are deterministic)."""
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
    kind = blueprint.get("kind")
    if kind in ITEM_KINDS:
        return _write_item_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator,
        )
    if _rule_is_multiword_construction(db, rule.id):
        # Multiword cells ("he corrido") are assembled from ordered
        # single-token parts, each part a form of its own word (plan §8).
        if kind not in ("table", "wordTransformation", *SENTENCE_TABLE_KINDS):
            raise ValueError(
                f"compound writer supports kinds 'table'/'wordTransformation'/"
                f"'sentenceTransformation'/'variantSelection', blueprint is {kind!r}"
            )
        return _write_compound_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator,
        )
    if kind in SENTENCE_TABLE_KINDS:
        return _write_sentence_table_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator,
        )
    if kind not in ("table", "wordTransformation"):
        raise ValueError(f"writer does not support blueprint kind {kind!r}")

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
    db: Session, word: BaseWord, chosen: list[dict], *, forms_generator=None,
    sentence_generator=None,
) -> dict:
    """Write/reuse draft exercises for every chosen supported triple.

    Supports all Phase 3+4 kinds (WRITER_KINDS). Per-triple failures (no
    assignment yet, incomplete paradigm, missing generator/translation)
    are reported, not fatal — the batch continues with the rest.
    Multiword-construction triples first ensure their parts in the
    background (auxiliary forms + this word's own token), then assemble.
    Sentence-bearing triples persist sentences and create depth-1 stubs
    for missing segment words (§7.2); created exercise dicts carry
    `stubs_created` word ids.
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
        if entry.get("kind") not in WRITER_KINDS:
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
                sentence_generator=sentence_generator,
            )
        except (LookupError, ValueError) as exc:
            # Roll back any partially inserted rows for this triple (e.g.
            # a sentence validated after the exercise row was flushed) so
            # the rest of the batch starts clean. Completed triples are
            # already committed per-exercise.
            db.rollback()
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


def _linked_exercise_ids(db: Session, word_id) -> list:
    """All exercises linked to a word: table-family via the column axis;
    item-family via pairs, item prompt word, target segment, or any
    segment of the item's prompt/correct sentence (frame words count —
    the explorer links exercises the same way)."""
    from models.sentence_segments import SentenceSegment

    ids: list = []

    def _extend(new_ids):
        for eid in new_ids:
            if eid not in ids:
                ids.append(eid)

    _extend([
        r[0] for r in db.query(ExerciseAxis.exercise_id)
        .filter_by(side="column", base_word_id=word_id).all()
    ])
    _extend([
        r[0] for r in db.query(ExercisePair.exercise_id)
        .filter_by(base_word_id=word_id).all()
    ])
    _extend([
        r[0] for r in db.query(ExerciseItem.exercise_id)
        .filter(ExerciseItem.prompt_base_word_id == word_id).all()
    ])
    _extend([
        r[0] for r in db.query(ExerciseItem.exercise_id)
        .join(SentenceSegment, ExerciseItem.target_segment_id == SentenceSegment.id)
        .filter(SentenceSegment.base_word_id == word_id).all()
    ])
    _extend([
        r[0] for r in db.query(ExerciseItem.exercise_id)
        .join(
            SentenceSegment,
            (ExerciseItem.prompt_sentence_id == SentenceSegment.sentence_id)
            | (ExerciseItem.correct_sentence_id == SentenceSegment.sentence_id),
        )
        .filter(SentenceSegment.base_word_id == word_id).all()
    ])
    return ids


def list_word_exercises(db: Session, word: BaseWord) -> dict:
    """Step-5 whole-draft preview, list half: every exercise (draft or
    approved) whose column axis is this word, cheap summary rows only —
    per-exercise cell/part detail is fetched lazily by
    get_word_exercise_detail so list payloads stay small.

    Ordered by rule name, then scenario-step position, then title.
    """
    from sqlalchemy import func

    linked_ids = _linked_exercise_ids(db, word.id)
    rows = (
        db.query(Exercise, GrammarRule.name)
        .join(GrammarRule, GrammarRule.id == Exercise.grammar_rule_id)
        .filter(Exercise.id.in_(linked_ids))
        .order_by(GrammarRule.name, Exercise.position, Exercise.title, Exercise.id)
        .all()
    ) if linked_ids else []
    exercise_ids = [exercise.id for exercise, _name in rows]
    counts_by_exercise = {}
    mixed_by_exercise: dict = {}
    if exercise_ids:
        counts_by_exercise = {
            eid: count
            for eid, count in db.query(
                ExerciseTableCell.exercise_id, func.count(ExerciseTableCell.id)
            )
            .filter(ExerciseTableCell.exercise_id.in_(exercise_ids))
            .group_by(ExerciseTableCell.exercise_id)
            .all()
        }
        # Mixed marker per exercise (same derivation as the detail view):
        # first cell whose parts mix practice modes, labelled in part order.
        modes_by_cell: dict = {}
        for eid, cell_id, mode in (
            db.query(
                ExerciseTableCell.exercise_id,
                ExerciseTableCellPart.cell_id,
                ExerciseTableCellPart.mode,
            )
            .join(
                ExerciseTableCellPart,
                ExerciseTableCellPart.cell_id == ExerciseTableCell.id,
            )
            .filter(ExerciseTableCell.exercise_id.in_(exercise_ids))
            .order_by(
                ExerciseTableCell.exercise_id,
                ExerciseTableCellPart.cell_id,
                ExerciseTableCellPart.part_index,
            )
            .all()
        ):
            if mode:
                modes_by_cell.setdefault((eid, cell_id), []).append(mode)
        for (eid, _cell_id), modes in modes_by_cell.items():
            if eid not in mixed_by_exercise and len(modes) >= 2 and len(set(modes)) > 1:
                mixed_by_exercise[eid] = f"mixed ({' + '.join(modes)})"
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "exercises": [
            {
                "exercise_id": str(exercise.id),
                "grammar_rule_id": str(exercise.grammar_rule_id),
                "rule_name": rule_name,
                "kind": exercise.kind,
                "mixed_label": mixed_by_exercise.get(exercise.id),
                "status": exercise.status,
                "title": exercise.title,
                "scenario_step_id": str(exercise.scenario_step_id),
                "position": exercise.position,
                "cell_count": counts_by_exercise.get(exercise.id, 0),
            }
            for exercise, rule_name in rows
        ],
    }


def get_word_exercise_detail(
    db: Session, word: BaseWord, exercise_id: uuid.UUID
) -> dict:
    """Step-5 whole-draft preview, detail half: one exercise linked to this
    word (column axis), as ordered rows x columns x cell parts.

    Rows follow row-axis position (label from the linked GrammarRuleRow,
    else the axis label); cells follow column-axis position; parts follow
    part_index and carry role/mode/value plus the owning word/form ids
    and the owning word's text when known. Raises LookupError when the
    exercise does not exist or is not linked to this word.
    """
    linked = exercise_id in _linked_exercise_ids(db, word.id)
    exercise = db.get(Exercise, exercise_id) if linked else None
    if exercise is None:
        raise LookupError(
            f"exercise {exercise_id} not found for word {word.text!r}"
        )
    rule = db.get(GrammarRule, exercise.grammar_rule_id)

    row_axes = (
        db.query(ExerciseAxis)
        .filter_by(exercise_id=exercise.id, side="row")
        .order_by(ExerciseAxis.position)
        .all()
    )
    column_axes = (
        db.query(ExerciseAxis)
        .filter_by(exercise_id=exercise.id, side="column")
        .order_by(ExerciseAxis.position)
        .all()
    )
    cells = (
        db.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .all()
    )
    cells_by_pair = {(c.row_axis_id, c.column_axis_id): c for c in cells}
    parts_by_cell: dict = {}
    word_text_by_id: dict = {}
    if cells:
        parts = (
            db.query(ExerciseTableCellPart)
            .filter(ExerciseTableCellPart.cell_id.in_([c.id for c in cells]))
            .order_by(ExerciseTableCellPart.cell_id, ExerciseTableCellPart.part_index)
            .all()
        )
        for part in parts:
            parts_by_cell.setdefault(part.cell_id, []).append(part)
            if part.base_word_id is not None:
                word_text_by_id.setdefault(part.base_word_id, None)
        for wid in [wid for wid, text in word_text_by_id.items() if text is None]:
            owner = db.get(BaseWord, wid)
            word_text_by_id[wid] = owner.text if owner else None

    def _part_payload(part) -> dict:
        return {
            "part_index": part.part_index,
            "role": part.role,
            "mode": part.mode,
            "value": part.value,
            "word_form_id": str(part.word_form_id) if part.word_form_id else None,
            "base_word_id": str(part.base_word_id) if part.base_word_id else None,
            "base_word_text": word_text_by_id.get(part.base_word_id)
            if part.base_word_id
            else None,
            "source_kind": part.source_kind,
        }

    columns = []
    for axis in column_axes:
        owner = db.get(BaseWord, axis.base_word_id) if axis.base_word_id else None
        columns.append(
            {
                "column_axis_id": str(axis.id),
                "position": axis.position,
                "label": axis.label,
                "base_word_id": str(axis.base_word_id) if axis.base_word_id else None,
                "base_word_text": owner.text if owner else None,
            }
        )

    from models.sentences import Sentence as _SentenceModel

    sentence_by_cell = {
        str(cid): tmpl
        for cid, tmpl in db.query(
            ExerciseTableCellSentence.cell_id, _SentenceModel.template
        )
        .join(_SentenceModel, _SentenceModel.id == ExerciseTableCellSentence.sentence_id)
        .filter(
            ExerciseTableCellSentence.cell_id.in_([c.id for c in cells])
        )
        .all()
    } if cells else {}

    rows_out = []
    for axis in row_axes:
        rule_row = (
            db.get(GrammarRuleRow, axis.grammar_rule_row_id)
            if axis.grammar_rule_row_id
            else None
        )
        row_cells = []
        for column_axis in column_axes:
            cell = cells_by_pair.get((axis.id, column_axis.id))
            if cell is None:
                row_cells.append(
                    {
                        "column_axis_id": str(column_axis.id),
                        "cell_id": None,
                        "value": None,
                        "word_form_id": None,
                        "base_word_id": None,
                        "parts": [],
                    }
                )
                continue
            row_cells.append(
                {
                    "column_axis_id": str(column_axis.id),
                    "cell_id": str(cell.id),
                    "translation": cell.translation,
                    "value": cell.value,
                    "word_form_id": str(cell.word_form_id) if cell.word_form_id else None,
                    "base_word_id": str(cell.base_word_id) if cell.base_word_id else None,
                    "sentence": sentence_by_cell.get(str(cell.id)),
                    "parts": [
                        _part_payload(p) for p in parts_by_cell.get(cell.id, [])
                    ],
                }
            )
        rows_out.append(
            {
                "row_axis_id": str(axis.id),
                "position": axis.position,
                "label": (rule_row.label if rule_row else axis.label),
                "grammar_rule_row_id": str(axis.grammar_rule_row_id)
                if axis.grammar_rule_row_id
                else None,
                "cells": row_cells,
            }
        )

    # Item-family payloads (gap/correctError/translations): items with
    # their sentence/options and translation-match pairs.
    from models.sentence_segments import SentenceSegment as _Segment
    from models.sentences import Sentence as _Sentence

    items_out = []
    for item in (
        db.query(ExerciseItem)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseItem.position)
        .all()
    ):
        sentence_text = None
        for sid in (item.prompt_sentence_id, item.correct_sentence_id):
            if sid:
                sent = db.get(_Sentence, sid)
                sentence_text = sent.template if sent else sentence_text
                break
        target_text = None
        if item.target_segment_id:
            seg = db.get(_Segment, item.target_segment_id)
            target_text = seg.text if seg else None
        options_out = []
        for opt in (
            db.query(ExerciseItemOption)
            .filter_by(item_id=item.id)
            .order_by(ExerciseItemOption.position)
            .all()
        ):
            display = opt.text
            if opt.sentence_id:
                sent = db.get(_Sentence, opt.sentence_id)
                display = sent.template if sent else display
            elif opt.wrong_variant_id:
                variant = db.get(SentenceWrongVariant, opt.wrong_variant_id)
                display = variant.wrong_sentence_text if variant else display
            options_out.append({
                "key": opt.option_key, "text": display,
                "is_correct": opt.option_key == item.correct_option_key,
            })
        items_out.append({
            "item_id": str(item.id),
            "position": item.position,
            "prompt_kind": item.prompt_kind,
            "response_kind": item.response_kind,
            "prompt_text": item.prompt_text,
            "sentence": sentence_text,
            "target_text": target_text,
            "answer_text": item.answer_text,
            "correct_option_key": item.correct_option_key,
            "options": options_out,
        })
    pairs_out = [
        {
            "position": pair.position,
            "word_snapshot": pair.word_snapshot,
            "translation_snapshot": pair.translation_snapshot,
        }
        for pair in (
            db.query(ExercisePair)
            .filter_by(exercise_id=exercise.id)
            .order_by(ExercisePair.position)
            .all()
        )
    ]

    # Mixed marker: first cell whose parts mix practice modes, labelled
    # in part order, e.g. "mixed (selection + transformation +
    # transformation)" for pronoun + auxiliary + participle cells.
    mixed_label = None
    for row in rows_out:
        for cell in row["cells"]:
            modes = [p["mode"] for p in cell["parts"] if p.get("mode")]
            if len(modes) >= 2 and len(set(modes)) > 1:
                mixed_label = f"mixed ({' + '.join(modes)})"
                break
        if mixed_label:
            break

    return {
        "exercise_id": str(exercise.id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "grammar_rule_id": str(exercise.grammar_rule_id),
        "rule_name": rule.name if rule else None,
        "kind": exercise.kind,
        "status": exercise.status,
        "mixed_label": mixed_label,
        "title": exercise.title,
        "scenario_step_id": str(exercise.scenario_step_id),
        "position": exercise.position,
        "columns": columns,
        "rows": rows_out,
        "items": items_out,
        "pairs": pairs_out,
    }


def approve_word_drafts(db: Session, word_id: uuid.UUID) -> dict:
    """Approve all draft exercises linked to this word (column axis for
    table-family; pairs/items/sentence segments for item-family)."""
    linked_ids = _linked_exercise_ids(db, word_id)
    exercise_ids = [
        row[0]
        for row in db.query(Exercise.id)
        .filter(Exercise.id.in_(linked_ids), Exercise.status == "draft")
        .all()
    ] if linked_ids else []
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
