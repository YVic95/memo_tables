"""Read and validate rule-scoped exercise-template data."""

import copy
import hashlib
import re
from difflib import SequenceMatcher
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from graphs.exercise_template_models import mixed_kind_label, mixed_parts_label
from models.base_words import BaseWord
from models.canonical_rules import CanonicalRule
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from services.lesson_rule_mapping import _read_markdown
from services.language_profiles import get_profile


MAX_STEP_EXCERPT_CHARS = 12_000
_STEP_HEADING = re.compile(r"^#{1,6}\s+Step\s+(\d+)\b", re.IGNORECASE)


def extract_step_excerpt(markdown: str, step_number: int, *, max_chars: int = MAX_STEP_EXCERPT_CHARS) -> dict:
    """Extract one numbered step heading through the line before the next step."""
    lines = markdown.splitlines()
    start = next(
        (index for index, line in enumerate(lines)
         if (match := _STEP_HEADING.match(line)) and int(match.group(1)) == step_number),
        None,
    )
    if start is None:
        return {"text": None, "status": "step_heading_not_found", "truncated": False}
    end = next(
        (index for index in range(start + 1, len(lines)) if _STEP_HEADING.match(lines[index])),
        len(lines),
    )
    excerpt = "\n".join(lines[start:end]).strip()
    truncated = len(excerpt) > max_chars
    if truncated:
        excerpt = excerpt[:max_chars].rstrip() + "\n\n[Step excerpt truncated for agent context.]"
    return {"text": excerpt, "status": "available", "truncated": truncated}


def get_rule_context(db: Session, rule_id: UUID) -> dict:
    rule = db.get(GrammarRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found.")
    canonical = db.get(CanonicalRule, rule.canonical_rule_id)
    target = db.get(Language, rule.language_id)
    native = db.get(Language, canonical.native_language_id) if canonical else None
    category = db.get(WordCategory, rule.word_category_id)
    language_profile = get_profile(db, rule.language_id)

    rows = (
        db.query(GrammarRuleRow)
        .filter(GrammarRuleRow.grammar_rule_id == rule.id)
        .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
        .all()
    )
    component_rules = (
        db.query(GrammarRule, WordCategory)
        .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
        .join(GrammarRuleRow, GrammarRuleRow.grammar_rule_id == GrammarRule.id)
        .filter(
            GrammarRule.language_id == rule.language_id,
            WordCategory.slug == "verb",
        )
        .distinct()
        .order_by(GrammarRule.name)
        .limit(100)
        .all()
    )
    assignments = (
        db.query(WordRuleAssignment)
        .filter(WordRuleAssignment.grammar_rule_id == rule.id)
        .all()
    )
    words = []
    for assignment in assignments[:30]:
        word = db.get(BaseWord, assignment.base_word_id)
        if word is None:
            continue
        forms = (
            db.query(WordForm)
            .filter(WordForm.word_rule_assignment_id == assignment.id)
            .order_by(WordForm.id)
            .limit(30)
            .all()
        )
        words.append({"word": word.text, "forms": [form.form for form in forms]})

    linked_steps = (
        db.query(VideoScenarioStep, VideoScenario)
        .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
        .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
        .filter(GrammarRuleVideoScenarioStep.grammar_rule_id == rule.id)
        .order_by(VideoScenario.lesson_order, VideoScenarioStep.step_number)
        .limit(50)
        .all()
    )
    markdown_cache: dict[UUID, tuple[str | None, str]] = {}
    linked_lesson_context = []
    for step, scenario in linked_steps:
        if scenario.id not in markdown_cache:
            try:
                markdown_cache[scenario.id] = (_read_markdown(db, scenario), "available")
            except Exception:
                # Rule guidance can still be reviewed from structured rule/step data
                # when a legacy lesson has no readable private Markdown asset.
                markdown_cache[scenario.id] = (None, "markdown_unavailable")
        markdown, markdown_status = markdown_cache[scenario.id]
        excerpt = (
            extract_step_excerpt(markdown, step.step_number)
            if markdown is not None
            else {"text": None, "status": markdown_status, "truncated": False}
        )
        linked_lesson_context.append({
            "lesson": scenario.name,
            "lesson_order": scenario.lesson_order,
            "step_number": step.step_number,
            "title": step.title,
            "description": step.description,
            "scenario_excerpt": excerpt["text"],
            "scenario_excerpt_status": excerpt["status"],
            "scenario_excerpt_truncated": excerpt["truncated"],
        })
    return {
        "grammar_rule": {
            "id": str(rule.id),
            "name": rule.name,
            "description": rule.description,
            "word_category": category.name if category else None,
            "canonical_name": canonical.name if canonical else None,
            "canonical_description": canonical.description if canonical else None,
            "language_pair": {
                "native_language": native.name if native else None,
                "native_language_code": native.code if native else None,
                "target_language": target.name if target else None,
                "target_language_code": target.code if target else None,
            },
            "word_subtypes": {
                slug: sorted(tags)
                for slug, tags in language_profile.word_subtypes.items()
            },
            "language_profile": {
                "pattern_guidance": language_profile.pattern_guidance,
                "word_subtypes": {
                    slug: sorted(tags)
                    for slug, tags in language_profile.word_subtypes.items()
                },
                "reflexive_pronoun_by_person": language_profile.reflexive_pronoun_by_person,
                "reflexive_lemma_suffixes": language_profile.reflexive_lemma_suffixes,
                "lemma_form_note": language_profile.lemma_form_note,
            },
            "available_component_rules": [
                {"id": str(component.id), "name": component.name,
                 "description": component.description}
                for component, _component_category in component_rules
            ],
            "table_rows": [
                {"label": row.label, "description": row.description,
                 "table_no": row.table_no, "position": row.position}
                for row in rows
            ],
            "assigned_words_and_forms": words,
            "linked_lesson_steps": linked_lesson_context,
        },
    }


def validate_blueprint_component_rules(db: Session, rule_id: UUID, blueprint) -> None:
    """Check explicit sourceRuleId references on decomposed example parts."""
    rule = db.get(GrammarRule, rule_id)
    if rule is None:
        raise ValueError("Grammar rule not found")
    example = getattr(blueprint, "example", None)
    found: set[UUID] = set()

    def visit(value):
        if isinstance(value, dict):
            parts = value.get("parts")
            if isinstance(parts, list):
                for part in parts:
                    if not isinstance(part, dict):
                        continue
                    raw = part.get("sourceRuleId") or part.get("ruleId")
                    if raw:
                        try:
                            found.add(UUID(str(raw)))
                        except ValueError:
                            raise ValueError(f"Invalid sourceRuleId on blueprint part: {raw!r}") from None
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(example)
    if not found:
        return
    referenced = {
        referenced_rule.id: referenced_rule
        for referenced_rule in db.query(GrammarRule).filter(GrammarRule.id.in_(found)).all()
    }
    for source_id in found:
        source_rule = referenced.get(source_id)
        if source_rule is None or source_rule.language_id != rule.language_id or source_id == rule.id:
            raise ValueError(f"sourceRuleId {source_id} must reference a different rule in the same target language")


def list_word_types(db: Session) -> list[dict]:
    rows = db.query(WordCategory.name, WordCategory.slug).order_by(WordCategory.name).all()
    return [{"slug": slug, "name": name} for name, slug in rows]


def list_rules(db: Session) -> list[dict]:
    # Use explicit aliases for the target/native language roles.
    from sqlalchemy.orm import aliased
    target_language = aliased(Language)
    native_language = aliased(Language)
    rows = (
        db.query(GrammarRule, CanonicalRule, target_language, native_language,
                 WordCategory, GrammarRuleExerciseTemplate)
        .join(CanonicalRule, GrammarRule.canonical_rule_id == CanonicalRule.id)
        .join(target_language, target_language.id == GrammarRule.language_id)
        .join(native_language, native_language.id == CanonicalRule.native_language_id)
        .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
        .outerjoin(GrammarRuleExerciseTemplate,
                   GrammarRuleExerciseTemplate.grammar_rule_id == GrammarRule.id)
        .order_by(native_language.name, target_language.name, GrammarRule.name)
        .all()
    )
    result = []
    for rule, canonical, target, native, category, saved in rows:
        data = saved.template if saved else None
        priorities = {}
        mixed_labels = {}
        if isinstance(data, dict):
            priorities = {
                item.get("kind"): item.get("priority")
                for item in data.get("exercise_blueprints", [])
                if isinstance(item, dict)
            }
            for item in data.get("exercise_blueprints", []):
                if not isinstance(item, dict) or not item.get("kind"):
                    continue
                item_table = ((item.get("example") or {}).get("table") or {}) if isinstance(item.get("example"), dict) else {}
                # Mode-mix (per-part selection/transformation) takes
                # precedence over slot-kind mix: e.g. a wordTransformation
                # blueprint whose cells decompose into
                # selection + transformation + transformation parts.
                label = mixed_parts_label(item_table) or mixed_kind_label(
                    item_table.get("kinds") if isinstance(item_table, dict) else None,
                    item_table.get("cells") if isinstance(item_table, dict) else None,
                    item.get("blueprint"),
                )
                if label:
                    mixed_labels[item["kind"]] = label
        result.append({
            "id": str(rule.id), "name": rule.name, "description": rule.description,
            "canonical_name": canonical.name, "category": category.name,
            "native_language": native.name, "target_language": target.name,
            "has_template": bool(data and data.get("exercise_blueprints")),
            "version": saved.version if saved else None,
            "priorities": priorities,
            "mixed_labels": mixed_labels,
        })
    return result


def accepted_template_context(db: Session, rule_id: UUID) -> list[dict]:
    """Return approved blueprints as compact references for later AI requests."""
    saved = (
        db.query(GrammarRuleExerciseTemplate)
        .filter(GrammarRuleExerciseTemplate.grammar_rule_id == rule_id)
        .one_or_none()
    )
    if not saved or not isinstance(saved.template, dict):
        return []
    accepted = []
    for blueprint in saved.template.get("exercise_blueprints", []):
        if not isinstance(blueprint, dict):
            continue
        accepted.append({
            key: blueprint.get(key)
            for key in (
                "kind", "priority", "word_types", "rationale", "blueprint", "sources",
                "example", "annotations", "image_hints",
            )
        })
        accepted[-1]["uploaded_image_references"] = [
            {key: asset.get(key) for key in ("target_pointer", "content_type", "file_name")}
            for asset in blueprint.get("image_assets", [])
            if isinstance(asset, dict)
        ]
    return accepted


def _seeded_key(seed: str, value: str) -> str:
    return hashlib.sha256(f"{seed}|{value}".encode()).hexdigest()


def _part_options(correct: str, candidates: list[str], seed: str, *, limit: int = 3) -> list[str]:
    pool = sorted({candidate for candidate in candidates if candidate != correct})
    pool.sort(key=lambda value: _seeded_key(seed, value))
    options = pool[: limit - 1] + [correct]
    options.sort(key=lambda value: _seeded_key(f"order|{seed}", value))
    return options


def _sanitize_axis(entries: list) -> list | None:
    cleaned = copy.deepcopy(entries)
    for entry in cleaned:
        if not isinstance(entry, dict):
            continue
        label = entry.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.split()) > 4:
            return None
        translation = entry.get("translation")
        if isinstance(translation, str) and len(translation.split()) > 4:
            entry.pop("translation", None)
    return cleaned


def _source_slot_grid(source_example: dict, source_kind: str | None = None) -> dict | None:
    """Normalize a legacy flat or nested source grid to per-intersection slot data."""
    table = source_example.get("table") if isinstance(source_example, dict) else None
    if not isinstance(table, dict):
        return None
    rows = table.get("rows") or []
    columns = table.get("columns") or []
    cells = table.get("cells") or []
    if not rows or not columns or not cells:
        return None
    row_ids = [row.get("id") for row in rows if isinstance(row, dict)]
    column_ids = [column.get("id") for column in columns if isinstance(column, dict)]
    if len(row_ids) != len(rows) or len(column_ids) != len(columns):
        return None
    clean_rows = _sanitize_axis(rows)
    clean_columns = _sanitize_axis(columns)
    if clean_rows is None or clean_columns is None:
        return None
    source_base_words = table.get("baseWords") if isinstance(table.get("baseWords"), list) else None
    if source_base_words and len(source_base_words) == len(columns):
        base_words_out = copy.deepcopy(source_base_words)
    else:
        labels = [str(column.get("label", "")).strip() for column in columns]
        if not labels or any(not label or len(label.split()) != 1 for label in labels) or len(set(labels)) != len(labels):
            return None
        base_words_out = labels
    column_index = {column_id: position for position, column_id in enumerate(column_ids)}

    nested = bool(cells) and all(isinstance(row, list) for row in cells)
    kinds = table.get("kinds") if nested and isinstance(table.get("kinds"), list) else []
    slot_index = kinds.index(source_kind) if source_kind in kinds else 0
    grid: list[list[dict]] = []
    indexed: dict[tuple[int, int], dict] = {}
    if nested:
        if len(cells) != len(rows) or any(not isinstance(row, list) or len(row) != len(columns) for row in cells):
            return None
        for r, row_cells in enumerate(cells):
            grid_row = []
            for c, cell in enumerate(row_cells):
                if not isinstance(cell, dict):
                    return None
                values = cell.get("value") if isinstance(cell.get("value"), list) else []
                slots = cell.get("slots") if isinstance(cell.get("slots"), list) else []
                if slot_index >= len(values) or slot_index >= len(slots) or not isinstance(slots[slot_index], dict):
                    return None
                slot = slots[slot_index]
                # Per-part sources store one token per slot (value list = the
                # form's tokens); by-kind combined sources repeat the whole
                # form per slot. Re-join per-part tokens into the full form.
                per_part = (
                    len(values) == len(kinds)
                    and len(set(values)) == len(values)
                    and all(
                        isinstance(s, dict) and len(str(s.get("value", "")).split()) == 1
                        for s in slots
                    )
                )
                # Effective sentence: table-level sentences[sentenceIndex]
                # (canonical), then legacy inline slot/cell sentence.
                effective_sentence = None
                sentence_index = slot.get("sentenceIndex")
                shared = table.get("sentences") if isinstance(table.get("sentences"), list) else []
                if (
                    isinstance(sentence_index, int) and not isinstance(sentence_index, bool)
                    and 0 <= sentence_index < len(shared) and isinstance(shared[sentence_index], list)
                ):
                    effective_sentence = shared[sentence_index]
                elif isinstance(slot.get("sentence"), list):
                    effective_sentence = slot["sentence"]
                elif isinstance(cell.get("sentence"), list):
                    effective_sentence = cell["sentence"]
                item = {
                    "value": " ".join(values) if per_part else values[slot_index],
                    "sentence": copy.deepcopy(effective_sentence) if isinstance(effective_sentence, list) else None,
                    "translation": cell.get("translation") if isinstance(cell.get("translation"), str) else None,
                    "baseWordIndex": slot.get("baseWordIndex", column_index[column_ids[c]]),
                    # Source per-part specs (roles/baseWords per token) are
                    # preserved for derivation of compound multi-part cells.
                    "parts": copy.deepcopy(slot.get("parts")) if isinstance(slot.get("parts"), list) else None,
                }
                grid_row.append(item)
                indexed[(r, c)] = item
            grid.append(grid_row)
    else:
        by_pair = {}
        for cell in cells:
            if not isinstance(cell, dict) or cell.get("rowId") not in row_ids or cell.get("columnId") not in column_ids:
                return None
            by_pair[(cell["rowId"], cell["columnId"])] = cell
        if len(by_pair) != len(cells) or set(by_pair) != {(r, c) for r in row_ids for c in column_ids}:
            return None
        for r, row_id in enumerate(row_ids):
            grid_row = []
            for c, column_id in enumerate(column_ids):
                cell = by_pair[(row_id, column_id)]
                item = {
                    "value": cell.get("value"),
                    "sentence": copy.deepcopy(cell.get("sentence")) if isinstance(cell.get("sentence"), list) else None,
                    "translation": cell.get("translation") if isinstance(cell.get("translation"), str) else None,
                    "baseWordIndex": cell.get("baseWordIndex", column_index[column_id]),
                    "parts": copy.deepcopy(cell.get("parts")) if isinstance(cell.get("parts"), list) else None,
                }
                grid_row.append(item)
                indexed[(r, c)] = item
            grid.append(grid_row)
    return {
        "rows": clean_rows,
        "columns": clean_columns,
        "baseWords": base_words_out,
        "grid": grid,
        "indexed": indexed,
        "row_count": len(rows),
        "column_count": len(columns),
    }


def _grid_tokens(grid: list[list[dict]]) -> list[list[list[str]]] | None:
    tokens_grid = []
    for row in grid:
        token_row = []
        for item in row:
            value = item["value"]
            tokens = str(value).split() if isinstance(value, str) else []
            if not tokens or len(tokens) > 5:
                return None
            token_row.append(tokens)
        tokens_grid.append(token_row)
    return tokens_grid


def _roles_for(tokens: list[str], reflexive_pronouns: set[str]) -> list[str]:
    if len(tokens) >= 2 and tokens[0].casefold() in reflexive_pronouns:
        return ["pronoun"] + ["verb"] * (len(tokens) - 1)
    return ["form"] * len(tokens)


def _transformation_base(base_word: str, reflexive: bool, lemma_suffixes: tuple[str, ...] = ()) -> str:
    word = str(base_word).strip()
    if reflexive:
        for suffix in sorted(lemma_suffixes, key=len, reverse=True):
            if word.casefold().endswith(suffix):
                return word[:-len(suffix)]
    return word


def _build_parts(tokens, modes, *, grid_tokens, r, c, seed_kind, base_index, reflexive_pronouns, base_word=None, source_parts=None):
    parts = []
    roles = _roles_for(tokens, reflexive_pronouns)
    for index, token in enumerate(tokens):
        mode = modes[index]
        # Preserve the source template's per-part role/baseWord when the
        # source slot carried parts (compound cells: auxiliary part baseWord
        # differs from the participle part's) — derivation must not collapse
        # every transformation part onto the column base word.
        src = (
            source_parts[index]
            if isinstance(source_parts, list) and index < len(source_parts)
            and isinstance(source_parts[index], dict)
            else {}
        )
        part: dict = {
            "index": index,
            "role": src.get("role") or roles[index],
            "value": token,
            "mode": mode,
        }
        part_base_word = src.get("baseWord") or base_word
        if mode == "selection":
            candidates = [
                grid_tokens[other_r][c][index]
                for other_r in range(len(grid_tokens))
                if other_r != r and len(grid_tokens[other_r][c]) > index
            ]
            if part["role"] == "pronoun":
                candidates += sorted(reflexive_pronouns)
            options = _part_options(token, candidates, f"{seed_kind}|{r}|{c}|{index}")
            if len(options) < 2:
                return None
            part["options"] = options
        else:
            part["baseWordIndex"] = base_index
            if part_base_word:
                part["baseWord"] = part_base_word
        parts.append(part)
    return parts


def _expand_sentence_blanks(sentence, part_count, id_prefix):
    if not isinstance(sentence, list):
        return None
    blanks = [s for s in sentence if isinstance(s, dict) and s.get("kind") == "blank"]
    if len(blanks) == part_count and {b.get("partIndex") for b in blanks} == set(range(part_count)):
        remapped = []
        for segment in sentence:
            if isinstance(segment, dict) and segment.get("kind") == "blank":
                remapped.append({
                    "kind": "blank",
                    "id": f"{id_prefix}-p{segment['partIndex']}",
                    "partIndex": segment["partIndex"],
                })
            elif isinstance(segment, dict):
                remapped.append(copy.deepcopy(segment))
        return remapped
    if len(blanks) != 1:
        return None
    segments = []
    expanded = False
    for segment in sentence:
        if isinstance(segment, dict) and segment.get("kind") == "blank":
            if expanded:
                continue
            expanded = True
            for index in range(part_count):
                segments.append({"kind": "blank", "id": f"{id_prefix}-p{index}", "partIndex": index})
        elif isinstance(segment, dict):
            segments.append(copy.deepcopy(segment))
    return segments if expanded else None


def _nested_table(source: dict, kinds: list[str], cells_2d: list[list[dict]], sentences: list | None = None) -> dict:
    table = {
        "rows": source["rows"],
        "columns": source["columns"],
        "baseWords": source["baseWords"],
        "kinds": kinds,
        "cells": cells_2d,
    }
    if sentences is not None:
        table["sentences"] = sentences
    return {"table": table}


def derive_grid_example(source_example: dict, kind: str, source_kind: str | None = None, *, reflexive_pronouns: set[str] | None = None, reflexive_lemma_suffixes: tuple[str, ...] = ()) -> dict | None:
    """Build a nested variantSelection/wordTransformation example from a completed source grid."""
    if kind not in {"variantSelection", "wordTransformation"}:
        return None
    reflexive_pronouns = reflexive_pronouns or set()
    source = _source_slot_grid(source_example, source_kind)
    if source is None:
        return None
    tokens_grid = _grid_tokens(source["grid"])
    if tokens_grid is None:
        return None
    if kind == "wordTransformation" and any(
        len(tokens) > 1 and tokens[0].casefold() not in reflexive_pronouns
        for row in tokens_grid for tokens in row
    ):
        return None
    # Reflexive/compound multiword cells decompose by part: kinds aligns
    # with parts (pronoun part first, then one slot per remaining part),
    # not with whole-phrase slots. Covers two-word pronoun+verb and
    # three-word pronoun+auxiliary+participle forms.
    token_counts = {len(tokens) for row in tokens_grid for tokens in row}
    reflexive_mixed = (
        len(token_counts) == 1
        and next(iter(token_counts)) >= 2
        and all(
            tokens[0].casefold() in reflexive_pronouns
            for row in tokens_grid for tokens in row
        )
    )
    if len(token_counts) > 1:
        return None
    if reflexive_mixed:
        part_count = next(iter(token_counts))
        mixed_kinds = (
            ["variantSelection"] * part_count
            if kind == "variantSelection"
            else ["variantSelection"] + ["wordTransformation"] * (part_count - 1)
        )
        cells_2d = []
        for r, row in enumerate(source["grid"]):
            cell_row = []
            for c, item in enumerate(row):
                tokens = tokens_grid[r][c]
                base_word_value = source["baseWords"][item["baseWordIndex"]] if item["baseWordIndex"] < len(source["baseWords"]) else ""
                stem = _transformation_base(base_word_value, True, reflexive_lemma_suffixes)
                modes = ["selection"] * part_count if kind == "variantSelection" else ["selection"] + ["transformation"] * (part_count - 1)
                all_parts = _build_parts(tokens, modes, grid_tokens=tokens_grid, r=r, c=c,
                                         seed_kind=kind, base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns, base_word=stem,
                                         source_parts=item.get("parts"))
                if all_parts is None:
                    return None
                slots = []
                for part_index, part in enumerate(all_parts):
                    slot_part = {**part, "index": 0}
                    slot = {"kind": mixed_kinds[part_index], "value": part["value"],
                            "baseWordIndex": item["baseWordIndex"], "parts": [slot_part]}
                    slots.append(slot)
                cell_row.append({"value": list(tokens), "slots": slots})
            cells_2d.append(cell_row)
        return _nested_table(source, mixed_kinds, cells_2d)

    cells_2d = []
    sentences_out: list = []
    for r, row in enumerate(source["grid"]):
        cell_row = []
        for c, item in enumerate(row):
            tokens = tokens_grid[r][c]
            if kind == "variantSelection":
                modes = ["selection"] * len(tokens)
            else:
                modes = ["transformation"] * len(tokens)
            base_word_value = source["baseWords"][item["baseWordIndex"]] if item["baseWordIndex"] < len(source["baseWords"]) else ""
            parts = _build_parts(tokens, modes, grid_tokens=tokens_grid, r=r, c=c,
                                 seed_kind=kind, base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns,
                                 base_word=_transformation_base(base_word_value, False))
            if parts is None:
                return None
            slot: dict = {"kind": kind, "value": item["value"], "baseWordIndex": item["baseWordIndex"], "parts": parts}
            if kind == "variantSelection" and item["sentence"] is not None:
                sentence = _expand_sentence_blanks(item["sentence"], len(parts), f"blank-{r}-{c}")
                if sentence is None:
                    return None
                slot["sentenceIndex"] = len(sentences_out)
                sentences_out.append(sentence)
            cell: dict = {"value": [item["value"]], "slots": [slot]}
            cell_row.append(cell)
        cells_2d.append(cell_row)
    return _nested_table(source, [kind], cells_2d, sentences_out or None)


def _both_blanks_sentence(sentence, tokens, id_prefix):
    """Sentence with one blank per token part, left to right.

    Existing blanks become their part's blank; a visible word equal to a part
    token becomes that part's blank; missing parts are inserted after the
    subject segment. Returns None when the sentence has no blank at all.
    """
    if not isinstance(sentence, list):
        return None
    segments = []
    emitted: set[int] = set()
    saw_blank = False
    for segment in sentence:
        if isinstance(segment, dict) and segment.get("kind") == "blank":
            saw_blank = True
            index = segment.get("partIndex", 0)
            if not isinstance(index, int) or not 0 <= index < len(tokens) or index in emitted:
                continue
            emitted.add(index)
            segments.append({"kind": "blank", "id": f"{id_prefix}-p{index}", "partIndex": index})
            continue
        if isinstance(segment, dict) and segment.get("kind") == "word":
            text = str(segment.get("text", "")).strip().strip(".,").casefold()
            matches = [i for i, token in enumerate(tokens) if str(token).casefold() == text and i not in emitted]
            if matches:
                index = matches[0]
                emitted.add(index)
                saw_blank = True
                segments.append({"kind": "blank", "id": f"{id_prefix}-p{index}", "partIndex": index})
                continue
        segments.append(copy.deepcopy(segment))
    if not saw_blank:
        return None
    missing = [i for i in range(len(tokens)) if i not in emitted]
    for offset, index in enumerate(missing):
        segments.insert(1 + offset, {"kind": "blank", "id": f"{id_prefix}-p{index}", "partIndex": index})
    return segments


def derive_combined_sentence_example(source_example: dict, source_kind: str | None = None, *, reflexive_pronouns: set[str] | None = None, reflexive_lemma_suffixes: tuple[str, ...] = ()) -> dict | None:
    """Combine a saved sentence grid into sentenceTransformation + variantSelection slots per cell."""
    reflexive_pronouns = reflexive_pronouns or set()
    source = _source_slot_grid(source_example, source_kind or "sentenceTransformation")
    if source is None:
        return None
    tokens_grid = _grid_tokens(source["grid"])
    if tokens_grid is None:
        return None
    if any(len(tokens) > 1 and tokens[0].casefold() not in reflexive_pronouns
           for row in tokens_grid for tokens in row):
        return None
    _token_counts = {len(tokens) for row in tokens_grid for tokens in row}
    if len(_token_counts) == 1 and next(iter(_token_counts)) >= 2:
        # Per-part mixed sentence blueprint: kinds align with parts
        # (pronoun = variantSelection, each remaining part =
        # sentenceTransformation) and every slot sentence blanks all
        # parts left-to-right. Covers pronoun+auxiliary+participle too.
        part_count = next(iter(_token_counts))
        cells_2d = []
        sentences_out: list = []
        for r, row in enumerate(source["grid"]):
            cell_row = []
            for c, item in enumerate(row):
                if item["sentence"] is None:
                    return None
                tokens = tokens_grid[r][c]
                base_word_value = source["baseWords"][item["baseWordIndex"]] if item["baseWordIndex"] < len(source["baseWords"]) else ""
                stem = _transformation_base(base_word_value, True, reflexive_lemma_suffixes)
                transform_modes = ["selection"] + ["transformation"] * (part_count - 1)
                all_parts = _build_parts(tokens, transform_modes, grid_tokens=tokens_grid, r=r, c=c,
                                         seed_kind="sentenceTransformation", base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns,
                                         base_word=stem, source_parts=item.get("parts"))
                if all_parts is None:
                    return None
                select_parts = _build_parts(tokens, ["selection"] * part_count, grid_tokens=tokens_grid, r=r, c=c,
                                            seed_kind="variantSelection", base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns,
                                            base_word=stem, source_parts=item.get("parts"))
                if select_parts is None:
                    return None
                # One common sentence per cell at table level; every part
                # slot references it by sentenceIndex (all blanks inside).
                shared_sentence = _both_blanks_sentence(item["sentence"], tokens, f"blank-{r}-{c}")
                if shared_sentence is None:
                    return None
                sentence_index = len(sentences_out)
                sentences_out.append(shared_sentence)
                slots = [{
                    "kind": "variantSelection", "value": tokens[0],
                    "baseWordIndex": item["baseWordIndex"], "parts": [{**select_parts[0], "index": 0}],
                    "sentenceIndex": sentence_index,
                }]
                for part_index in range(1, part_count):
                    slots.append({
                        "kind": "sentenceTransformation", "value": tokens[part_index],
                        "baseWordIndex": item["baseWordIndex"],
                        "parts": [{**all_parts[part_index], "index": 0}],
                        "sentenceIndex": sentence_index,
                    })
                cell: dict = {"value": list(tokens), "slots": slots}
                if item["translation"]:
                    cell["translation"] = item["translation"]
                cell_row.append(cell)
            cells_2d.append(cell_row)
        return _nested_table(
            source,
            ["variantSelection"] + ["sentenceTransformation"] * (part_count - 1),
            cells_2d, sentences_out,
        )

    cells_2d = []
    sentences_out: list = []
    for r, row in enumerate(source["grid"]):
        cell_row = []
        for c, item in enumerate(row):
            if item["sentence"] is None:
                return None
            tokens = tokens_grid[r][c]
            reflexive = len(tokens) >= 2 and tokens[0].casefold() in reflexive_pronouns
            transform_modes = ["selection" if reflexive and i == 0 else "transformation" for i in range(len(tokens))]
            base_word_value = source["baseWords"][item["baseWordIndex"]] if item["baseWordIndex"] < len(source["baseWords"]) else ""
            transform_parts = _build_parts(tokens, transform_modes, grid_tokens=tokens_grid, r=r, c=c,
                                           seed_kind="sentenceTransformation", base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns,
                                            base_word=_transformation_base(base_word_value, reflexive, reflexive_lemma_suffixes),
                                           source_parts=item.get("parts"))
            select_parts = _build_parts(tokens, ["selection"] * len(tokens), grid_tokens=tokens_grid, r=r, c=c,
                                        seed_kind="variantSelection", base_index=item["baseWordIndex"], reflexive_pronouns=reflexive_pronouns,
                                        source_parts=item.get("parts"))
            if transform_parts is None or select_parts is None:
                return None
            # One common sentence per cell at table level; both whole-form
            # slots reference it by the same sentenceIndex.
            shared_sentence = _expand_sentence_blanks(item["sentence"], len(tokens), f"blank-{r}-{c}")
            if shared_sentence is None:
                return None
            sentence_index = len(sentences_out)
            sentences_out.append(shared_sentence)
            slot_t = {"kind": "sentenceTransformation", "value": item["value"],
                      "baseWordIndex": item["baseWordIndex"], "parts": transform_parts, "sentenceIndex": sentence_index}
            slot_v = {"kind": "variantSelection", "value": item["value"],
                      "baseWordIndex": item["baseWordIndex"], "parts": select_parts, "sentenceIndex": sentence_index}
            cell: dict = {"value": [item["value"], item["value"]], "slots": [slot_t, slot_v]}
            if item["translation"]:
                cell["translation"] = item["translation"]
            cell_row.append(cell)
        cells_2d.append(cell_row)
    return _nested_table(source, ["sentenceTransformation", "variantSelection"], cells_2d, sentences_out)


def convert_to_both_blanks_sentence_example(source_example: dict) -> dict | None:
    """Convert per-part sentence slots to both-blanks sentences, guessed left to right.

    Each slot's sentence currently shows the other word part; replace that
    visible token with a blank for its part so every slot sentence in a cell
    contains one blank per part (partIndex 0..n-1), answered part by part.
    """
    table = source_example.get("table") if isinstance(source_example, dict) else None
    if not isinstance(table, dict) or not _is_nested_cells(table.get("cells")):
        return None
    kinds = table.get("kinds") or []
    if len(kinds) < 2:
        return None
    converted = copy.deepcopy(source_example)
    new_table = converted["table"]
    shared = new_table.get("sentences") if isinstance(new_table.get("sentences"), list) else []
    sentences_out: list = []
    for r, row in enumerate(new_table["cells"]):
        for c, cell in enumerate(row):
            tokens = cell.get("value") if isinstance(cell.get("value"), list) else []
            if len(tokens) != len(kinds):
                return None
            if any(
                not isinstance(slot, dict) or slot.get("value") != tokens[si]
                for si, slot in enumerate(cell.get("slots") or [])
            ):
                return None
            converted_frames: list[list[dict]] = []
            for si, slot in enumerate(cell.get("slots") or []):
                # Effective sentence: table-level index, else legacy inline.
                sentence = None
                sidx = slot.get("sentenceIndex")
                if isinstance(sidx, int) and not isinstance(sidx, bool) and 0 <= sidx < len(shared) and isinstance(shared[sidx], list):
                    sentence = shared[sidx]
                elif isinstance(slot.get("sentence"), list):
                    sentence = slot["sentence"]
                elif isinstance(cell.get("sentence"), list):
                    sentence = cell["sentence"]
                if sentence is None:
                    continue
                segments = []
                for segment in sentence:
                    if isinstance(segment, dict) and segment.get("kind") == "blank":
                        segments.append({
                            "kind": "blank",
                            "id": f"blank-{r}-{c}-p{si}",
                            "partIndex": si,
                        })
                        continue
                    if isinstance(segment, dict) and segment.get("kind") == "word":
                        text = str(segment.get("text", "")).strip().strip(".,").casefold()
                        others = [i for i, token in enumerate(tokens)
                                  if i != si and str(token).casefold() == text]
                        if others:
                            segments.append({
                                "kind": "blank",
                                "id": f"blank-{r}-{c}-p{others[0]}",
                                "partIndex": others[0],
                            })
                            continue
                    segments.append(copy.deepcopy(segment))
                blanks = [s for s in segments if s.get("kind") == "blank"]
                if len(blanks) != len(tokens) or {b.get("partIndex") for b in blanks} != set(range(len(tokens))):
                    return None
                converted_frames.append(segments)
            if not converted_frames:
                continue
            # All slots in the cell must describe the same both-blanks
            # frame (modulo blank IDs); store it once at table level.
            def _frame_key(segments):
                return tuple((s.get("kind"), s.get("text"), s.get("partIndex")) for s in segments if isinstance(s, dict))
            if len({_frame_key(f) for f in converted_frames}) != 1:
                return None
            sentence_index = len(sentences_out)
            sentences_out.append(converted_frames[0])
            for si, slot in enumerate(cell.get("slots") or []):
                if isinstance(slot.get("sentence"), list) or isinstance(slot.get("sentenceIndex"), int):
                    slot.pop("sentence", None)
                    slot["sentenceIndex"] = sentence_index
    if sentences_out:
        new_table["sentences"] = sentences_out
    else:
        new_table.pop("sentences", None)
    return converted


def _is_nested_cells(cells: object) -> bool:
    return isinstance(cells, list) and bool(cells) and all(isinstance(row, list) for row in cells)


def nest_grid_example(source_example: dict, source_kind: str | None = None, *, reflexive_pronouns: set[str] | None = None, reflexive_lemma_suffixes: tuple[str, ...] = ()) -> dict | None:
    """Convert a completed source grid (flat or nested) to the nested table shape."""
    reflexive_pronouns = reflexive_pronouns or set()
    source = _source_slot_grid(source_example, source_kind)
    if source is None:
        return None
    tokens_grid = _grid_tokens(source["grid"])
    if tokens_grid is None:
        return None
    cells_2d = []
    for r, row in enumerate(source["grid"]):
        cell_row = []
        for c, item in enumerate(row):
            tokens = tokens_grid[r][c]
            roles = _roles_for(tokens, reflexive_pronouns)
            reflexive = len(tokens) >= 2 and tokens[0].casefold() in reflexive_pronouns
            base_word_value = source["baseWords"][item["baseWordIndex"]] if item["baseWordIndex"] < len(source["baseWords"]) else ""
            stem = _transformation_base(base_word_value, reflexive, reflexive_lemma_suffixes)
            source_parts = item.get("parts") if isinstance(item.get("parts"), list) else []
            nest_parts = []
            for i, token in enumerate(tokens):
                src = source_parts[i] if i < len(source_parts) and isinstance(source_parts[i], dict) else {}
                if reflexive and i == 0:
                    nest_parts.append({
                        "index": i, "role": "pronoun", "value": token, "mode": "selection",
                        "options": _part_options(token, sorted(reflexive_pronouns), f"table|{r}|{c}|{i}"),
                    })
                else:
                    nest_parts.append({
                        "index": i, "role": src.get("role") or roles[i], "value": token,
                        "mode": src.get("mode") or "transformation",
                        "baseWordIndex": item["baseWordIndex"], "baseWord": src.get("baseWord") or stem,
                    })
            slot = {
                "kind": "table",
                "value": item["value"],
                "baseWordIndex": item["baseWordIndex"],
                "parts": nest_parts,
            }
            cell: dict = {"value": [item["value"]], "slots": [slot]}
            if item["translation"]:
                cell["translation"] = item["translation"]
            cell_row.append(cell)
        cells_2d.append(cell_row)
    return _nested_table(source, ["table"], cells_2d)


def derive_from_saved_grid(db: Session, rule_id: UUID, kind: str, request: str = "", candidate_text: str = "") -> dict | None:
    """Find a saved source grid for this rule and derive the target example from it.

    Derivation is skipped when it would contradict the candidate's stated
    design: deriving `variantSelection` from a saved `sentenceTransformation`
    grid reuses the same sentences and answers, so it must not be used when
    the candidate promises a full-form (both-words) choice.
    """
    from models.grammar_rules import GrammarRule
    from services.language_profiles import get_profile

    rule = db.get(GrammarRule, rule_id)
    profile = get_profile(db, rule.language_id) if rule else None
    reflexive_pronouns = set(profile.reflexive_pronouns) if profile else set()
    reflexive_lemma_suffixes = profile.reflexive_lemma_suffixes if profile else ()
    accepted = accepted_template_context(db, rule_id)
    by_kind = {item.get("kind"): item for item in accepted if isinstance(item, dict)}
    if kind == "sentenceTransformation":
        source = by_kind.get("sentenceTransformation")
        if not source:
            return None
        example = derive_combined_sentence_example(source.get("example") or {}, "sentenceTransformation", reflexive_pronouns=reflexive_pronouns, reflexive_lemma_suffixes=reflexive_lemma_suffixes)
        return {"example": example, "source_kind": "sentenceTransformation"} if example is not None else None
    if kind == "variantSelection":
        preference = ["table", "wordTransformation", "sentenceTransformation"]
    elif kind == "wordTransformation":
        preference = ["table", "wordTransformation"]
    else:
        return None
    candidate_folded = (candidate_text or "").casefold()
    wants_full_form = any(
        phrase in candidate_folded
        for phrase in ("full form", "full two-word", "both words", "two-word form")
    )
    for source_kind in preference:
        if source_kind == "sentenceTransformation" and wants_full_form:
            continue
        source = by_kind.get(source_kind)
        if not source:
            continue
        example = derive_grid_example(source.get("example") or {}, kind, source_kind, reflexive_pronouns=reflexive_pronouns, reflexive_lemma_suffixes=reflexive_lemma_suffixes)
        if example is not None:
            return {"example": example, "source_kind": source_kind}
    return None


def _example_text_summary(example: dict, *, max_items: int = 20) -> list[str]:
    """Keep a small set of visible target-language strings for sibling-rule context."""
    collected: list[str] = []

    def visit(value):
        if len(collected) >= max_items:
            return
        if isinstance(value, dict):
            for key in ("word", "text", "value", "answer", "label"):
                item = value.get(key)
                if isinstance(item, str) and item.strip() and item not in collected:
                    collected.append(item.strip()[:160])
                    if len(collected) >= max_items:
                        return
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(example)
    return collected


def related_accepted_template_context(db: Session, rule_id: UUID, *, max_items: int = 30) -> list[dict]:
    """Return compact accepted-template references from rules linked to the same lessons."""
    scenario_ids = [
        scenario_id for (scenario_id,) in (
            db.query(VideoScenarioStep.scenario_id)
            .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
            .filter(GrammarRuleVideoScenarioStep.grammar_rule_id == rule_id)
            .distinct()
            .all()
        )
    ]
    if not scenario_ids:
        return []

    linked_rules = (
        db.query(GrammarRule.id, GrammarRule.name, VideoScenario.name, VideoScenario.lesson_order)
        .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.grammar_rule_id == GrammarRule.id)
        .join(VideoScenarioStep, VideoScenarioStep.id == GrammarRuleVideoScenarioStep.step_id)
        .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
        .filter(VideoScenarioStep.scenario_id.in_(scenario_ids), GrammarRule.id != rule_id)
        .order_by(VideoScenario.lesson_order, GrammarRule.name)
        .all()
    )
    related: list[dict] = []
    seen_rules: set[UUID] = set()
    for related_id, rule_name, lesson_name, lesson_order in linked_rules:
        if related_id in seen_rules:
            continue
        seen_rules.add(related_id)
        saved = (
            db.query(GrammarRuleExerciseTemplate)
            .filter(GrammarRuleExerciseTemplate.grammar_rule_id == related_id)
            .one_or_none()
        )
        if not saved or not isinstance(saved.template, dict):
            continue
        for blueprint in saved.template.get("exercise_blueprints", []):
            if not isinstance(blueprint, dict):
                continue
            related.append({
                "lesson": lesson_name,
                "lesson_order": lesson_order,
                "rule": rule_name,
                "kind": blueprint.get("kind"),
                "priority": blueprint.get("priority"),
                "rationale": blueprint.get("rationale"),
                "blueprint": blueprint.get("blueprint"),
                "sources": blueprint.get("sources", []),
                "example_texts": _example_text_summary(blueprint.get("example", {})),
            })
            if len(related) >= max_items:
                return related
    return related


def find_exercise_plan_overlap_warnings(
    candidates: list[dict],
    accepted_templates: list[dict] | None = None,
    related_templates: list[dict] | None = None,
) -> list[str]:
    """Flag possible repeated practice for human review; never auto-reject a plan."""
    references = list(accepted_templates or []) + list(related_templates or [])
    warnings: list[str] = []

    def normalized_sources(item: dict) -> set[str]:
        return {
            " ".join(re.findall(r"\w+", source.casefold()))
            for source in item.get("sources", [])
            if isinstance(source, str) and source.strip()
        }

    def similar(left: dict, right: dict) -> bool:
        left_sources = normalized_sources(left)
        right_sources = normalized_sources(right)
        if not left_sources or not right_sources:
            return False
        source_overlap = len(left_sources & right_sources) / min(len(left_sources), len(right_sources))
        if source_overlap < 0.5:
            return False
        left_text = " ".join(str(left.get(key) or "") for key in ("blueprint", "rationale"))
        right_text = " ".join(str(right.get(key) or "") for key in ("blueprint", "rationale"))
        left_text = " ".join(re.findall(r"\w+", left_text.casefold()))
        right_text = " ".join(re.findall(r"\w+", right_text.casefold()))
        return bool(left_text and right_text and SequenceMatcher(None, left_text, right_text).ratio() >= 0.52)

    def add_warning(left: dict, right: dict, *, accepted: bool = False) -> None:
        left_name = left.get("kind", "exercise")
        right_name = right.get("kind", "exercise")
        if accepted:
            other_rule = right.get("rule")
            scope = f"accepted {right_name} for {other_rule}" if other_rule else f"accepted {right_name}"
            warnings.append(
                f"Possible overlap with {scope}: lesson sources and practice descriptions are similar. "
                "Review whether this candidate adds a distinct skill or example before generating it."
            )
        else:
            warnings.append(
                f"Possible overlap between {left_name} and {right_name}: lesson sources and practice descriptions "
                "are similar. Review whether both add distinct skills before generating them."
            )

    for index, candidate in enumerate(candidates):
        for other in candidates[index + 1:]:
            if similar(candidate, other):
                add_warning(candidate, other)
        for accepted in references:
            if similar(candidate, accepted):
                add_warning(candidate, accepted, accepted=True)
    return list(dict.fromkeys(warnings))


def list_lessons_with_rules(db: Session) -> dict:
    """Return lesson-ordered groups with deduplicated linked rules per lesson."""
    from sqlalchemy.orm import aliased

    native_language = aliased(Language)
    target_language = aliased(Language)
    scenarios = (
        db.query(VideoScenario, LanguagePair, native_language, target_language)
        .join(LanguagePair, LanguagePair.pair_id == VideoScenario.language_pair_id)
        .join(native_language, native_language.id == LanguagePair.native_language_id)
        .join(target_language, target_language.id == LanguagePair.target_language_id)
        .order_by(native_language.name, target_language.name, VideoScenario.lesson_order, VideoScenario.id)
        .all()
    )
    links = (
        db.query(VideoScenario.id, VideoScenario.lesson_order, VideoScenarioStep.step_number, GrammarRule.id)
        .join(VideoScenarioStep, VideoScenarioStep.scenario_id == VideoScenario.id)
        .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
        .join(GrammarRule, GrammarRule.id == GrammarRuleVideoScenarioStep.grammar_rule_id)
        .order_by(VideoScenario.lesson_order, VideoScenarioStep.step_number)
        .all()
    )
    rule_step_by_scenario: dict[UUID, dict[UUID, int]] = {}
    linked_rule_ids: set[UUID] = set()
    first_appearance_by_rule: dict[UUID, tuple[int, int]] = {}
    for scenario_id, lesson_order, step_number, rule_id in links:
        scenario_rules = rule_step_by_scenario.setdefault(scenario_id, {})
        scenario_rules[rule_id] = min(scenario_rules.get(rule_id, step_number), step_number)
        linked_rule_ids.add(rule_id)
        appearance = (lesson_order, step_number)
        first_appearance_by_rule[rule_id] = min(
            first_appearance_by_rule.get(rule_id, appearance), appearance
        )

    rules_by_id = {UUID(rule["id"]): rule for rule in list_rules(db)}
    pairs: list[dict] = []
    pair_index: dict[UUID, dict] = {}
    for scenario, language_pair, native, target in scenarios:
        key = language_pair.pair_id
        group = pair_index.get(key)
        if group is None:
            group = {
                "native_language": native.name,
                "target_language": target.name,
                "language_pair_id": str(language_pair.pair_id),
                "lessons": [],
            }
            pair_index[key] = group
            pairs.append(group)
        linked = rule_step_by_scenario.get(scenario.id, {})
        group["lessons"].append({
            "id": str(scenario.id),
            "name": scenario.name,
            "lesson_order": scenario.lesson_order,
            "rules": sorted(
                ({**rules_by_id[rule_id], "first_step_number": step_number,
                  "primary_lesson_order": first_appearance_by_rule[rule_id][0],
                  "primary_step_number": first_appearance_by_rule[rule_id][1]}
                 for rule_id, step_number in linked.items() if rule_id in rules_by_id),
                # When a rule occurs in several lessons, its earliest lesson/step
                # is its primary curriculum position; current-lesson step order
                # breaks ties for rules with the same primary lesson occurrence.
                key=lambda rule: (
                    rule["primary_lesson_order"],
                    rule["primary_step_number"],
                    rule["first_step_number"],
                    rule["name"].casefold(),
                ),
            ),
        })
    unassigned = [
        rule for rule in rules_by_id.values()
        if UUID(rule["id"]) not in linked_rule_ids
    ]
    return {
        "language_pairs": pairs,
        "unassigned_rules": sorted(unassigned, key=lambda rule: rule["name"].casefold()),
    }
