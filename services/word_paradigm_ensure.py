"""Phase 3 slice 1: paradigm infrastructure ensure for confirmed words (plan §6 Step 6).

For each distinct rule among a word's admin-chosen suitability triples
(`word_tasks.details.suitability_review.chosen`, captured at Confirm):

- ensure a `WordRuleAssignment` (regular or irregular-specific rule alike —
  §11.7: irregulars are never excluded, they get their own tables);
- resolve the rule's `GrammarRuleRow`s by (table_no, position) — rules with
  no rows yet are reported `blocked_no_rows` (the step-1 backlog of 124),
  never silently skipped;
- fill missing `WordForm`s via the generative forms call (same contract as
  the light pipeline: "" = no form in that cell, never invent).

Commits per rule so a mid-run failure keeps completed rules. The word's
task stays `partial` — exercises are the writer slice (Step 7/8), next.
"""

import uuid
from typing import Callable, Iterator

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from crud.table_data import get_or_create_word_form, get_or_create_word_rule_assignment
from models.base_words import BaseWord
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment


def chosen_triples(task) -> list[dict]:
    """Chosen suitability triples stored on a task at Confirm (may be [])."""
    details = getattr(task, "details", None) or {}
    review = details.get("suitability_review") or {}
    return list(review.get("chosen") or [])


def task_paradigms_generated(task) -> bool:
    """True iff a completed paradigm-ensure report is stored on this task.

    Definition (split steps 4/5): `details.paradigm_ensure` is a non-empty
    report for at least one rule and is not `partial`. The streamed ensure
    persists `partial: True` after every finished rule and replaces it
    with the full report on completion; a run crashed mid-stream therefore
    stays `partial` and does not make the word exercise-eligible.
    """
    details = getattr(task, "details", None) or {}
    report = details.get("paradigm_ensure")
    if not isinstance(report, dict) or not report or report.get("partial"):
        return False
    totals = report.get("totals") or {}
    return bool(report.get("rules")) or int(totals.get("rules") or 0) > 0


def word_paradigms_generated(db: Session, word_id) -> bool:
    """Per-word step-5 eligibility: paradigms already generated for the word
    (completed report on its latest task; see task_paradigms_generated)."""
    from models.word_tasks import WordTask

    task = (
        db.query(WordTask)
        .filter_by(base_word_id=word_id)
        .order_by(WordTask.updated_at.desc())
        .first()
    )
    return task_paradigms_generated(task) if task else False


def paradigms_generated_map(db: Session, word_ids) -> dict:
    """Batch version of word_paradigms_generated: one query for the latest
    task per word, keyed by word id (missing words map to False)."""
    from models.word_tasks import WordTask

    ids = list(dict.fromkeys(word_ids))
    result: dict = {wid: False for wid in ids}
    if not ids:
        return result
    seen: set = set()
    tasks = (
        db.query(WordTask)
        .filter(WordTask.base_word_id.in_(ids))
        .order_by(WordTask.updated_at.desc())
        .all()
    )
    for task in tasks:
        if task.base_word_id in seen:
            continue
        seen.add(task.base_word_id)
        result[task.base_word_id] = task_paradigms_generated(task)
    return result


def eligible_generation_words(db: Session) -> list[dict]:
    """Words that passed step 3 (steps 4/5 picker source): confirmed words
    whose task captured non-empty suitability choices at Confirm. Each row
    carries `paradigms_generated`/`exercise_eligible` for the step-5 gate."""
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask

    latest_by_word: dict = {}
    tasks = (
        db.query(WordTask)
        .order_by(WordTask.updated_at.desc())
        .all()
    )
    for task in tasks:
        if task.base_word_id in latest_by_word:
            continue
        chosen = chosen_triples(task)
        if chosen:
            latest_by_word[task.base_word_id] = (task, chosen)
    from services.exercise_linkage import exercise_status_counts_by_word

    # Draft/approved counts over ALL linkage paths (column axis + item
    # family), matching list_word_exercises/approve — one batched sweep
    # instead of a per-word column-only query (mesa's translation drafts
    # were invisible in the picker under the old count).
    status_counts_by_word = exercise_status_counts_by_word(
        db, list(latest_by_word)
    )

    words: list[dict] = []
    for word_id, (task, chosen) in latest_by_word.items():
        word = db.get(BaseWord, word_id)
        if word is None:
            continue
        category = db.get(WordCategory, word.word_category_id)
        assignments_count = (
            db.query(WordRuleAssignment).filter_by(base_word_id=word.id).count()
        )
        forms_count = (
            db.query(WordForm)
            .join(
                WordRuleAssignment,
                WordForm.word_rule_assignment_id == WordRuleAssignment.id,
            )
            .filter(WordRuleAssignment.base_word_id == word.id)
            .count()
        )
        status_counts = status_counts_by_word.get(word.id, {})
        # Actual generated forms per rule, so the UI can show the words
        # themselves (label: form), not just counts.
        from models.grammar_rule_rows import GrammarRuleRow as _Row

        generated_forms = []
        assignments = (
            db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all()
        )
        # Composite words (cached agent decomposition): simple-rule forms
        # display as clitic + stem form when the stem paradigm exists.
        _decomp_words = cached_decomposition(db, word)
        _profile_words = _language_profile(db, word.language_id)
        _stem_words = _stem_word_for(db, word, _decomp_words) if _decomp_words else None
        _stem_forms_by_key: dict = {}
        if _stem_words is not None:
            for _sa in db.query(WordRuleAssignment).filter_by(base_word_id=_stem_words.id).all():
                for _sf in db.query(WordForm).filter_by(word_rule_assignment_id=_sa.id).all():
                    _stem_forms_by_key[(_sa.grammar_rule_id, _sf.grammar_rule_row_id)] = _sf.form

        _composite_forms_by_key: dict = {}
        for _ca in assignments:
            for _cf in db.query(WordForm).filter_by(word_rule_assignment_id=_ca.id).all():
                _composite_forms_by_key[(_ca.grammar_rule_id, _cf.grammar_rule_row_id)] = _cf.form

        def _display_form(form, row, rule_id):
            if _stem_words is None:
                return form.form
            clitic = clitic_for_label(_decomp_words, row.label, _profile_words)
            composite_form = _composite_forms_by_key.get((rule_id, row.id))
            specs = blueprint_part_specs_by_row(db, rule_id)
            blueprint_has_pronoun_part = any(
                part.get("role") == "pronoun"
                for row_parts in specs.values() for part in row_parts
            )
            # A blueprint without a separate pronoun component represents a
            # whole-token form (including any language-specific attachment).
            if composite_form and not blueprint_has_pronoun_part:
                return composite_form
            stem_form = _stem_forms_by_key.get((rule_id, row.id))
            if clitic and stem_form:
                return f"{clitic} {stem_form}"
            return form.form
        for assignment in assignments:
            rule_row = db.get(GrammarRule, assignment.grammar_rule_id)
            # Composite words: display forms are sourced from the STEM
            # lexeme's assignment (composite assignments stay form-less
            # except enclitic imperatives, handled in _display_form).
            source_assignment = assignment
            if _stem_words is not None:
                _stem_assignment = (
                    db.query(WordRuleAssignment)
                    .filter_by(base_word_id=_stem_words.id, grammar_rule_id=assignment.grammar_rule_id)
                    .one_or_none()
                )
                if _stem_assignment is not None:
                    source_assignment = _stem_assignment
            form_rows = (
                db.query(WordForm, _Row)
                .join(_Row, WordForm.grammar_rule_row_id == _Row.id)
                .filter(WordForm.word_rule_assignment_id == source_assignment.id)
                .order_by(_Row.table_no, _Row.position)
                .all()
            )
            if not form_rows and source_assignment is not assignment:
                form_rows = (
                    db.query(WordForm, _Row)
                    .join(_Row, WordForm.grammar_rule_row_id == _Row.id)
                    .filter(WordForm.word_rule_assignment_id == assignment.id)
                    .order_by(_Row.table_no, _Row.position)
                    .all()
                )
            if form_rows:
                generated_forms.append(
                    {
                        "grammar_rule_id": str(assignment.grammar_rule_id),
                        "rule_name": rule_row.name if rule_row else None,
                        "forms": [
                            {
                                "label": row.label,
                                "form": _display_form(form, row, assignment.grammar_rule_id),
                            }
                            for form, row in form_rows
                        ],
                    }
                )
        # Parts-based (multiword) rules store no forms under themselves —
        # their parts live under the auxiliary word and this word's own
        # token rule. Assemble those already-stored single-token forms
        # transiently for display only; nothing is written (design §8).
        ensure_report = (task.details or {}).get("paradigm_ensure")
        seen_rule_ids = {g["grammar_rule_id"] for g in generated_forms}
        for entry in _assembled_multiword_forms(db, word, ensure_report):
            if entry["grammar_rule_id"] not in seen_rule_ids:
                generated_forms.append(entry)
        words.append(
            {
                "base_word_id": str(word.id),
                "word_text": word.text,
                "category_slug": category.slug if category else None,
                "task_status": task.status,
                "chosen_count": len(chosen),
                "assignments_count": assignments_count,
                "forms_count": forms_count,
                "drafts_count": status_counts.get("draft", 0),
                "approved_count": status_counts.get("approved", 0),
                "paradigm_ensure": (task.details or {}).get("paradigm_ensure"),
                # Step 5 (exercises) is gated per word on this flag: a
                # completed (non-partial) paradigm-ensure report on the
                # word's latest chosen task. Cheap: read from the report
                # already loaded above, no extra queries.
                "paradigms_generated": task_paradigms_generated(task),
                "exercise_eligible": task_paradigms_generated(task),
                "generated_forms": generated_forms,
            }
        )
    words.sort(key=lambda w: w["word_text"])
    return words




def _assignment_for(db: Session, word_id, rule_id) -> WordRuleAssignment:
    """Get-or-create the assignment, surviving a concurrent-insert race.

    Two overlapping ensure runs (double-click, second tab) can both pass the
    existence query and collide on the unique (word, rule) constraint;
    the loser rolls back and re-reads the winner's row instead of 500ing.
    """
    try:
        return get_or_create_word_rule_assignment(db, word_id, rule_id, commit=False)
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(WordRuleAssignment)
            .filter_by(base_word_id=word_id, grammar_rule_id=rule_id)
            .one_or_none()
        )
        if existing is None:
            raise
        return existing


def _rule_is_multiword_construction(db: Session, rule_id) -> bool:
    """True when the rule's blueprint examples build multiword cells.

    Design (plan §8, §11.3/§12): a WordForm is always ONE token of ONE word
    ("he" is a form of *haber*, "corrido" of *correr*). Multiword cells
    ("he corrido", "voy a abrir", "estoy corriendo") are decomposed into
    ordered parts (part_index 0..n, each part = one word's form) at the
    exercise level — never stored as a single WordForm. Detected from the
    template examples: a slot with >1 parts, a multiword slot value, or a
    multi-element cell value list.
    """
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate

    template_row = (
        db.query(GrammarRuleExerciseTemplate).filter_by(grammar_rule_id=rule_id).one_or_none()
    )
    if template_row is None:
        return False
    paradigm_kinds = {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}
    for blueprint in (template_row.template or {}).get("exercise_blueprints") or []:
        if blueprint.get("kind") not in paradigm_kinds:
            continue
        # A multiword slot VALUE only proves a multiword paradigm cell in
        # table/wordTransformation blueprints; in sentence kinds slots are
        # sentence fragments and legitimately contain spaces.
        slot_value_is_cell = blueprint.get("kind") in ("table", "wordTransformation")
        cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
        for cell_column in cells:
            if not isinstance(cell_column, list):
                continue
            for cell in cell_column:
                if not isinstance(cell, dict):
                    continue
                # Multi-element cell value list whose slots carry distinct
                # part roles (verb + participle, pronoun + auxiliary +
                # participle): one compound cell decomposed per part, not
                # packed independent items (same role throughout).
                cell_values = cell.get("value")
                if isinstance(cell_values, list) and len(cell_values) > 1:
                    part_roles = {
                        part.get("role")
                        for slot in cell.get("slots") or []
                        if isinstance(slot, dict)
                        for part in slot.get("parts") or []
                        if isinstance(part, dict) and part.get("role")
                    }
                    if len(part_roles) >= 2:
                        return True
                for slot in cell.get("slots") or []:
                    if not isinstance(slot, dict):
                        continue
                    if len(slot.get("parts") or []) > 1:
                        return True
                    value = slot.get("value")
                    if slot_value_is_cell and isinstance(value, str) and " " in value.strip():
                        return True
    return False


def _language_profile(db: Session, language_id):
    from services.language_profiles import get_profile

    return get_profile(db, language_id)


def multiword_part_templates(db: Session, rule_id) -> list[dict]:
    """Ordered part templates for a multiword-construction rule's cells.

    Taken from the blueprint example with the richest parts decomposition
    (prefer wordTransformation, then table): each template part is
    {"role", "mode", "base_word", "source_kind"} in cell order — e.g. pretérito perfecto:
    [{role "verb", base_word "haber"}, {role "participle", base_word "hablar"}].
    Renumbered sequentially (slot-local indexes in examples restart at 0).

    Combined blueprints (table.kinds len>1): per-part slots (one part per
    slot) flatten across slots, each part keeping its slot's kind as
    source_kind; whole-form slots (every slot repeats all parts) dedupe
    to the slot matching the blueprint's scalar kind (else the first).
    """
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate

    template_row = (
        db.query(GrammarRuleExerciseTemplate).filter_by(grammar_rule_id=rule_id).one_or_none()
    )
    if template_row is None:
        return []
    priority = {"wordTransformation": 0, "table": 1, "sentenceTransformation": 2, "variantSelection": 3}
    best: list[dict] | None = None
    best_priority = 99
    for blueprint in (template_row.template or {}).get("exercise_blueprints") or []:
        kind = blueprint.get("kind")
        if kind not in priority:
            continue
        cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
        if not cells or not cells[0]:
            continue
        first_cell = cells[0][0]
        if not isinstance(first_cell, dict):
            continue
        slots = [s for s in (first_cell.get("slots") or []) if isinstance(s, dict)]
        parts_per_slot = [
            [p for p in (s.get("parts") or []) if isinstance(p, dict)] for s in slots
        ]
        whole_form = (
            len(slots) > 1
            and all(len(sp) > 1 for sp in parts_per_slot)
            and len({len(sp) for sp in parts_per_slot}) == 1
        )
        if whole_form:
            chosen = next(
                (i for i, s in enumerate(slots) if s.get("kind") == kind), 0
            )
            slots, parts_per_slot = [slots[chosen]], [parts_per_slot[chosen]]
        parts: list[dict] = []
        for slot, slot_parts in zip(slots, parts_per_slot):
            if slot_parts:
                for part in slot_parts:
                    parts.append({
                        "role": part.get("role"),
                        "mode": part.get("mode"),
                        "base_word": part.get("baseWord"),
                        "value": part.get("value"),
                        "source_rule_id": part.get("sourceRuleId") or part.get("ruleId"),
                        "source_kind": slot.get("kind"),
                    })
            elif isinstance(slot.get("value"), str) and " " in slot["value"].strip():
                for token in slot["value"].split():
                    parts.append({"role": None, "mode": None, "base_word": None,
                                  "source_rule_id": None, "source_kind": slot.get("kind")})
        if len(parts) >= 2 and priority[kind] < best_priority:
            best = parts
            best_priority = priority[kind]
    return best or []


# Segment aliases collapsing label variants of the same person group to one
# representative segment: 'nosotros/nosotras' ~ 'nosotros', standalone
# 'Usted' ~ 'Él/Ella/Usted' ~ 'él', 'Ustedes' ~ 'ellos/ellas/ustedes'.
# Structural label normalization only — no form/morphology knowledge.
def person_key(label: str, profile=None) -> str:
    """Normalize label segments using aliases configured for its language."""
    key = (label or "").strip().casefold()
    # Row labels sometimes append a comma-delimited qualifier (e.g. a
    # negative-form annotation); only the grammatical label is a person key.
    key = key.split(",", 1)[0].strip()
    canonical: list[str] = []
    for segment in key.split("/"):
        segment = segment.strip()
        if not segment:
            continue
        segment = (profile.person_aliases if profile else {}).get(segment, segment)
        if segment not in canonical:
            canonical.append(segment)
    return "/".join(canonical)


def _find_aux_rule(db: Session, aux_text: str, compound_rule, source_rule_id=None):
    """Resolve an auxiliary rule only from explicit blueprint metadata.

    Rule names and coincidental label overlap cannot reliably identify a
    tense. Missing metadata deliberately leaves the compound form partial
    for review rather than selecting a potentially wrong tense.
    """
    if not source_rule_id:
        return None
    try:
        source_id = uuid.UUID(str(source_rule_id))
    except (ValueError, TypeError):
        return None
    rule = db.get(GrammarRule, source_id)
    if rule is None or rule.language_id != compound_rule.language_id:
        return None
    return rule

def find_form_by_row_label(db: Session, base_word_id, row_label: str, preferred_rule_id=None):
    """A word's form at the paradigm row with this label, across its rules.
    Label comparison is person-normalized (Él/Ella/Usted ~ Él/Ella); forms
    under the preferred (tense-matched) rule win over other rules' forms."""
    base_word = db.get(BaseWord, base_word_id)
    profile = _language_profile(db, base_word.language_id) if base_word else None
    wanted = person_key(row_label, profile)
    rows = (
        db.query(WordForm, GrammarRuleRow, WordRuleAssignment)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .join(GrammarRuleRow, WordForm.grammar_rule_row_id == GrammarRuleRow.id)
        .filter(WordRuleAssignment.base_word_id == base_word_id)
        .all()
    )
    fallback = None
    for form, row, assignment in rows:
        if person_key(row.label, profile) != wanted:
            continue
        if preferred_rule_id is not None and assignment.grammar_rule_id == preferred_rule_id:
            return form
        if fallback is None:
            fallback = form
    return fallback


def find_own_token_form(db: Session, word: BaseWord, role: str | None):
    """The target word's own-token form (participle/gerund) from its own rule.

    Role-matching rules first (gerund -> gerundio rules, participle ->
    participle rules): a label match under an unrelated rule (the
    participle rule's "abrir" row) must not satisfy a gerund part.
    """
    keyword = {"participle": "participle", "gerund": "gerund"}.get(role or "")
    assignments = db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all()

    def _forms_of(assignment):
        return (
            db.query(WordForm, GrammarRuleRow)
            .join(GrammarRuleRow, WordForm.grammar_rule_row_id == GrammarRuleRow.id)
            .filter(WordForm.word_rule_assignment_id == assignment.id)
            .all()
        )

    if keyword:
        for assignment in assignments:
            rule = db.get(GrammarRule, assignment.grammar_rule_id)
            if not rule or keyword not in rule.name.lower():
                continue
            forms = _forms_of(assignment)
            for form, row in forms:
                if row.label == word.text:
                    return form
            if forms:
                return forms[0][0]
    for assignment in assignments:
        for form, row in _forms_of(assignment):
            if row.label == word.text:
                return form
    return None


def blueprint_part_specs_by_row(db: Session, rule_id) -> dict[str, list[dict]]:
    """Per-row part specs parsed from the rule's blueprint example cells,
    keyed by normalized row label. Unlike multiword_part_templates (first
    cell only), selection values differ per row (e.g. pronoun tokens), so
    specs are captured for every row. No language knowledge: role/mode/
    base_word/value come straight from the blueprint JSON."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate

    rule = db.get(GrammarRule, rule_id)
    profile = _language_profile(db, rule.language_id) if rule else None
    template_row = (
        db.query(GrammarRuleExerciseTemplate).filter_by(grammar_rule_id=rule_id).one_or_none()
    )
    if template_row is None:
        return {}
    priority = {"wordTransformation": 0, "table": 1}
    blueprints = sorted(
        (template_row.template or {}).get("exercise_blueprints") or [],
        key=lambda bp: priority.get(bp.get("kind"), 99),
    )
    fallback: dict[str, list[dict]] = {}
    for blueprint in blueprints:
        if blueprint.get("kind") not in priority:
            continue
        table = ((blueprint.get("example") or {}).get("table") or {})
        rows = table.get("rows") or []
        cells = table.get("cells") or []
        if not rows or not cells:
            continue
        # Cells are [row][column] in the blueprints (outer index = paradigm
        # row), transposed relative to a naive reading — detect orientation
        # against rows/columns lengths instead of assuming either.
        columns = table.get("columns") or []
        row_major = len(cells) == len(rows) and (
            not columns or len(cells[0]) == len(columns) if cells else True
        )
        per_label: dict[str, list[dict]] = {}
        for index, entry in enumerate(rows):
            label = entry.get("label") if isinstance(entry, dict) else str(entry)
            specs: list[dict] | None = None
            row_cells = []
            if row_major:
                if index < len(cells) and isinstance(cells[index], list):
                    row_cells = cells[index]
            else:
                for column in cells:
                    if isinstance(column, list) and index < len(column):
                        row_cells.append(column[index])
            for cell in row_cells:
                if not isinstance(cell, dict):
                    continue
                parts: list[dict] = []
                for slot in cell.get("slots") or []:
                    if not isinstance(slot, dict):
                        continue
                    slot_parts = slot.get("parts") or []
                    if slot_parts:
                        for part in slot_parts:
                            if isinstance(part, dict):
                                parts.append({
                                    "role": part.get("role"),
                                    "mode": part.get("mode"),
                                    "base_word": part.get("baseWord"),
                                    "value": part.get("value"),
                                })
                    elif isinstance(slot.get("value"), str) and slot["value"].strip():
                        for token in slot["value"].split():
                            parts.append({
                                "role": None, "mode": None,
                                "base_word": None, "value": token,
                            })
                if len(parts) >= 2:
                    specs = parts
                    break
                if parts and specs is None:
                    specs = parts
            if specs:
                per_label[person_key(label or "", profile)] = specs
        if any(len(specs) >= 2 for specs in per_label.values()):
            return per_label
        if per_label and not fallback:
            fallback = per_label
    return fallback


def _normalize_decomposition(raw, profile=None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    stem = str(raw.get("stem_word") or "").strip()
    if not stem or " " in stem:
        return None
    clitic_by_label = {}
    for label, token in (raw.get("clitic_by_label") or {}).items():
        token = str(token or "").strip()
        if token and " " not in token:
            clitic_by_label[person_key(str(label), profile)] = token
    return {
        "stem_word": stem,
        "is_composite": bool(raw.get("is_composite")),
        "clitic_by_label": clitic_by_label,
    }


def clitic_for_label(decomp: dict | None, row_label: str | None, profile=None) -> str | None:
    """Clitic token for a row label from an agent decomposition, tolerant of
    label variants across rules (e.g. agent key 'Ellos' vs row label
    'ellos/ellas/ustedes'): exact normalized key first, then any
    '/'-separated segment of the label, then any stored key that is one
    of the label's segments."""
    if not decomp:
        return None
    # Canonicalize stored keys too: decompositions persisted under an
    # older person_key ('él/ella') must match the current canonical key
    # ('él'), and raw agent keys may use short variants ('Ellos').
    mapping: dict[str, str] = {}
    for stored_key, token in (decomp.get("clitic_by_label") or {}).items():
        mapping.setdefault(person_key(str(stored_key), profile), token)
    key = person_key(row_label or "", profile)
    if key in mapping:
        return mapping[key]
    segments = [segment.strip() for segment in key.split("/")]
    for segment in segments:
        if segment in mapping:
            return mapping[segment]
    for stored_key, token in mapping.items():
        if stored_key in segments:
            return token
    return None


def _latest_word_task(db: Session, word: BaseWord):
    from models.word_tasks import WordTask

    return (
        db.query(WordTask)
        .filter_by(base_word_id=word.id)
        .order_by(WordTask.updated_at.desc())
        .first()
    )


def cached_decomposition(db: Session, word: BaseWord) -> dict | None:
    """Agent decomposition of a word into lexemes, read from the word's
    latest task details (written by decompose_word at ensure time) or the
    session cache. Read-only: never calls the agent."""
    cache = db.info.setdefault("lexeme_decompositions", {})
    key = str(word.id)
    if key in cache:
        return cache[key]
    task = _latest_word_task(db, word)
    raw = ((task.details or {}).get("lexeme_decomposition") if task else None)
    normalized = _normalize_decomposition(raw, _language_profile(db, word.language_id))
    cache[key] = normalized
    return normalized


def decompose_word(db: Session, word: BaseWord, *, decompose_fn=None, row_labels=None) -> dict | None:
    """One agent call decomposing a lemma that may fuse several words
    (e.g. a reflexive infinitive -> stem lemma + clitic tokens per person
    label). Cached on the word's latest task so later runs/rules reuse it.
    Returns None when the agent finds no decomposition."""
    cached = cached_decomposition(db, word)
    if cached is not None:
        return cached
    if decompose_fn is None:
        from services.word_light_generation import make_generative_decomposition_fn

        language = db.get(Language, word.language_id)
        decompose_fn = make_generative_decomposition_fn(
            target_language_name=(language.name if language else "") or "the target language"
        )
    try:
        raw = decompose_fn(word.text, list(row_labels or []))
    except Exception:
        return None
    normalized = _normalize_decomposition(raw, _language_profile(db, word.language_id))
    if normalized is None:
        return None
    db.info.setdefault("lexeme_decompositions", {})[str(word.id)] = normalized
    task = _latest_word_task(db, word)
    if task is not None:
        task.details = {**(task.details or {}), "lexeme_decomposition": normalized}
        db.commit()
    return normalized


def _ensure_stem_word(db: Session, word: BaseWord, decomp: dict):
    """Create (or reuse) the stem lexeme BaseWord for a composite word and
    queue it unfinished like auxiliaries. Caller commits."""
    from crud.table_data import get_or_create_base_word
    from crud.word_tasks import get_or_create_task
    from models.word_categories import WordCategory

    verb_category = db.query(WordCategory).filter_by(slug="verb").one_or_none()
    if verb_category is None:
        verb_category = db.get(WordCategory, word.word_category_id)
    stem_word = get_or_create_base_word(
        db, decomp["stem_word"], word.language_id, verb_category.id, commit=False
    )
    get_or_create_task(
        db, stem_word.id, "sentence_stub",
        depth=1,
        reason=f"stem lexeme of composite word {word.text!r}",
        suggested_category_id=verb_category.id,
        details={"stem_for": word.text},
        commit=False,
    )
    return stem_word


def _stem_word_for(db: Session, word: BaseWord, decomp: dict | None) -> BaseWord | None:
    if not decomp or not decomp.get("is_composite"):
        return None
    return (
        db.query(BaseWord)
        .filter_by(text=decomp["stem_word"], language_id=word.language_id)
        .first()
    )


def find_stem_form(db: Session, stem_word: BaseWord, compound_rule_name: str, row_label: str):
    """Stem lexeme's stored form at this row, from the stem rule whose name
    best overlaps the compound rule's name (generic token scoring)."""
    import re

    compound_tokens = {
        t for t in re.findall(r"[a-záéíóúñ]+", (compound_rule_name or "").lower())
        if len(t) > 3
    }
    profile = _language_profile(db, stem_word.language_id)
    wanted = person_key(row_label or "", profile)
    best = None
    best_score = -1
    assignments = db.query(WordRuleAssignment).filter_by(base_word_id=stem_word.id).all()
    for assignment in assignments:
        rule = db.get(GrammarRule, assignment.grammar_rule_id)
        forms = (
            db.query(WordForm, GrammarRuleRow)
            .join(GrammarRuleRow, WordForm.grammar_rule_row_id == GrammarRuleRow.id)
            .filter(WordForm.word_rule_assignment_id == assignment.id)
            .all()
        )
        # Exact label wins within the assignment; canonical (segment-aware)
        # person_key equality is the fallback for label variants such as
        # stem-rule 'nosotros' vs compound-rule 'nosotros/nosotras'.
        match = next(
            (f for f, r in forms if (r.label or "").strip().casefold() == (row_label or "").strip().casefold()),
            None,
        ) or next((f for f, r in forms if person_key(r.label, profile) == wanted), None)
        if match is None:
            continue
        rule_tokens = {
            t for t in re.findall(r"[a-záéíóúñ]+", (rule.name or "").lower())
            if len(t) > 3
        }
        score = len(compound_tokens & rule_tokens)
        if score > best_score:
            best = match
            best_score = score
    return best


def _assembled_multiword_forms(db: Session, word: BaseWord, ensure_report) -> list[dict]:
    """Display-only assembly of parts-based rules' cells (e.g. "he corrido").

    Reads ONLY already-stored single-token forms: the auxiliary forms named
    in the stored prerequisite report (its rule_name pins the tense) and
    this word's own token (participle/gerund). Mirrors the writer's part
    order in services/exercise_writer.py. Nothing is written — the DB
    keeps the parts separate (plan §8: a WordForm is one token of one word).

    Cheap by construction: one template/rows lookup per parts-based rule
    and per-(word, role) / per-(aux, rule) caches for the call — no
    all-rules scan and no aux-rule detection per row.
    """
    if not ensure_report:
        return []
    reports = [
        r for r in (ensure_report.get("rules") or [])
        if r.get("status") == "blocked_multiword" and r.get("grammar_rule_id")
    ]
    if not reports:
        return []

    profile = _language_profile(db, word.language_id)

    aux_word_cache: dict[str, BaseWord | None] = {}
    aux_forms_cache: dict[tuple[str, str | None], dict[str, str]] = {}
    rule_by_name_cache: dict[str, GrammarRule | None] = {}
    own_token_cache: dict[str | None, str | None] = {}

    def aux_forms(aux_text: str, rule_name: str | None) -> dict[str, str]:
        key = (aux_text, rule_name)
        if key in aux_forms_cache:
            return aux_forms_cache[key]
        forms_map: dict[str, str] = {}
        if aux_text not in aux_word_cache:
            aux_word_cache[aux_text] = (
                db.query(BaseWord)
                .filter_by(text=aux_text, language_id=word.language_id)
                .first()
            )
        aux_word = aux_word_cache[aux_text]
        if aux_word is not None and rule_name:
            if rule_name not in rule_by_name_cache:
                rule_by_name_cache[rule_name] = (
                    db.query(GrammarRule).filter_by(name=rule_name).first()
                )
            aux_rule = rule_by_name_cache[rule_name]
            if aux_rule is not None:
                assignment = (
                    db.query(WordRuleAssignment)
                    .filter_by(base_word_id=aux_word.id, grammar_rule_id=aux_rule.id)
                    .one_or_none()
                )
                if assignment is not None:
                    for form, row in (
                        db.query(WordForm, GrammarRuleRow)
                        .join(
                            GrammarRuleRow,
                            WordForm.grammar_rule_row_id == GrammarRuleRow.id,
                        )
                        .filter(WordForm.word_rule_assignment_id == assignment.id)
                        .all()
                    ):
                        forms_map[person_key(row.label, profile)] = form.form
        aux_forms_cache[key] = forms_map
        return forms_map

    _decomp_all = cached_decomposition(db, word)
    _stem_word_all = (
        _stem_word_for(db, word, _decomp_all)
        if _decomp_all and _decomp_all.get("is_composite")
        else None
    )

    def own_token(role: str | None) -> str | None:
        if role not in own_token_cache:
            # Composite words: participle/gerund parts are forms of the
            # stem lexeme the agent decomposition identified.
            lookup_word = _stem_word_all or word
            form = find_own_token_form(db, lookup_word, role)
            own_token_cache[role] = form.form if form else None
        return own_token_cache[role]

    out: list[dict] = []
    for report in reports:
        try:
            rule_id = uuid.UUID(report["grammar_rule_id"])
        except (ValueError, TypeError):
            continue
        templates = multiword_part_templates(db, rule_id)
        if not templates:
            continue
        prerequisites = report.get("prerequisites") or {}
        aux_by_word = {
            (a.get("word") or "").lower(): a
            for a in (prerequisites.get("auxiliary") or [])
            if a.get("word")
        }
        rows = (
            db.query(GrammarRuleRow)
            .filter_by(grammar_rule_id=rule_id)
            .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
            .all()
        )
        # Per-row blueprint specs: pronoun-selection parts resolve via the
        # agent decomposition (clitic token per row label) + stem forms.
        specs_by_label = blueprint_part_specs_by_row(db, rule_id)
        if any(
            p.get("role") == "pronoun"
            for _specs in specs_by_label.values()
            for p in _specs
        ):
            _decomp = cached_decomposition(db, word)
            if _decomp and _decomp.get("is_composite"):
                _stem_word = _stem_word_for(db, word, _decomp)
                if _stem_word is not None:
                    assembled_refl = []
                    for row in rows:
                        row_specs = specs_by_label.get(person_key(row.label, profile)) or []
                        tokens: list[str] = []
                        complete = True
                        for part in row_specs:
                            if part.get("role") == "pronoun":
                                token = clitic_for_label(_decomp, row.label, profile)
                                if not token:
                                    complete = False
                                    break
                                tokens.append(token)
                            elif part.get("mode") == "transformation":
                                stem_form = find_stem_form(
                                    db, _stem_word, report.get("rule_name") or "", row.label
                                )
                                if stem_form is None:
                                    complete = False
                                    break
                                tokens.append(stem_form.form)
                            elif part.get("role") == "literal":
                                tokens.append(part.get("value") or "")
                            elif part.get("mode") == "selection":
                                tokens.append(part.get("value") or "")
                            else:
                                complete = False
                                break
                        if complete and tokens:
                            assembled_refl.append(
                                {"label": row.label, "form": " ".join(tokens)}
                            )
                    if assembled_refl:
                        out.append(
                            {
                                "grammar_rule_id": str(rule_id),
                                "rule_name": report.get("rule_name"),
                                "forms": assembled_refl,
                            }
                        )
            continue
        assembled: list[dict] = []
        for row in rows:
            templates_for_row = templates
            parts: list[str] = []
            complete = True
            for template in templates_for_row:
                role = template.get("role")
                base_text = (template.get("base_word") or "").lower()
                if role == "literal":
                    parts.append(template.get("value") or "")
                elif (
                    template.get("source_rule_id") or base_text in profile.auxiliary_words
                ) and base_text != word.text.lower():
                    aux_entry = aux_by_word.get(base_text)
                    if aux_entry is None:
                        complete = False
                        break
                    value = aux_forms(base_text, aux_entry.get("rule_name")).get(
                        person_key(row.label, profile)
                    )
                    if value is None:
                        complete = False
                        break
                    parts.append(value)
                elif template.get("source_rule_id") and base_text == word.text.lower():
                    source_rule_id = template.get("source_rule_id")
                    try:
                        source_rule_uuid = uuid.UUID(str(source_rule_id))
                    except (ValueError, TypeError):
                        complete = False
                        break
                    form = find_form_by_row_label(
                        db, word.id, row.label, preferred_rule_id=source_rule_uuid
                    )
                    if form is None:
                        complete = False
                        break
                    parts.append(form.form)
                elif role == "infinitive":
                    parts.append(word.text)
                elif role in ("participle", "gerund"):
                    value = own_token(role)
                    if value is None:
                        complete = False
                        break
                    parts.append(value)
                else:
                    # role=None (tokenized plain values) and any other role
                    # cannot be resolved to a stored form — never fall back
                    # to an unrelated own-token form (the 'corrido corrido' bug).
                    complete = False
                    break
            if complete and parts:
                assembled.append({"label": row.label, "form": " ".join(parts)})
        if assembled:
            out.append(
                {
                    "grammar_rule_id": str(rule_id),
                    "rule_name": report.get("rule_name"),
                    "forms": assembled,
                }
            )
    return out


def _find_rule_for_word_token(db: Session, *, keyword: str, word_text: str):
    """Rule owning a word's own token (participle/gerund/present forms).

    Prefers a rule whose paradigm rows contain a row labelled with the word
    itself (irregular-participles rows are lemmas), else the first rule
    whose name contains the keyword and has rows.
    """
    candidates = [
        r for r in db.query(GrammarRule).all()
        if keyword.lower() in r.name.lower()
    ]
    with_label = []
    with_rows = []
    for rule in candidates:
        rows = db.query(GrammarRuleRow).filter_by(grammar_rule_id=rule.id).all()
        if not rows:
            continue
        with_rows.append(rule)
        if any(row.label == word_text for row in rows):
            with_label.append(rule)
    return (with_label or with_rows or [None])[0]


def _ensure_multiword_prerequisites(db, word, rule, forms_generator, decompose_fn=None) -> dict:
    """Ensure the single-token ingredients of this word's multiword cells.

    Auxiliary parts (haber/ir/estar) are forms of the auxiliary word under
    its own rule; the target word's own part (participle/gerund) is a form
    under its own token rule. The compound rule itself stores no forms —
    the writer assembles ordered parts into cells (plan §8).
    """
    from crud.table_data import get_or_create_base_word
    from crud.word_tasks import get_or_create_task
    from models.word_categories import WordCategory

    summary: dict = {"auxiliary": [], "own_token": None, "decomposition": None}
    profile = _language_profile(db, word.language_id)
    templates = multiword_part_templates(db, rule.id)
    aux_texts = sorted({
        p["base_word"].lower()
        for p in templates
        if p.get("base_word") and (
            # Profile-listed auxiliaries are always aux parts. A
            # sourceRuleId alone only marks an aux part when the part is
            # not a verb/form part: those are the target word's own part
            # (their base word may be a blueprint example lexeme).
            p["base_word"].casefold() in profile.auxiliary_words
            or (p.get("source_rule_id") and p.get("role") not in ("verb", "form"))
        )
        and p["base_word"].lower() != word.text.lower()
    })
    verb_category = db.query(WordCategory).filter_by(slug="verb").one_or_none()
    if verb_category is None:  # fallback: the target verb's own category
        verb_category = db.get(WordCategory, word.word_category_id)
    for aux_text in aux_texts:
        entry = {"word": aux_text, "rule_name": None, "status": "missing_rule"}
        if verb_category is not None:
            aux_word = get_or_create_base_word(
                db, aux_text, word.language_id, verb_category.id, commit=False
            )
            # Auxiliary words are added unfinished: queue them like stubs
            # (depth=1) so the admin runs step 3 (suitability + Confirm) and
            # then step 4 for them too. Existing active tasks are reused.
            get_or_create_task(
                db, aux_word.id, "sentence_stub",
                depth=1,
                reason=f"auxiliary prerequisite for {word.text!r} ({rule.name})",
                suggested_category_id=verb_category.id,
                details={"auxiliary_for": word.text, "compound_rule": rule.name},
                commit=False,
            )
            db.commit()
            source_rule_id = next(
                (p.get("source_rule_id") for p in templates
                 if (p.get("base_word") or "").casefold() == aux_text),
                None,
            )
            aux_rule = _find_aux_rule(db, aux_text, rule, source_rule_id)
            if aux_rule is not None:
                sub = _ensure_one_rule(db, aux_word, str(aux_rule.id), forms_generator, _depth=1)
                entry = {
                    "word": aux_text,
                    "rule_name": sub["rule_name"],
                    "status": sub["status"],
                    "forms_created": sub["forms_created"],
                    "forms_existing": sub["forms_existing"],
                }
        summary["auxiliary"].append(entry)

    own_rule_ids = {
        str(p["source_rule_id"])
        for p in templates
        if p.get("source_rule_id") and (
            # The part is this word itself, ...
            (p.get("base_word") or "").casefold() == word.text.casefold()
            # ... or a verb/form part whose base word is the blueprint's
            # example lexeme (resolved to this word's own form by the
            # writer): its source rule is this word's prerequisite too.
            or (
                p.get("role") in ("verb", "form")
                and (p.get("base_word") or "").casefold() not in profile.auxiliary_words
            )
        )
    }
    for own_rule_id in sorted(own_rule_ids):
        try:
            own_rule = db.get(GrammarRule, uuid.UUID(own_rule_id))
        except ValueError:
            own_rule = None
        if own_rule is None or own_rule.language_id != word.language_id:
            continue
        sub = _ensure_one_rule(
            db, word, str(own_rule.id), forms_generator, _depth=1,
            decompose_fn=decompose_fn,
        )
        summary.setdefault("explicit_parts", []).append({
            "rule_id": str(own_rule.id), "rule_name": sub["rule_name"],
            "status": sub["status"],
        })

    own_roles = {
        p["role"] for p in templates
        if p.get("role") and not p.get("source_rule_id")
        and (p.get("base_word") or "").casefold() not in profile.auxiliary_words
    }
    keyword = None
    if "participle" in own_roles:
        keyword = "participle"
    elif "gerund" in own_roles:
        keyword = "gerund"
    if keyword:
        own_rule = _find_rule_for_word_token(db, keyword=keyword, word_text=word.text)
        _own_decomp = cached_decomposition(db, word)
        _own_stem = _stem_word_for(db, word, _own_decomp) if _own_decomp else None
        if own_rule is not None:
            sub = _ensure_one_rule(
                db, _own_stem or word, str(own_rule.id), forms_generator,
                _depth=1, decompose_fn=decompose_fn,
            )
            summary["own_token"] = {
                "role": keyword,
                "rule_name": sub["rule_name"],
                "status": sub["status"],
                "forms_created": sub["forms_created"],
                "forms_existing": sub["forms_existing"],
            }
    # Generic composite-word handling: when this rule's per-row blueprint
    # specs contain a pronoun-selection part, ask the agent (once, cached)
    # to decompose the word into stem lexeme + per-label clitic tokens,
    # create/queue the stem word like auxiliaries, and ensure its forms
    # under the rules where the composite word already has forms.
    _specs = blueprint_part_specs_by_row(db, rule.id)
    if any(
        p.get("role") == "pronoun"
        for _row_specs in _specs.values()
        for p in _row_specs
    ):
        _row_labels = [
            r.label
            for r in db.query(GrammarRuleRow).filter_by(grammar_rule_id=rule.id).all()
        ]
        _decomp = decompose_word(
            db, word, decompose_fn=decompose_fn, row_labels=_row_labels
        )
        if _decomp and _decomp.get("is_composite"):
            stem_word = _ensure_stem_word(db, word, _decomp)
            db.commit()
            for _assignment in list(
                db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all()
            ):
                _srule = db.get(GrammarRule, _assignment.grammar_rule_id)
                if _srule is None or _rule_is_multiword_construction(db, _srule.id):
                    continue
                if db.query(WordForm).filter_by(
                    word_rule_assignment_id=_assignment.id
                ).first():
                    _ensure_one_rule(
                        db, stem_word, str(_srule.id), forms_generator,
                        _depth=1, decompose_fn=decompose_fn,
                    )
            summary["decomposition"] = {
                "stem_word": _decomp["stem_word"],
                "clitic_by_label": _decomp["clitic_by_label"],
            }
    return summary


def _ensure_one_rule(db, word, rid, forms_generator, _depth=0, decompose_fn=None) -> dict:
    rule_uuid = uuid.UUID(rid)
    rule = db.get(GrammarRule, rule_uuid)
    assignment = _assignment_for(db, word.id, rule_uuid)
    rows = (
        db.query(GrammarRuleRow)
        .filter_by(grammar_rule_id=rule_uuid)
        .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
        .all()
    )
    report = {
        "grammar_rule_id": rid,
        "rule_name": rule.name if rule else None,
        "assignment_id": str(assignment.id),
        "rows_total": len(rows),
        "forms_existing": 0,
        "forms_created": 0,
        "forms_absent_empty": 0,
        "forms_missing": 0,
        "status": "blocked_no_rows",
    }
    if rows and _rule_is_multiword_construction(db, rule_uuid):
        # Multiword cells are assembled from ordered single-token parts at
        # exercise-writing time (plan §8); generating one form per row here
        # would glue them ("hecorrido"). Assignment link above still stands.
        # Instead, ensure the parts' ingredients: auxiliary word forms and
        # this word's own token (participle/gerund) under their own rules.
        report["status"] = "blocked_multiword"
        report["forms_existing"] = (
            db.query(WordForm).filter_by(word_rule_assignment_id=assignment.id).count()
        )
        if _depth == 0:
            report["prerequisites"] = _ensure_multiword_prerequisites(
                db, word, rule, forms_generator, decompose_fn=decompose_fn
            )
        db.commit()
        return report
    # Composite words with an explicitly decomposed pronoun component use
    # stem forms; whole-token blueprints keep their forms on the composite.
    _decomp = cached_decomposition(db, word) if _depth == 0 else None
    _specs = blueprint_part_specs_by_row(db, rule_uuid) if rows else {}
    _has_pronoun_part = any(
        part.get("role") == "pronoun"
        for row_parts in _specs.values() for part in row_parts
    )
    if rows and _decomp and _decomp.get("is_composite") and _has_pronoun_part:
        stem_word = _ensure_stem_word(db, word, _decomp)
        sub = _ensure_one_rule(
            db, stem_word, rid, forms_generator,
            _depth=1, decompose_fn=decompose_fn,
        )
        for _key in ("forms_existing", "forms_created", "forms_absent_empty", "forms_missing", "status"):
            report[_key] = sub[_key]
        report["stem_word"] = stem_word.text
        db.commit()
        return report
    if rows:
        existing_row_ids = {
            f.grammar_rule_row_id
            for f in db.query(WordForm)
            .join(
                WordRuleAssignment,
                WordForm.word_rule_assignment_id == WordRuleAssignment.id,
            )
            .filter(WordRuleAssignment.id == assignment.id)
            .all()
        }
        report["forms_existing"] = len(existing_row_ids)
        missing_rows = [r for r in rows if r.id not in existing_row_ids]
        if missing_rows:
            try:
                generated = (
                    forms_generator(
                        word.text,
                        [
                            {
                                "table_no": r.table_no,
                                "position": r.position,
                                "label": r.label,
                                # Rule context: bare labels (Yo/Tú/...) are
                                # tense-ambiguous; the generator must give
                                # this rule's forms (e.g. futuro, not presente).
                                "rule": rule.name if rule else None,
                            }
                            for r in missing_rows
                        ],
                    )
                    or {}
                )
            except Exception as exc:
                generated = {}
                report["generator_error"] = f"{type(exc).__name__}: {exc}"[:300]
            for row in missing_rows:
                key = (row.table_no, row.position)
                if key not in generated:
                    report["forms_missing"] += 1
                    continue
                form_text = generated[key]
                if form_text == "":
                    report["forms_absent_empty"] += 1  # legitimately no form in this cell
                    continue
                if form_text and " " not in form_text.strip():
                    get_or_create_word_form(
                        db, assignment.id, row.id, form_text.strip(), commit=False
                    )
                    report["forms_created"] += 1
                else:
                    report["forms_missing"] += 1
        report["status"] = (
            "complete" if report["forms_missing"] == 0 else "incomplete"
        )
    db.commit()  # per rule: completed rules stay ensured if a later rule fails
    return report


def iter_ensure_word_paradigms(
    db: Session,
    word: BaseWord,
    chosen: list[dict],
    *,
    forms_generator: Callable[[str, list[dict]], dict] | None = None,
    rule_ids: list[uuid.UUID] | None = None,
    decompose_fn=None,
) -> Iterator[dict]:
    """Yield one report per rule as it completes (for SSE progress).

    A failing rule is reported with status "error" and the batch continues
    with the next rule instead of aborting the whole run.
    """
    wanted = [str(r) for r in rule_ids] if rule_ids else None
    rule_order: list[str] = []
    for entry in chosen:
        rid = str(entry.get("grammar_rule_id") or "")
        if rid and rid not in rule_order and (wanted is None or rid in wanted):
            rule_order.append(rid)

    if forms_generator is None:
        from services.word_light_generation import make_generative_forms_generator

        language = db.get(Language, word.language_id)
        forms_generator = make_generative_forms_generator(
            target_language_name=(language.name if language else "") or "the target language"
        )

    # Decomposition pre-pass (production passes decompose_fn): one agent
    # call per word, cached on its task, BEFORE any forms are generated —
    # composite words must never get glued forms stored under themselves.
    if decompose_fn is not None and rule_order:
        _labels = []
        for _row in (
            db.query(GrammarRuleRow)
            .filter(GrammarRuleRow.grammar_rule_id.in_([uuid.UUID(r) for r in rule_order]))
            .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
            .all()
        ):
            if _row.label not in _labels:
                _labels.append(_row.label)
        decompose_word(db, word, decompose_fn=decompose_fn, row_labels=_labels)

    for index, rid in enumerate(rule_order):
        try:
            report = _ensure_one_rule(db, word, rid, forms_generator, decompose_fn=decompose_fn)
        except Exception as exc:  # isolate the failure to this rule
            db.rollback()
            report = {
                "grammar_rule_id": rid,
                "rule_name": None,
                "assignment_id": None,
                "rows_total": 0,
                "forms_existing": 0,
                "forms_created": 0,
                "forms_absent_empty": 0,
                "forms_missing": 0,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}"[:300],
            }
        report["rule_index"] = index + 1
        report["rule_total"] = len(rule_order)
        yield report


def _totals(rule_reports: list[dict]) -> dict:
    totals = {
        "rules": 0,
        "complete": 0,
        "incomplete": 0,
        "blocked_no_rows": 0,
        "blocked_multiword": 0,
        "errors": 0,
        "forms_created": 0,
        "forms_existing": 0,
    }
    for report in rule_reports:
        totals["rules"] += 1
        totals["errors" if report["status"] == "error" else report["status"]] += 1
        totals["forms_created"] += report["forms_created"]
        totals["forms_existing"] += report["forms_existing"]
    return totals


def ensure_word_paradigms(
    db: Session,
    word: BaseWord,
    chosen: list[dict],
    *,
    forms_generator: Callable[[str, list[dict]], dict] | None = None,
    rule_ids: list[uuid.UUID] | None = None,
    decompose_fn=None,
) -> dict:
    """Ensure assignments + forms for `word` across its chosen rules.

    `rule_ids` optionally restricts the run to a pilot subset of rules.
    Returns a report: per-rule rows plus totals; JSON-serializable.
    """
    rule_reports = list(
        iter_ensure_word_paradigms(
            db, word, chosen, forms_generator=forms_generator, rule_ids=rule_ids, decompose_fn=decompose_fn
        )
    )
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "rules": rule_reports,
        "totals": _totals(rule_reports),
    }
