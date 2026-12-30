"""UI-2 confirm: persist a word after the admin reviews the report (plan §6/§9).

The SSE run is report-only; this is the write half. It creates (or reuses)
the BaseWord by compound key, adds a translation when supplied/producible,
and routes by pipeline mode:

- stub (proper_noun): row only — names need nothing else (A.14).
- light: covering-rule assignment + forms at existing rows, reusing the
  inventory light pipeline's helpers. Gaps queue a `light_gap` task.
- full: row (+ translation if given); paradigm/generation is Phase 3, so
  the word keeps a `partial` task until then (§11.7).

A picker-selected task (task_id) is closed when the word is complete for
its stage, or moved to `partial` for full-class words awaiting Phase 3.
"""

import uuid
from typing import Callable

from sqlalchemy.orm import Session

from crud.table_data import (
    get_or_create_base_word,
    get_or_create_word_form,
    get_or_create_word_rule_assignment,
    get_or_create_word_translation,
)
from crud.word_ingestion_decisions import record_admin_override
from crud.word_tasks import get_or_create_task, get_task, transition_task
from graphs.category_table_config import pipeline_mode_for_slug
from models.grammar_rule_rows import GrammarRuleRow
from models.language import Language
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_ingestion_decisions import WordIngestionDecision
from models.word_rule_assignments import WordRuleAssignment
from models.word_translations import WordTranslation
from services.closed_class_inventories import _assign_covering_rule, _rules_for_category


def _suitability_review(db: Session, lemma_text: str, choices: list[dict]) -> dict:
    """Normalize admin suitability ticks into the task-details review block.

    `choices` comes from the UI-2 report rows: one entry per candidate the
    admin saw, with `accepted` = ticked. Only ticked triples are stored as
    `chosen` (Phase 3 generation consumes these); ticks that disagree with
    the decider band (expected = band == "accept") are also recorded as
    `admin_override` on the matching decision-log row (golden-set labels).
    """
    chosen: list[dict] = []
    chosen_by_band = {"accept": 0, "review": 0, "skip": 0}
    override_count = 0
    for choice in choices:
        if not isinstance(choice, dict):
            raise ValueError("suitability_choices entries must be objects")
        band = choice.get("band")
        if band not in chosen_by_band:
            raise ValueError(f"unknown suitability band: {band!r}")
        try:
            rule_id = uuid.UUID(str(choice["grammar_rule_id"]))
            step_id = uuid.UUID(str(choice["step_id"]))
            blueprint_index = int(choice["blueprint_index"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"malformed suitability choice: {choice!r}") from exc
        accepted = bool(choice.get("accepted"))
        probability = choice.get("probability")
        probability = float(probability) if isinstance(probability, (int, float)) else None
        entry = {
            "key": choice.get("key"),
            "grammar_rule_id": str(rule_id),
            "blueprint_index": blueprint_index,
            "step_id": str(step_id),
            "kind": choice.get("kind"),
            "band": band,
            "probability": probability,
        }
        if accepted:
            chosen.append(entry)
            chosen_by_band[band] += 1
        if accepted != (band == "accept"):
            override_count += 1
            # Match on the run-local candidate key when the client sent one:
            # (rule, step) alone is NOT unique (several blueprints share a
            # rule+step), which mis-attributed overrides to sibling rows.
            decision_query = db.query(WordIngestionDecision).filter(
                WordIngestionDecision.word_text == lemma_text,
                WordIngestionDecision.family == "suitability",
                WordIngestionDecision.grammar_rule_id == rule_id,
                WordIngestionDecision.scenario_step_id == step_id,
            )
            if choice.get("key"):
                decision_query = decision_query.filter(
                    WordIngestionDecision.question_key == choice["key"]
                )
            row = decision_query.order_by(WordIngestionDecision.created_at.desc()).first()
            if row is not None and not row.admin_override:
                record_admin_override(
                    db,
                    row.id,
                    {
                        "band": "accept" if accepted else "skip",
                        "accepted": accepted,
                        "decider_band": band,
                        "probability": probability,
                    },
                    commit=False,
                )
    return {
        "chosen": chosen,
        "candidate_count": len(choices),
        "chosen_count": len(chosen),
        "chosen_by_band": chosen_by_band,
        "override_count": override_count,
    }


def confirm_word(
    db: Session,
    *,
    lemma_text: str,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID,
    native_language_id: uuid.UUID | None = None,
    sense_hint: str = "",
    translation: str | None = None,
    task_id: uuid.UUID | None = None,
    word_pattern: dict | None = None,
    suitability_choices: list[dict] | None = None,
    trigger: str = "manual_form",
    decider=None,
    translator: Callable[[str, str], str | None] | None = None,
    forms_generator: Callable[[str, list[dict]], dict] | None = None,
) -> dict:
    category = db.get(WordCategory, word_category_id)
    if category is None:
        raise LookupError("word_category_id not found")
    if db.get(Language, language_id) is None:
        raise LookupError("language_id not found")
    mode = pipeline_mode_for_slug(category.slug)

    existing_task = get_task(db, task_id) if task_id else None

    word = get_or_create_base_word(
        db, lemma_text, language_id, word_category_id,
        commit=False, sense_hint=sense_hint,
    )
    details: dict = {"mode": mode, "category_slug": category.slug}
    if isinstance(word_pattern, dict) and word_pattern.get("facts"):
        # Persisted on the task so reruns reuse the pattern property
        # instead of re-deriving it generatively (word_pattern.py).
        details["word_pattern"] = {
            "pattern": word_pattern.get("pattern", ""),
            "facts": word_pattern["facts"],
            "tags": [str(t) for t in (word_pattern.get("tags") or [])],
            "source": word_pattern.get("source", "generative"),
        }
    if suitability_choices is not None:
        details["suitability_review"] = _suitability_review(
            db, lemma_text, suitability_choices
        )
    # Completion-gap warnings (report only; bands are never re-rolled):
    # a full word whose accepted triples include no form-bearing rule
    # will carry 0 paradigm forms, and one accepted only for
    # wordTransformation triples may produce no approvable exercises.
    # Surface both at confirm instead of at marker recompute time.
    chosen_review = (details.get("suitability_review") or {}).get("chosen") or []
    completion_gaps: list[str] = []
    if mode == "full" and chosen_review:
        chosen_rule_ids = set()
        for entry in chosen_review:
            try:
                chosen_rule_ids.add(uuid.UUID(str(entry.get("grammar_rule_id"))))
            except (TypeError, ValueError):
                continue
        has_form_bearing_rule = (
            db.query(GrammarRuleRow.id)
            .filter(GrammarRuleRow.grammar_rule_id.in_(chosen_rule_ids))
            .first()
            is not None
        )
        if not has_form_bearing_rule:
            completion_gaps.append("no_form_bearing_rule_accepted")
        if all(entry.get("kind") == "wordTransformation" for entry in chosen_review):
            completion_gaps.append("only_word_transformation_accepts")
    if completion_gaps:
        details["completion_gaps"] = completion_gaps
    missing: list[str] = []

    has_translation = (
        bool(native_language_id)
        and db.query(WordTranslation.id)
        .filter_by(base_word_id=word.id, language_id=native_language_id)
        .first()
        is not None
    )
    if not has_translation and native_language_id:
        text = (translation or "").strip() or None
        if text is None and mode in ("light", "full"):
            # Full words get a stored translation at confirm too (one small
            # generative call, injectable in tests), so reruns can tell the
            # decider has_translation=true instead of inferring it.
            if translator is None:
                from services.word_light_generation import make_generative_translator

                native = db.get(Language, native_language_id)
                translator = make_generative_translator(
                    target_language_name=(db.get(Language, language_id).name or "the target language"),
                    native_language_name=(native.name if native else "") or "the native language",
                )
            try:
                text = translator(lemma_text, category.slug)
            except Exception as exc:  # generative failure must not lose the word row
                details["translation_error"] = f"{type(exc).__name__}: {exc}"[:300]
        if text:
            get_or_create_word_translation(
                db, word.id, native_language_id, text, commit=False
            )
            has_translation = True
            details["translation"] = text

    forms_created = 0
    rule_name = None
    if mode == "light":
        if not has_translation:
            missing.append("translation")
        rules = _rules_for_category(db, word_category_id, language_id)
        if decider is None:
            from graphs.llm import decide_with_escalation as decider
        try:
            rule = _assign_covering_rule(
                db, lemma_text, rules, decider=decider,
                state_extra={"category": category.slug},
            )
        except Exception as exc:  # one word's decider failure queues a gap task
            rule = None
            details["covering_rule_error"] = f"{type(exc).__name__}: {exc}"[:300]
        if rule is not None:
            assignment = get_or_create_word_rule_assignment(
                db, word.id, rule.id, commit=False
            )
            details["grammar_rule_id"] = str(rule.id)
            rule_name = rule.name
            rows = (
                db.query(GrammarRuleRow)
                .filter_by(grammar_rule_id=rule.id)
                .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
                .all()
            )
            existing_row_ids = {
                f.grammar_rule_row_id
                for f in db.query(WordForm)
                .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
                .filter(WordRuleAssignment.id == assignment.id)
                .all()
            }
            missing_rows = [r for r in rows if r.id not in existing_row_ids]
            if missing_rows:
                if forms_generator is None:
                    from services.word_light_generation import make_generative_forms_generator

                    target = db.get(Language, language_id)
                    forms_generator = make_generative_forms_generator(
                        target_language_name=(target.name if target else "") or "the target language"
                    )
                generated = forms_generator(
                    lemma_text,
                    [{"table_no": r.table_no, "position": r.position, "label": r.label}
                     for r in missing_rows],
                ) or {}
                forms_missing = 0
                for row in missing_rows:
                    key = (row.table_no, row.position)
                    if key not in generated:
                        forms_missing += 1
                        continue
                    form_text = generated[key]
                    if form_text == "":
                        continue  # word legitimately absent in this cell
                    if form_text and " " not in form_text.strip():
                        get_or_create_word_form(
                            db, assignment.id, row.id, form_text.strip(), commit=False
                        )
                        forms_created += 1
                    else:
                        forms_missing += 1
                if forms_missing:
                    missing.append("forms")
        elif not rules:
            # Simplified pipeline for rule-less light categories: no
            # covering rule/forms exist to require, so a translation
            # alone completes the word for its class.
            details["no_covering_rules"] = True
            if has_translation:
                details["accepted_translation_only"] = True
        else:
            missing.append("covering_rule")
    elif mode == "full":
        if not has_translation:
            missing.append("translation")
        # Paradigm assignment/forms + exercises are Phase 3; until then the
        # word is partial (§11.7), never silently complete.
        missing += ["assignment", "forms"]

    details["missing"] = missing
    details["forms_created"] = forms_created
    details["grammar_rule_name"] = rule_name

    task = existing_task
    if mode == "stub":
        if task is not None:
            transition_task(db, task, "done", reason="stub row created on demand", commit=False)
    elif mode == "full":
        if task is None:
            task = get_or_create_task(
                db, word.id, "manual_form" if trigger == "manual_form" else trigger,
                depth=1, reason="confirmed; paradigm/generation pending (Phase 3)",
                suggested_category_id=word_category_id, details=details, commit=False,
            )
        # get_or_create_task may return a pre-existing active task: always
        # merge fresh details (pattern/translation/missing) into it.
        task.details = {**(task.details or {}), **details}
        transition_task(
            db, task, "partial",
            reason="confirmed; paradigm/generation pending (Phase 3)", commit=False,
        )
        details["task_status"] = "partial"
    elif missing:
        if task is None:
            task = get_or_create_task(
                db, word.id, "light_gap",
                depth=1, reason="light pipeline incomplete: " + ", ".join(missing),
                suggested_category_id=word_category_id, details=details, commit=False,
            )
        task.details = {**(task.details or {}), **details}
        if task.status != "partial":
            transition_task(
                db, task, "partial",
                reason="light pipeline incomplete: " + ", ".join(missing), commit=False,
            )
        details["task_status"] = "partial"
    elif task is not None:
        transition_task(db, task, "done", reason="confirmed complete-for-class", commit=False)
        details["task_status"] = "done"

    db.commit()
    db.refresh(word)
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "category_slug": category.slug,
        "mode": mode,
        "complete_for_class": not missing,
        "missing": missing,
        "forms_created": forms_created,
        "grammar_rule_name": rule_name,
        "translation": details.get("translation"),
        "suitability_review": details.get("suitability_review"),
        "completion_gaps": details.get("completion_gaps", []),
        "task_id": str(task.id) if task else None,
        "task_status": details.get("task_status") or (task.status if task else None),
        "details": details,
    }
