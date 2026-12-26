"""Schemas for exercise-type planning and individual template blueprints."""

import copy
import json
import re
import unicodedata
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator


ExerciseKind = Literal[
    "table", "wordTransformation", "sentenceTransformation", "variantSelection",
    "translationChoice", "translationSpelling", "translationMatch",
    "sentenceGapChoice", "sentenceGapLetters", "correctError",
]
SUPPORTED_EXERCISE_KINDS = get_args(ExerciseKind)
Priority = Literal["low", "medium", "high"]
WordType = Literal[
    "adjective", "adverb", "article", "composite", "conjunction", "determiner",
    "interjection", "noun", "numeral", "particle", "preposition", "proper_noun",
    "pronoun", "verb",
]
SUPPORTED_WORD_TYPES = get_args(WordType)
# Finer morphological/semantic subtypes within an open-class word type,
# used to deterministic-filter suitability candidates (plan: word pattern
# routing). Empty word_subtypes on a blueprint = generic (any word of the
# word_types applies). Tags are per-category in meaning where noted.
WordSubtype = Literal[
    # verbs
    "regular", "stem_e_ie", "stem_o_ue", "stem_e_i", "irregular_yo",
    "double_irregular", "irregular_future", "irregular_preterite",
    "irregular_participle", "suppletive", "defective",
    # nouns
    "gender_exception", "meaning_by_gender", "plural_es",
    "plural_invariable", "uncountable", "compound",
    # adjectives
    "invariable_gender", "apocopated", "irregular_comparative",
    # adverbs
    "mente_derived", "irregular_suppletive", "time", "place",
    "frequency", "manner", "degree",
]
SUPPORTED_WORD_SUBTYPES = get_args(WordSubtype)
WORD_SUBTYPES_DESCRIPTION = (
    "Optional finer subtypes (within word_types) this blueprint applies to, "
    "e.g. stem_o_ue for o->ue stem-changing verbs. Empty = generic: applies "
    "to any word of the listed word types. Slugs only; admin-editable."
)
WORD_TYPES_DESCRIPTION = (
    "Word categories (word types) this exercise template applies to. A future word/sentence "
    "generator should show this template when a word, or a sentence containing a word, is "
    "determined to be one of these types (for example noun). Slugs only; admin-editable."
)

# English function/content words that must never appear as (part of) a table cell
# value in generated output; English belongs in translation fields. Spanish
# homographs that are legitimate values (a, no, se, es, la, el) are excluded.
_ENGLISH_VALUE_WORDS = {
    "the", "to", "is", "are", "was", "were", "changes", "stays", "change", "stay",
    "used", "using", "before", "after", "word", "words", "first", "second", "one",
    "many", "new", "more", "than", "this", "that", "with", "without", "for", "and",
}
_ARTICLES = {"el", "la", "los", "las", "un", "una", "unos", "unas"}


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", str(value).casefold())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _person_groups(label: str) -> set[str]:
    tokens = set(re.findall(r"[a-z]+", _fold(label)))
    groups = set()
    if "yo" in tokens:
        groups.add("yo")
    if "tu" in tokens:
        groups.add("tu")
    if tokens & {"el", "ella", "usted"}:
        groups.add("el_ella_usted")
    if tokens & {"nosotros", "nosotras"}:
        groups.add("nosotros")
    if tokens & {"vosotros", "vosotras"}:
        groups.add("vosotros")
    if tokens & {"ellos", "ellas", "ustedes"}:
        groups.add("ellos")
    return groups


# The one multiword transformation case: reflexive verb forms are a reflexive
# pronoun plus the conjugated verb ("me lavo", "nos lavamos"). A generated
# two-word cell value is accepted only when it matches this pattern exactly:
# pronoun token, infinitive ending in -se, and pronoun agreeing with the
# person named by the cell's row label.
_REFLEXIVE_PRONOUN_BY_PERSON = {
    "yo": "me",
    "tu": "te",
    "el_ella_usted": "se",
    "nosotros": "nos",
    "vosotros": "os",
    "ellos": "se",
}
_REFLEXIVE_PRONOUNS = set(_REFLEXIVE_PRONOUN_BY_PERSON.values())


def _check_reflexive_phrase(value: str, base_word: object, row_label: object, *, match_person: bool = True) -> None:
    tokens = [token.strip(".,:;!?()").casefold() for token in value.split()]
    if len(tokens) != 2 or tokens[0] not in _REFLEXIVE_PRONOUNS:
        raise ValueError(
            "Multiword transformation values are only allowed for reflexive forms "
            "(a reflexive pronoun such as me/te/se/nos/os plus the verb form, "
            "from an infinitive ending in -se); use one word otherwise"
        )
    if not isinstance(base_word, str) or not base_word.strip().casefold().endswith("se"):
        raise ValueError(
            "Multiword transformation values are only allowed from a reflexive "
            "infinitive ending in -se (for example lavarse); use one word otherwise"
        )
    if not match_person:
        return
    groups = _person_groups(str(row_label or ""))
    if len(groups) != 1:
        raise ValueError(
            "A two-word reflexive form needs a row label naming exactly one person "
            "so the pronoun can be checked"
        )
    expected = _REFLEXIVE_PRONOUN_BY_PERSON[next(iter(groups))]
    if tokens[0] != expected:
        raise ValueError(
            f"Reflexive pronoun {tokens[0]!r} does not match the person in row "
            f"label {row_label!r} (expected {expected!r})"
        )


def _decomposed_value_ok(value: object, parts: object) -> bool:
    """True when a multiword value is fully decomposed into one-word parts
    whose values join (in order) to the value — the structural requirement
    for compound cells beyond two words (e.g. pronoun + auxiliary +
    participle: "me habré levantado")."""
    if not isinstance(value, str) or not isinstance(parts, list) or not parts:
        return False
    part_values = [
        part.get("value") if isinstance(part, dict) else None for part in parts
    ]
    return (
        all(isinstance(v, str) and len(v.split()) == 1 for v in part_values)
        and " ".join(v.strip() for v in part_values if isinstance(v, str)) == value.strip()
        and len(parts) == len(value.split())
    )


def _check_compound_phrase(value: str, base_word: object, row_label: object, parts: object) -> None:
    """Validate a generated multiword transformation target.

    Decomposed targets (2-5 one-word parts with explicit modes, joined to
    the value) are compound constructions: pronoun+verb, auxiliary+
    participle/gerund, or pronoun+auxiliary+participle. When the first
    part is a pronoun selection, its token must match the row person.
    Undecomposed multiword targets keep the strict reflexive-only rule.
    """
    tokens = [token.strip(".,:;!?()").casefold() for token in value.split()]
    if _decomposed_value_ok(value, parts):
        first = parts[0] if isinstance(parts, list) and parts else {}
        if isinstance(first, dict) and first.get("role") == "pronoun":
            groups = _person_groups(str(row_label or ""))
            if len(groups) != 1:
                raise ValueError(
                    "A compound reflexive form needs a row label naming exactly "
                    "one person so the pronoun part can be checked"
                )
            expected = _REFLEXIVE_PRONOUN_BY_PERSON[next(iter(groups))]
            if tokens[0] != expected:
                raise ValueError(
                    f"Reflexive pronoun {tokens[0]!r} does not match the person in row "
                    f"label {row_label!r} (expected {expected!r})"
                )
        return
    _check_reflexive_phrase(value, base_word, row_label)


def _validate_cell_parts(cell: dict, *, require_mode: bool = False) -> None:
    """Validate an optional decomposed cell: parts joined must equal the cell value.

    Each part is one word token with its own practice mode: "selection"
    (learner picks from options) or "transformation" (learner produces the
    form). Cells without parts are the legacy implicit single part.
    """
    parts = cell.get("parts")
    if parts is None:
        return
    if not isinstance(parts, list) or not parts:
        raise ValueError("Cell parts must be a non-empty array when present")
    values: list[str] = []
    for index, part in enumerate(parts):
        if not isinstance(part, dict):
            raise ValueError("Each cell part must be an object")
        if part.get("index") != index:
            raise ValueError("Cell parts must be indexed in order starting at 0")
        value = part.get("value")
        if not isinstance(value, str) or not value.strip() or len(value.split()) != 1:
            raise ValueError("Each cell part value must be exactly one word")
        values.append(value.strip())
        mode = part.get("mode")
        if require_mode and mode not in {"selection", "transformation"}:
            raise ValueError("Generated cell parts need an explicit mode: selection or transformation")
        if mode is not None and mode not in {"selection", "transformation"}:
            raise ValueError("Cell part mode must be selection or transformation")
        if mode == "selection":
            options = part.get("options")
            if (
                not isinstance(options, list)
                or len(options) < 2
                or any(not isinstance(option, str) or len(option.split()) != 1 for option in options)
                or len(set(options)) < 2
                or options.count(value.strip()) != 1
            ):
                raise ValueError(
                    "Selection parts need at least two distinct one-word options "
                    "including the correct value exactly once"
                )
        if mode == "transformation" and "baseWordIndex" in part:
            if isinstance(part["baseWordIndex"], bool) or not isinstance(part["baseWordIndex"], int):
                raise ValueError("Transformation parts need an integer baseWordIndex when present")
        if "baseWord" in part:
            base_word = part["baseWord"]
            if not isinstance(base_word, str) or not base_word.strip() or len(base_word.split()) != 1:
                raise ValueError("Part baseWord must be a single word (for reflexive verbs, the infinitive without -se, such as lavar)")
    cell_value = cell.get("value")
    if not isinstance(cell_value, str) or cell_value.split() != values:
        raise ValueError("Cell parts joined by a space must equal the cell value")


_SLOT_KINDS = {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}


def _has_per_part_repetition(cells: object, slot_count: int) -> bool:
    """True when slot values repeat across a row/column, as per-part slots do.

    In a per-part grid the same part value repeats across columns (the
    auxiliary/pronoun for a person) and down columns (the main-verb part
    for a verb). Independently packed items never repeat this way.
    """
    if not isinstance(cells, list) or not cells or not all(isinstance(row, list) for row in cells):
        return False
    for slot_index in range(slot_count):
        def slot_value(cell: object) -> str | None:
            if not isinstance(cell, dict):
                return None
            values = cell.get("value")
            if not isinstance(values, list) or slot_index >= len(values):
                return None
            value = values[slot_index]
            return value.strip().casefold() if isinstance(value, str) and value.strip() else None

        for row in cells:
            row_values = [slot_value(cell) for cell in row]
            row_values = [value for value in row_values if value is not None]
            if len(row_values) >= 2 and len(set(row_values)) < len(row_values):
                return True
        for column_index in range(max((len(row) for row in cells), default=0)):
            column_values = [
                slot_value(row[column_index])
                for row in cells
                if column_index < len(row)
            ]
            column_values = [value for value in column_values if value is not None]
            if len(column_values) >= 2 and len(set(column_values)) < len(column_values):
                return True
    return False


def mixed_kind_label(kinds: object, cells: object = None, blueprint_text: object = None) -> str | None:
    """Display name for per-part mixed kinds, e.g. 'mixed (variantSelection + wordTransformation)'.

    Same-kind repeats only count as mixed when the blueprint text names the
    design `mixed (...)` or the cells show per-part repetition, so packing
    independent items into one cell is not mislabelled as a mixed design.
    """
    if not isinstance(kinds, list) or len(kinds) < 2:
        return None
    if len({str(kind) for kind in kinds}) < 2:
        named = isinstance(blueprint_text, str) and "mixed (" in blueprint_text
        if not named and not _has_per_part_repetition(cells, len(kinds)):
            return None
    return f"mixed ({' + '.join(str(kind) for kind in kinds)})"


def mixed_parts_label(table: object) -> str | None:
    """Display name for a cell whose parts mix practice modes, e.g.
    'mixed (selection + transformation + transformation)' for
    'me habré levantado' (pick the pronoun, produce the auxiliary form,
    produce the participle). Taken from the first cell/slot carrying at
    least two parts; uniform-mode parts are not mixed."""
    if not isinstance(table, dict):
        return None
    cells = table.get("cells")
    candidates: list[dict] = []
    if isinstance(cells, list):
        for row in cells:
            if isinstance(row, list):
                for cell in row:
                    if isinstance(cell, dict):
                        candidates.append(cell)
                        for slot in cell.get("slots") or []:
                            if isinstance(slot, dict):
                                candidates.append(slot)
            elif isinstance(row, dict):
                candidates.append(row)
    for candidate in candidates:
        parts = candidate.get("parts")
        if not isinstance(parts, list) or len(parts) < 2:
            continue
        modes = [
            str(part.get("mode")) for part in parts
            if isinstance(part, dict) and part.get("mode") in {"selection", "transformation"}
        ]
        if len(modes) == len(parts) and len(set(modes)) > 1:
            return f"mixed ({' + '.join(modes)})"
    return None


def _is_nested_cells(cells: object) -> bool:
    return isinstance(cells, list) and bool(cells) and all(isinstance(row, list) for row in cells)


def _slot_cells(table: dict) -> list[dict]:
    """Normalize flat or nested table cells into one pseudo-cell per slot.

    Nested shape: table.kinds declares the slot kinds (repeats allowed) and
    table.cells[row][col] is {"value": [slot values...], "translation": str,
    "slots": [{kind, baseWordIndex, sentenceIndex, parts, options}, ...]} aligned
    with kinds. Sentences live once at table level in table.sentences[] (like
    baseWords) and slots reference them by sentenceIndex; a legacy inline slot
    "sentence" (or cell "sentence") still resolves as fallback. Legacy flat
    cells become a single implicit slot 0.
    """
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    shared_sentences = table.get("sentences") if isinstance(table.get("sentences"), list) else []
    columns = table.get("columns") if isinstance(table.get("columns"), list) else []
    cells = table.get("cells") if isinstance(table.get("cells"), list) else []
    normalized: list[dict] = []
    if _is_nested_cells(cells):
        for row_index, row_cells in enumerate(cells):
            row_id = rows[row_index].get("id") if row_index < len(rows) and isinstance(rows[row_index], dict) else None
            for col_index, cell in enumerate(row_cells):
                if not isinstance(cell, dict):
                    continue
                column_id = columns[col_index].get("id") if col_index < len(columns) and isinstance(columns[col_index], dict) else None
                values = cell.get("value") if isinstance(cell.get("value"), list) else [cell.get("value")]
                slots = cell.get("slots") if isinstance(cell.get("slots"), list) else []
                for slot_index, slot in enumerate(slots):
                    if not isinstance(slot, dict):
                        continue
                    pseudo = dict(slot)
                    pseudo.update({
                        "rowId": row_id,
                        "columnId": column_id,
                        "value": values[slot_index] if slot_index < len(values) else slot.get("value"),
                        "_slotIndex": slot_index,
                        "_slotKind": slot.get("kind"),
                        "_cellTranslation": cell.get("translation"),
                    })
                    # Resolve the effective sentence once: table-level
                    # sentences[sentenceIndex] wins, then legacy inline
                    # slot/cell sentence. `_sentenceIndex` marks shared
                    # entries so blank-ID uniqueness counts them once.
                    sentence_index = slot.get("sentenceIndex")
                    if (
                        isinstance(sentence_index, int) and not isinstance(sentence_index, bool)
                        and 0 <= sentence_index < len(shared_sentences)
                        and isinstance(shared_sentences[sentence_index], list)
                    ):
                        pseudo["_sentenceIndex"] = sentence_index
                        pseudo["sentence"] = copy.deepcopy(shared_sentences[sentence_index])
                    elif isinstance(cell.get("sentence"), list) and not isinstance(slot.get("sentence"), list):
                        pseudo["sentence"] = copy.deepcopy(cell["sentence"])
                    normalized.append(pseudo)
        return normalized
    for cell in cells:
        if isinstance(cell, dict):
            pseudo = dict(cell)
            pseudo.setdefault("_slotIndex", 0)
            pseudo["_slotKind"] = None
            pseudo["_cellTranslation"] = cell.get("translation")
            normalized.append(pseudo)
    return normalized


def _validate_axis_coordinates(entries: Any, axis_name: str, *, require: bool = False) -> None:
    """Validate optional GrammarRuleRow coordinates on table axis entries.

    Entries may carry ``table_no``/``position`` identifying the paradigm
    row they map to (plan §11.8); when present they must come as a valid
    pair and be unique within the axis. Legacy entries without them stay
    readable (label+order fallback); generated rows must carry them.
    """
    if not isinstance(entries, list):
        return
    seen: set[tuple[int, int]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        has_table_no = "table_no" in entry
        has_position = "position" in entry
        if has_table_no != has_position:
            raise ValueError(f"Table {axis_name} entries must carry table_no and position together")
        if not has_table_no:
            if require:
                raise ValueError(
                    f"Generated table {axis_name} entries need table_no and position "
                    "matching the rule's table rows supplied in context"
                )
            continue
        table_no, position = entry["table_no"], entry["position"]
        if isinstance(table_no, bool) or not isinstance(table_no, int) or table_no < 1:
            raise ValueError(f"Table {axis_name} entry table_no must be an integer >= 1")
        if isinstance(position, bool) or not isinstance(position, int) or position < 0:
            raise ValueError(f"Table {axis_name} entry position must be an integer >= 0")
        if (table_no, position) in seen:
            raise ValueError(f"Table {axis_name} entries must not repeat (table_no, position)")
        seen.add((table_no, position))


def _validate_nested_table(table: dict) -> None:
    kinds = table.get("kinds")
    if not isinstance(kinds, list) or not kinds or any(kind not in _SLOT_KINDS for kind in kinds):
        raise ValueError("Nested tables need table.kinds: a non-empty list of table exercise kinds (repeats allowed)")
    rows = table.get("rows") if isinstance(table.get("rows"), list) else []
    columns = table.get("columns") if isinstance(table.get("columns"), list) else []
    _validate_axis_coordinates(rows, "rows")
    _validate_axis_coordinates(columns, "columns")
    cells = table.get("cells") or []
    if len(cells) != len(rows) or any(not isinstance(row, list) or len(row) != len(columns) for row in cells):
        raise ValueError("Nested table cells must be a rectangular array aligned with rows and columns")
    base_words = table.get("baseWords") if isinstance(table.get("baseWords"), list) else []
    shared_sentences = table.get("sentences")
    if shared_sentences is not None and (
        not isinstance(shared_sentences, list)
        or any(not isinstance(sentence, list) for sentence in shared_sentences)
    ):
        raise ValueError("table.sentences must be a list of sentence segment arrays")
    for row_cells in cells:
        for cell in row_cells:
            if not isinstance(cell, dict):
                raise ValueError("Each nested table cell must be an object")
            if "translation" in cell and not isinstance(cell["translation"], str):
                raise ValueError("Nested cell translation must be a plain string")
            values = cell.get("value")
            slots = cell.get("slots")
            if not isinstance(values, list) or len(values) != len(kinds):
                raise ValueError("Nested cell value must be an array aligned with table.kinds")
            if not isinstance(slots, list) or len(slots) != len(kinds):
                raise ValueError("Nested cell slots must be an array aligned with table.kinds")
            for slot_index, slot in enumerate(slots):
                if not isinstance(slot, dict):
                    raise ValueError("Each nested cell slot must be an object")
                if slot.get("kind") != kinds[slot_index]:
                    raise ValueError("Nested cell slot kind must match table.kinds at its index")
                value = values[slot_index]
                if (
                    not isinstance(value, str)
                    or not value.strip()
                    or len(value.split()) > 5
                    or (len(value.split()) > 2 and not _decomposed_value_ok(value, slot.get("parts")))
                ):
                    raise ValueError(
                        "Each nested slot value must be at most two short words, or a "
                        "decomposed compound form of up to five one-word parts "
                        "(for example pronoun + auxiliary + participle)"
                    )
                if "value" in slot and slot["value"] != value:
                    raise ValueError("Nested slot value must match the aligned cell value array entry")
                base_index = slot.get("baseWordIndex")
                if base_index is not None and (
                    isinstance(base_index, bool) or not isinstance(base_index, int)
                    or (base_words and not 0 <= base_index < len(base_words))
                ):
                    raise ValueError("Nested slot baseWordIndex must be a valid integer index")
                sentence_index = slot.get("sentenceIndex")
                if sentence_index is not None and (
                    isinstance(sentence_index, bool) or not isinstance(sentence_index, int)
                    or not isinstance(shared_sentences, list)
                    or not 0 <= sentence_index < len(shared_sentences)
                ):
                    raise ValueError("Nested slot sentenceIndex must be a valid index into table.sentences")
                if slot.get("parts"):
                    _validate_cell_parts({"value": value, "parts": slot["parts"]})


def _sentence_blanks_ok(blanks: list, part_count: int, kinds_count: int) -> bool:
    """Sentence blanks cover either this slot's parts or every cell part (both-blanks)."""
    allowed = {count for count in (part_count, kinds_count) if count}
    return len(blanks) in allowed and {b.get("partIndex") for b in blanks} == set(range(len(blanks)))


def _resolve_pointer(example: dict, pointer: str) -> bool:
    if not pointer.startswith("/"):
        return False
    current: Any = example
    for raw_part in pointer.split("/")[1:]:
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if part not in current:
                return False
            current = current[part]
        elif isinstance(current, list):
            if not part.isdigit() or int(part) >= len(current):
                return False
            current = current[int(part)]
        else:
            return False
    return True


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TemplateAnnotation(StrictModel):
    json_pointer: str = Field(description="JSON pointer into this exercise example")
    rationale: str = Field(min_length=1, description="One short sentence a 10-year-old can understand explaining why this example element is here; no jargon")


class TemplateImageHint(StrictModel):
    target_pointer: str = Field(description="A table row or column in the example")
    prompt: str = Field(min_length=1, description="Short, concrete prompt the admin can use to create the image")
    alt_text: str = Field(min_length=1, description="Plain, simple description of what the image shows")


class TemplateImageAsset(StrictModel):
    id: str
    target_pointer: str
    content_type: Literal["image/png", "image/jpeg", "image/webp"]
    file_name: str


class ExerciseBlueprint(StrictModel):
    kind: ExerciseKind
    priority: Priority
    word_types: list[WordType] = Field(default_factory=list, description=WORD_TYPES_DESCRIPTION)
    word_subtypes: list[WordSubtype] = Field(default_factory=list, description=WORD_SUBTYPES_DESCRIPTION)
    rationale: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: why this exercise helps; everyday words, no jargon")
    blueprint: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: what the learner sees and does; everyday words, no jargon")
    sources: list[str] = Field(default_factory=list)
    example: dict[str, Any]
    annotations: list[TemplateAnnotation] = Field(default_factory=list)
    image_hints: list[TemplateImageHint] = Field(default_factory=list)
    image_assets: list[TemplateImageAsset] = Field(default_factory=list)

    def validate_generated_example(self) -> None:
        """Check example details that are required for new AI-generated output.

        This is deliberately separate from model validation so older saved
        templates remain readable while new generated examples are held to the
        stricter authoring rules.
        """
        if self.kind in {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}:
            _gen_table = self.example.get("table", {}) if isinstance(self.example.get("table"), dict) else {}
            if not _is_nested_cells(_gen_table.get("cells")):
                raise ValueError(
                    "Generated table-based exercises must use nested cells: table.kinds plus "
                    "cells[row][col] slot arrays aligned with kinds (legacy flat cells are read-only)"
                )
            _validate_nested_table(_gen_table)
            _kinds = _gen_table.get("kinds") or []
            if self.kind == "table" and _kinds != ["table"]:
                raise ValueError("Generated table blueprints must use kinds == ['table']")
            if self.kind == "wordTransformation" and (
                "wordTransformation" not in _kinds
                or any(k not in {"wordTransformation", "variantSelection"} for k in _kinds)
            ):
                raise ValueError("Generated wordTransformation kinds must include wordTransformation and only wordTransformation/variantSelection part slots")
            if self.kind == "sentenceTransformation" and (
                "sentenceTransformation" not in _kinds
                or any(k not in {"sentenceTransformation", "variantSelection"} for k in _kinds)
            ):
                raise ValueError("Generated sentenceTransformation kinds must include sentenceTransformation and only sentence exercise kinds")
            if self.kind == "variantSelection" and (
                "variantSelection" not in _kinds
                or any(k not in {"variantSelection", "sentenceTransformation"} for k in _kinds)
            ):
                raise ValueError("Generated variantSelection kinds must include variantSelection and only sentence exercise kinds")
            # A reflexive pronoun part is always picked (selection), never
            # transformed: there is no base word that transforms into se/nos.
            # The verb part is the transformation (from the plain base).
            for pseudo in _slot_cells(_gen_table):
                slot_parts = pseudo.get("parts")
                if slot_parts:
                    _validate_cell_parts(pseudo, require_mode=True)
                    if len(slot_parts) >= 2 and slot_parts[0].get("role") == "pronoun" and slot_parts[0].get("mode") != "selection":
                        raise ValueError(
                            "Reflexive pronoun part must be selection (pick me/te/se/nos/os for the person); "
                            "only the verb part is transformed, from the plain base without -se"
                        )

        if self.kind == "table":
            table = self.example["table"]
            rows = table.get("rows", [])
            columns = table.get("columns", [])
            if not rows or not columns:
                raise ValueError("A generated table needs at least one row and one column")
            row_ids = [row.get("id") for row in rows if isinstance(row, dict)]
            column_ids = [column.get("id") for column in columns if isinstance(column, dict)]
            if len(row_ids) != len(rows) or len(column_ids) != len(columns):
                raise ValueError("Generated table rows and columns need IDs")
            if len(set(row_ids)) != len(row_ids) or len(set(column_ids)) != len(column_ids):
                raise ValueError("Generated table row and column IDs must be unique")
            for pseudo in _slot_cells(table):
                value = pseudo.get("value")
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("Every generated table cell needs a short answer value")
                stripped = value.strip()
                if "+" in stripped or stripped.startswith("-") or stripped.endswith("-"):
                    raise ValueError(
                        "Table cell values must be complete word forms, not stem chunks, fragments, "
                        "or stem-plus-ending assemblies; use real verbs as columns instead of a filler column"
                    )
                if len(value.split()) > 2 and not _decomposed_value_ok(value, pseudo.get("parts")):
                    raise ValueError(
                        "Table cell values must be at most two short words (one word where possible), "
                        "or a decomposed compound form whose parts join to the value; "
                        "sentences belong in sentence exercises, not table cells"
                    )
                if value.strip().endswith((".", "?", "!")) or "¿" in value or "¡" in value:
                    raise ValueError(
                        "Table cell values must not be sentences; use one short word form per cell "
                        "and put sentences in sentence exercises"
                    )
            # A repeated value across one row within the same slot is a padded
            # dimension: that slot's extra column does not change the answer.
            values_by_group: dict[tuple[str, int], list[str]] = {}
            for pseudo in _slot_cells(table):
                if isinstance(pseudo.get("value"), str):
                    key = (str(pseudo.get("rowId")), int(pseudo.get("_slotIndex") or 0))
                    values_by_group.setdefault(key, []).append(pseudo["value"].strip().casefold())
            for values in values_by_group.values():
                if len(values) != len(set(values)):
                    raise ValueError(
                        "A generated table row must not repeat the same value in several columns; "
                        "that is a padded filler dimension — use distinct real columns (for conjugated verbs, distinct verbs) or one column"
                    )

        if self.kind in {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}:
            grid = self.example.get("table", {}) if isinstance(self.example.get("table"), dict) else {}
            grid_texts: list[str] = []
            for axis in ("rows", "columns"):
                for entry in grid.get(axis, []) if isinstance(grid.get(axis), list) else []:
                    if isinstance(entry, dict):
                        for field in ("label", "translation"):
                            if isinstance(entry.get(field), str) and entry[field].strip():
                                grid_texts.append(entry[field])
            for pseudo in _slot_cells(grid):
                for field_value in (pseudo.get("_cellTranslation"), pseudo.get("translation")):
                    if isinstance(field_value, str) and field_value.strip():
                        grid_texts.append(field_value)
            for text in grid_texts:
                if len(text.split()) > 4:
                    raise ValueError(
                        "Table labels and translations must be at most four short words; "
                        "use short phrases, not sentences, in table-based grids"
                    )
                if text.strip().endswith((".", "?", "!")) or "¿" in text or "¡" in text:
                    raise ValueError(
                        "Table labels and translations must not be sentences; "
                        "use short phrases in table-based grids"
                    )

        if self.kind == "variantSelection":
            # Generated output uses nested grid slots: one cell per
            # row/column intersection (rectangular, validated above), each
            # slot decomposed into parts with explicit modes. Legacy
            # choice-per-cell examples still load but are not generated.
            table = self.example["table"]
            rows = table.get("rows", []) if isinstance(table.get("rows"), list) else []
            row_labels = {row.get("id"): row.get("label") for row in rows if isinstance(row, dict)}
            base_words = table.get("baseWords") or []
            blank_ids: set[str] = set()
            counted_sentences: set[int] = set()
            for pseudo in _slot_cells(table):
                if pseudo.get("_slotKind") not in {"variantSelection", "sentenceTransformation"}:
                    continue
                if not pseudo.get("parts"):
                    raise ValueError(
                        "Generated variantSelection slots need parts: each part carries its own "
                        "mode (selection with options, or transformation) and one-word value"
                    )
                _validate_cell_parts(pseudo, require_mode=True)
                parts = pseudo["parts"]
                cell_value = pseudo.get("value")
                if isinstance(cell_value, str) and len(cell_value.split()) > 1:
                    base_index = pseudo.get("baseWordIndex")
                    base_word = base_words[base_index] if isinstance(base_index, int) and 0 <= base_index < len(base_words) else None
                    _check_reflexive_phrase(cell_value, base_word, row_labels.get(pseudo.get("rowId")))
                if "sentence" in pseudo:
                    sentence = pseudo.get("sentence")
                    if not isinstance(sentence, list):
                        raise ValueError("Every variantSelection sentence must be a list of segments")
                    blanks = [segment for segment in sentence if isinstance(segment, dict) and segment.get("kind") == "blank"]
                    if not _sentence_blanks_ok(blanks, len(parts), len(table.get("kinds") or [])):
                        raise ValueError(
                            "Generated variantSelection sentences need one blank per slot part, or both blanks for every cell part left-to-right, tagged with partIndex"
                        )
                    # A shared table-level sentence (sentenceIndex) is one
                    # learner sentence referenced by several slots; its
                    # blank IDs count once, not once per referencing slot.
                    shared_index = pseudo.get("_sentenceIndex")
                    if isinstance(shared_index, int):
                        if shared_index in counted_sentences:
                            continue
                        counted_sentences.add(shared_index)
                    for blank in blanks:
                        if not isinstance(blank.get("id"), str) or not blank["id"].strip():
                            raise ValueError("Every variantSelection blank needs an ID")
                        if blank["id"] in blank_ids:
                            raise ValueError("Every variantSelection blank needs a unique ID")
                        blank_ids.add(blank["id"])

        if self.kind == "sentenceTransformation":
            # Canonical generated sentences live in table.sentences; blank
            # IDs must be unique across different entries (slots sharing
            # one index share that entry's IDs by design).
            gen_table = self.example.get("table", {}) if isinstance(self.example.get("table"), dict) else {}
            gen_sentences = gen_table.get("sentences")
            if isinstance(gen_sentences, list):
                seen_blank_ids: set[str] = set()
                for sentence in gen_sentences:
                    if not isinstance(sentence, list):
                        continue
                    for segment in sentence:
                        if not isinstance(segment, dict) or segment.get("kind") != "blank":
                            continue
                        blank_id = segment.get("id")
                        if not isinstance(blank_id, str) or not blank_id.strip():
                            raise ValueError("Every sentenceTransformation blank needs an ID")
                        if blank_id in seen_blank_ids:
                            raise ValueError("Every sentenceTransformation blank needs a unique ID across table.sentences entries")
                        seen_blank_ids.add(blank_id)

        if self.kind in {"translationSpelling", "sentenceGapLetters"}:
            items = self.example.get("items", [])
            if not items:
                raise ValueError(f"{self.kind} needs at least one letter-tile item")
            for item in items:
                response = item.get("response", {})
                letters = response.get("letters")
                answer = response.get("answer")
                if not isinstance(answer, str) or not answer or not isinstance(letters, list):
                    raise ValueError("Letter-tile exercises need a non-empty answer and letters list")
                if any(not isinstance(tile, str) or len(tile) != 1 for tile in letters):
                    raise ValueError("Each letter tile must contain exactly one character, including spaces")
                if "".join(letters) != answer:
                    raise ValueError("Letter tiles must exactly match the answer, including spaces, case, and accents")

        # Semantic authoring checks that structure alone cannot prove. These run
        # only for generated output (see docstring above) and feed the router's
        # one automatic regeneration retry with the failure as feedback.
        for annotation in self.annotations:
            if "/prompt/translation" in annotation.json_pointer:
                raise ValueError(
                    "Annotations must not point at prompt.translation: the admin preview "
                    "does not show it for sentence prompts, so it cannot be the clue"
                )
            if not _resolve_pointer(self.example, annotation.json_pointer):
                raise ValueError(f"Annotation pointer {annotation.json_pointer!r} does not resolve to an example element")

        items = self.example.get("items") if isinstance(self.example.get("items"), list) else []
        correct_ids = [
            item.get("response", {}).get("correctOptionId")
            for item in items if isinstance(item, dict)
        ]
        correct_ids = [value for value in correct_ids if isinstance(value, str)]
        if len(correct_ids) >= 3 and len(set(correct_ids)) == 1:
            raise ValueError("Correct answers must vary in option position across items; do not put every correct answer in the same option")

        if self.kind == "sentenceGapChoice":
            for item in items:
                if not isinstance(item, dict):
                    continue
                prompt = item.get("prompt", {})
                response = item.get("response", {})
                correct = next(
                    (option.get("text") for option in response.get("options", [])
                     if isinstance(option, dict) and option.get("id") == response.get("correctOptionId")),
                    None,
                )
                if not isinstance(correct, str) or not correct.strip():
                    continue
                answer_token = correct.strip().casefold().strip(".,:;!?()")
                for segment in prompt.get("segments", []) if isinstance(prompt.get("segments"), list) else []:
                    if not isinstance(segment, dict) or segment.get("kind") != "word":
                        continue
                    text = str(segment.get("text", ""))
                    for token in re.findall(r"[^\s]+", text):
                        normalized = token.strip(".,:;!?()").casefold()
                        if normalized != answer_token:
                            continue
                        if text.strip().startswith("(") or normalized not in _ARTICLES:
                            raise ValueError(
                                "The correct answer must not be copied verbatim in the visible prompt; "
                                "the cue must require a mapping (referent, subject form, verb ending, or article+noun)"
                            )

        table = self.example.get("table") if isinstance(self.example.get("table"), dict) else {}
        if self.kind in {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}:
            for cell in _slot_cells(table):
                value = cell.get("value")
                if isinstance(value, str):
                    stripped = value.strip()
                    if "+" in stripped or stripped.startswith("-") or stripped.endswith("-"):
                        raise ValueError(
                            "Table cell values must be complete word forms, not stem chunks, fragments, "
                            "or stem-plus-ending assemblies; use real verbs as columns instead of a filler column"
                        )
                    hits = _ENGLISH_VALUE_WORDS & set(re.findall(r"[a-záéíóúüñ]+", value.casefold()))
                    if hits:
                        raise ValueError(
                            f"Table cell values must be in the target language; English word(s) "
                            f"{sorted(hits)} found in value {value!r} - put English in translation fields"
                        )

        # Generated multiword transformation targets are only the reflexive
        # pronoun-plus-verb form, mechanically checked against the row person.
        # Parts, when generated, must carry an explicit per-part mode.
        if self.kind in {"wordTransformation", "sentenceTransformation"}:
            row_labels = {
                row.get("id"): row.get("label")
                for row in table.get("rows", []) if isinstance(row, dict)
            }
            base_words = table.get("baseWords") or []
            for pseudo in _slot_cells(table):
                if pseudo.get("_slotKind") not in {"wordTransformation", "sentenceTransformation", "variantSelection"}:
                    continue
                if pseudo.get("parts"):
                    _validate_cell_parts(pseudo, require_mode=True)
                value = pseudo.get("value")
                if isinstance(value, str) and len(value.split()) > 1:
                    idx = pseudo.get("baseWordIndex")
                    base_word = base_words[idx] if isinstance(idx, int) and 0 <= idx < len(base_words) else None
                    _check_compound_phrase(value, base_word, row_labels.get(pseudo.get("rowId")), pseudo.get("parts"))

        if self.kind in {"table", "wordTransformation"}:
            column_labels = [
                str(column.get("label", "")) for column in table.get("columns", [])
                if isinstance(column, dict)
            ]
            person_columns = sum(1 for label in column_labels if _person_groups(label))
            if person_columns >= 2:
                raise ValueError(
                    "Conjugated-verb grids must put persons as rows and verbs as columns, "
                    "never persons as columns"
                )

        # Generated rows are the paradigm axis: they must identify their
        # GrammarRuleRow by (table_no, position) from the supplied context.
        # Columns are base words, so coordinates there stay optional.
        if self.kind in {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}:
            _validate_axis_coordinates(table.get("rows"), "rows", require=True)
            _validate_axis_coordinates(table.get("columns"), "columns")

    @model_validator(mode="after")
    def validate_example_and_images(self):
        if len(self.word_types) != len(set(self.word_types)):
            raise ValueError("Word types must be unique")
        if len(self.word_subtypes) != len(set(self.word_subtypes)):
            raise ValueError("Word subtypes must be unique")
        table_kinds = {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}
        if self.kind in table_kinds and not isinstance(self.example.get("table"), dict):
            raise ValueError(f"{self.kind} examples must contain a table object")
        if self.kind == "translationMatch" and not isinstance(self.example.get("pairs"), list):
            raise ValueError("translationMatch examples must contain a pairs array")
        if self.kind not in table_kinds | {"translationMatch"} and not isinstance(self.example.get("items"), list):
            raise ValueError(f"{self.kind} examples must contain an items array")

        _table_obj = self.example.get("table") if isinstance(self.example.get("table"), dict) else {}
        _nested = self.kind in table_kinds and _is_nested_cells(_table_obj.get("cells"))
        if _nested:
            _validate_nested_table(_table_obj)
            if self.kind not in (_table_obj.get("kinds") or []):
                raise ValueError("Nested table.kinds must include the blueprint kind")
            _base_words = _table_obj.get("baseWords") if isinstance(_table_obj.get("baseWords"), list) else []
            for pseudo in _slot_cells(_table_obj):
                slot_kind = pseudo.get("_slotKind")
                if slot_kind in {"wordTransformation", "sentenceTransformation", "variantSelection"}:
                    if not _base_words:
                        raise ValueError("Nested practice slots need table.baseWords")
                    base_index = pseudo.get("baseWordIndex")
                    if isinstance(base_index, bool) or not isinstance(base_index, int) or not 0 <= base_index < len(_base_words):
                        raise ValueError("Every nested practice slot needs a valid baseWordIndex")
                if slot_kind == "wordTransformation" and "sentence" in pseudo:
                    raise ValueError("wordTransformation slots must not contain a sentence")
                if slot_kind in {"sentenceTransformation", "variantSelection"} and "sentence" in pseudo:
                    blanks = [s for s in pseudo.get("sentence", []) if isinstance(s, dict) and s.get("kind") == "blank"]
                    slot_parts = pseudo.get("parts")
                    if isinstance(slot_parts, list) and slot_parts:
                        if not _sentence_blanks_ok(blanks, len(slot_parts), len(_table_obj.get("kinds") or [])):
                            raise ValueError("Nested sentence slots need one blank per slot part, or both blanks for every cell part left-to-right, tagged with partIndex")
                    elif len(blanks) != 1:
                        raise ValueError("Nested sentence slots need exactly one blank without parts")
                if slot_kind == "sentenceTransformation" and "sentence" not in pseudo:
                    raise ValueError("Nested sentenceTransformation slots need a sentence")

        if self.kind in {"wordTransformation", "sentenceTransformation"} and not _nested:
            table = self.example["table"]
            base_words = table.get("baseWords", self.example.get("baseWords"))
            if not isinstance(base_words, list) or not base_words:
                raise ValueError(f"{self.kind} needs table.baseWords")
            if any(not isinstance(word, str) or not word.strip() or any(ch.isspace() for ch in word.strip()) for word in base_words):
                raise ValueError("Transformation base words must each be a single word")
            for cell in table.get("cells", []):
                if "baseWordIndex" not in cell or not 0 <= cell["baseWordIndex"] < len(base_words):
                    raise ValueError("Every transformation cell needs a valid baseWordIndex")
                target = cell.get("value")
                if (
                    not isinstance(target, str)
                    or not target.strip()
                    or len(target.split()) > 5
                    or (len(target.split()) > 2 and not _decomposed_value_ok(target, cell.get("parts")))
                ):
                    raise ValueError(
                        "A transformation target must be one word form, the two-word "
                        "reflexive form (pronoun plus verb), or a decomposed compound "
                        "form whose parts join to the value; never an undecomposed phrase"
                    )
                if self.kind == "wordTransformation" and "sentence" in cell:
                    raise ValueError("wordTransformation must transform a word only; it cannot contain a sentence")
                if self.kind == "sentenceTransformation":
                    blanks = [segment for segment in cell.get("sentence", []) if segment.get("kind") == "blank"]
                    parts = cell.get("parts")
                    if isinstance(parts, list) and parts:
                        if len(blanks) != len(parts) or {b.get("partIndex") for b in blanks} != set(range(len(parts))):
                            raise ValueError(
                                "sentenceTransformation with parts needs exactly one blank per part, tagged with its partIndex"
                            )
                    elif len(blanks) != 1:
                        raise ValueError("sentenceTransformation context must contain exactly one word blank")

        if self.kind == "variantSelection" and not _nested:
            table = self.example["table"]
            base_words = table.get("baseWords")
            if not isinstance(base_words, list) or not base_words:
                raise ValueError("variantSelection needs table.baseWords for its noun/context cues")
            if any(not isinstance(word, str) or not word.strip() for word in base_words):
                raise ValueError("variantSelection baseWords must be non-empty visible context cues")
            for cell in table.get("cells", []):
                if not isinstance(cell.get("baseWordIndex"), int) or not 0 <= cell["baseWordIndex"] < len(base_words):
                    raise ValueError("Every variantSelection cell needs a valid baseWordIndex")
                if not isinstance(base_words[cell["baseWordIndex"]], str):
                    raise ValueError("variantSelection baseWords must be single-word strings")
                if not isinstance(cell.get("value"), str) or len(str(cell.get("value")).split()) > 5 or (
                    len(str(cell.get("value")).split()) > 2
                    and not _decomposed_value_ok(cell.get("value"), cell.get("parts"))
                ):
                    raise ValueError("Each variantSelection cell value must be one word/form, a two-word reflexive form, or a decomposed compound form")
                if "sentence" in cell:
                    blanks = [segment for segment in cell.get("sentence", []) if segment.get("kind") == "blank"]
                    parts = cell.get("parts")
                    if isinstance(parts, list) and parts:
                        if len(blanks) != len(parts) or {b.get("partIndex") for b in blanks} != set(range(len(parts))):
                            raise ValueError(
                                "variantSelection with parts needs exactly one blank per part, tagged with its partIndex"
                            )
                    elif len(blanks) != 1:
                        raise ValueError("Each variantSelection cell needs one sentence blank")

        if self.kind in table_kinds:
            for cell in self.example["table"].get("cells", []):
                if isinstance(cell, dict):
                    _validate_cell_parts(cell)

        hint_targets = [hint.target_pointer for hint in self.image_hints]
        if len(hint_targets) != len(set(hint_targets)):
            raise ValueError("Only one image hint may target a given table row or column")
        if self.image_hints and self.kind not in table_kinds:
            raise ValueError("Image hints are currently supported only for table rows and columns")
        if any(not pointer.startswith(("/table/rows/", "/table/columns/")) for pointer in hint_targets):
            raise ValueError("Image hints must target a table row or column")
        table = self.example.get("table") if isinstance(self.example.get("table"), dict) else {}
        for pointer in hint_targets:
            axis, _, raw_index = pointer.removeprefix("/table/").partition("/")
            entries = table.get(axis) if isinstance(table.get(axis), list) else []
            try:
                entry = entries[int(raw_index)]
            except (ValueError, IndexError, TypeError) as exc:
                raise ValueError("Image hints must target an existing table row or column") from exc
            label = entry.get("label") if isinstance(entry, dict) else None
            if not isinstance(label, str) or not label.strip():
                raise ValueError("Every table row or column with an image hint needs a text label fallback")
        asset_targets = [asset.target_pointer for asset in self.image_assets]
        if len(asset_targets) != len(set(asset_targets)):
            raise ValueError("Only one uploaded image may target a given table row or column")
        return self


class ExerciseTemplateDocument(StrictModel):
    schema_version: Literal[1]
    learning_objective: str = Field(min_length=1, description="One short, plain-language sentence a 10-year-old can understand")
    exercise_blueprints: list[ExerciseBlueprint] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def kinds_are_unique(self):
        kinds = [blueprint.kind for blueprint in self.exercise_blueprints]
        if len(kinds) != len(set(kinds)):
            raise ValueError("Each exercise kind can appear at most once in a rule template")
        return self


class ExerciseTypeCandidate(StrictModel):
    kind: ExerciseKind
    priority: Priority
    word_types: list[WordType] = Field(default_factory=list, description=WORD_TYPES_DESCRIPTION + " Recommend the word types the admin should accept for this exercise.")
    word_subtypes: list[WordSubtype] = Field(default_factory=list, description=WORD_SUBTYPES_DESCRIPTION + " Recommend subtypes only where the lesson teaches a specific pattern.")
    rationale: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: why this exercise helps; everyday words, no jargon")
    blueprint: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: what the learner sees and does; everyday words, no jargon")
    sources: list[str]


class ExcludedExerciseType(StrictModel):
    kind: ExerciseKind
    word_types: list[WordType] = Field(default_factory=list, description="Recommended word types if the admin overrides this exclusion and generates the kind anyway")
    word_subtypes: list[WordSubtype] = Field(default_factory=list, description=WORD_SUBTYPES_DESCRIPTION)
    rationale: str = Field(min_length=1, description="One or two short sentences a 10-year-old can understand explaining why this type does not fit; everyday words, no jargon")


class ExercisePlanProposal(StrictModel):
    assistant_message: str = Field(description="Short, friendly plain-language summary a 10-year-old can understand; no jargon")
    learning_objective: str = Field(min_length=1, description="One short, plain-language sentence a 10-year-old can understand")
    candidates: list[ExerciseTypeCandidate] = Field(max_length=10)
    excluded: list[ExcludedExerciseType] = Field(max_length=10)

    @model_validator(mode="after")
    def unique_kinds(self):
        kinds = [item.kind for item in self.candidates] + [item.kind for item in self.excluded]
        if len(kinds) != len(set(kinds)):
            raise ValueError("The exercise plan must classify each kind at most once")
        return self


class GeneratedExerciseBlueprint(StrictModel):
    """Strict-provider output: JSON examples travel as strings, not open dictionaries."""

    kind: ExerciseKind
    priority: Priority
    rationale: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: why this exercise helps; everyday words, no jargon")
    blueprint: str = Field(min_length=1, description="1-2 short sentences a 10-year-old can understand: what the learner sees and does; everyday words, no jargon")
    sources: list[str]
    example_json: str
    annotations: list[TemplateAnnotation]
    image_hints: list[TemplateImageHint]

    def to_blueprint(self) -> ExerciseBlueprint:
        try:
            example = json.loads(self.example_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON example for {self.kind}") from exc
        if not isinstance(example, dict):
            raise ValueError(f"Example for {self.kind} must decode to a JSON object")
        # These fields render beneath choices in the admin preview. For these
        # two selection kinds they commonly repeat or disclose the answer.
        if self.kind == "translationChoice":
            for item in example.get("items", []):
                for option in item.get("response", {}).get("options", []):
                    option.pop("translation", None)
        elif self.kind == "variantSelection":
            table = example.get("table", {})
            raw_cells = table.get("cells", []) if isinstance(table.get("cells"), list) else []
            flat_cells = [cell for row in raw_cells for cell in row] if _is_nested_cells(raw_cells) else raw_cells
            for cell in flat_cells:
                if not isinstance(cell, dict):
                    continue
                cell.pop("translation", None)
                for slot in cell.get("slots", []) if isinstance(cell.get("slots"), list) else []:
                    if isinstance(slot, dict):
                        slot.pop("translation", None)
        blueprint = ExerciseBlueprint.model_validate({
            "kind": self.kind,
            "priority": self.priority,
            "rationale": self.rationale,
            "blueprint": self.blueprint,
            "sources": self.sources,
            "example": example,
            "annotations": [item.model_dump(mode="json") for item in self.annotations],
            "image_hints": [item.model_dump(mode="json") for item in self.image_hints],
            "image_assets": [],
        })
        blueprint.validate_generated_example()
        return blueprint


class GeneratedBlueprintProposal(StrictModel):
    can_generate: bool
    unavailable_reason: str = Field(description="One short plain-language sentence explaining why no good example can be made; empty string when can_generate is true")
    assistant_message: str = Field(description="Short, friendly plain-language message a 10-year-old can understand; no jargon")
    blueprint: GeneratedExerciseBlueprint


class ExercisePlanGraphResponse(StrictModel):
    assistant_message: str = Field(description="Short, friendly plain-language summary a 10-year-old can understand; no jargon")
    plan: ExercisePlanProposal
