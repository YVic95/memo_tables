"""Per-(word, blueprint, lesson-step) suitability decisions (plan §6 Step 5).

Deterministic candidate building first: rules by category+language,
blueprints filtered by `word_types` (empty = excluded + flagged, DECIDED
§6 Step 5), fan-out per linked step (§11.5). Then one batched
decide_with_escalation() call — one question per candidate triple — and
every answer persisted to the decision log. Bands are conservative
(accept >= 0.9, review 0.5-0.9, skip < 0.5; §12 Q9); a missing probability
fails closed to `review`.
"""

import uuid

from sqlalchemy.orm import Session

from crud.word_ingestion_decisions import log_decision_result
from models.base_words import BaseWord
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rules import GrammarRule
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.word_categories import WordCategory
from services.exercise_templates import get_rule_context
from services.word_lookup import assess_word_state

ACCEPT_AT = 0.9
REVIEW_AT = 0.5
STEP_EXCERPT_STATE_CHARS = 1500

# Kind-specific false criteria (plan §8 suitability prerequisites).
KIND_FALSE_CRITERIA = {
    "table": (
        "No paradigm table can exist for this word (only truly defective words "
        "with no full paradigm, e.g. weather verbs, count against; irregular "
        "words have their own specific tables and count in favour)."
    ),
    "wordTransformation": (
        "The word cannot be transformed within its paradigm table, or no "
        "paradigm table exists for it."
    ),
    "sentenceTransformation": (
        "The word cannot be used in a level-appropriate sentence for this lesson step."
    ),
    "variantSelection": (
        "No complete source grid/paradigm exists to draw variants from for this word."
    ),
    "translationChoice": "No translation exists or can be produced for this word.",
    "translationSpelling": "No translation exists or can be produced for this word.",
    "translationMatch": (
        "No translation exists or can be produced, or the word is a multi-word phrase."
    ),
    "sentenceGapChoice": (
        "The word cannot be used in a level-appropriate sentence, or no target form exists."
    ),
    "sentenceGapLetters": (
        "The word cannot be used in a level-appropriate sentence, or no target form exists."
    ),
    "correctError": "No plausible confusable wrong form exists for this word (same paradigm, wrong cell).",
}
_DEFAULT_FALSE_CRITERIA = "This exercise does not fit this word at this lesson step."


def band_of(probability: float | None) -> str:
    if probability is None:
        return "review"
    if probability >= ACCEPT_AT:
        return "accept"
    if probability >= REVIEW_AT:
        return "review"
    return "skip"


def _template_blueprints(db: Session, rule_id: uuid.UUID) -> list[dict] | None:
    template_row = (
        db.query(GrammarRuleExerciseTemplate)
        .filter(GrammarRuleExerciseTemplate.grammar_rule_id == rule_id)
        .one_or_none()
    )
    if template_row is None:
        return None
    document = template_row.template or {}
    return document.get("exercise_blueprints") or []


def _linked_steps(db: Session, rule_id: uuid.UUID) -> list[dict]:
    rows = (
        db.query(VideoScenarioStep, VideoScenario)
        .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
        .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
        .filter(GrammarRuleVideoScenarioStep.grammar_rule_id == rule_id)
        .order_by(VideoScenario.lesson_order, VideoScenarioStep.step_number)
        .all()
    )
    # Excerpts already assembled by the rule-context service (plan §6 Step 5);
    # ids come from this direct query, matched on (lesson_order, step_number).
    try:
        context_steps = get_rule_context(db, rule_id)["grammar_rule"]["linked_lesson_steps"]
    except Exception:
        context_steps = []
    excerpt_by_key = {
        (s["lesson_order"], s["step_number"]): s.get("scenario_excerpt")
        for s in context_steps
    }
    steps = []
    for step, scenario in rows:
        excerpt = excerpt_by_key.get((scenario.lesson_order, step.step_number))
        steps.append(
            {
                "step_id": str(step.id),
                "scenario_id": str(scenario.id),
                "lesson": scenario.name,
                "lesson_order": scenario.lesson_order,
                "step_number": step.step_number,
                "title": step.title,
                "description": step.description,
                "excerpt": (excerpt[:STEP_EXCERPT_STATE_CHARS] if excerpt else None),
            }
        )
    return steps


def build_suitability_report(
    db: Session,
    word_text: str,
    *,
    word_category_slug: str,
    language_id: uuid.UUID,
    properties: dict | None = None,
    base_word: BaseWord | None = None,
    candidate_slugs: set[str] | None = None,
    decider=None,
    log_decisions: bool = True,
) -> dict:
    """Judge every (blueprint x linked step) candidate for a word.

    `properties` describes known word facts for the decider state (e.g.
    {"defective": True, "irregular": True, "translation_present": False});
    when `base_word` is given, translation/assignment/form facts are derived
    from the DB and caller properties override them. No generation, no
    persistence of exercises — report only (Phase 2).
    """
    if decider is None:
        from graphs.llm import decide_with_escalation as decider

    category = (
        db.query(WordCategory)
        .filter(WordCategory.slug == word_category_slug)
        .one_or_none()
    )
    if category is None:
        raise ValueError(f"Unknown word category slug: {word_category_slug!r}")
    _ = candidate_slugs  # reserved for future shortlisting; filter is word_types

    merged_properties: dict = {}
    if base_word is not None:
        state = assess_word_state(db, base_word)
        merged_properties = {
            "has_translation": state.has_translation,
            "assignment_count": state.assignment_count,
            "form_count": state.form_count,
        }
    merged_properties.update(properties or {})

    rules = (
        db.query(GrammarRule)
        .filter(
            GrammarRule.language_id == language_id,
            (GrammarRule.word_category_id == category.id)
            | (GrammarRule.secondary_word_category_id == category.id),
        )
        .order_by(GrammarRule.name, GrammarRule.id)
        .all()
    )

    candidates: list[dict] = []
    excluded_unclassified: list[dict] = []
    blocked_no_step: list[dict] = []
    rules_without_template: list[dict] = []

    for rule in rules:
        blueprints = _template_blueprints(db, rule.id)
        if blueprints is None:
            rules_without_template.append(
                {"grammar_rule_id": str(rule.id), "rule_name": rule.name}
            )
            continue
        steps = _linked_steps(db, rule.id)
        for blueprint_index, blueprint in enumerate(blueprints):
            word_types = blueprint.get("word_types") or []
            entry = {
                "grammar_rule_id": str(rule.id),
                "rule_name": rule.name,
                "kind": blueprint.get("kind"),
                "blueprint_index": blueprint_index,
                "word_types": word_types,
            }
            if not word_types:
                excluded_unclassified.append({**entry, "reason": "empty word_types (not yet classified)"})
                continue
            if word_category_slug not in word_types:
                continue
            if not steps:
                blocked_no_step.append(
                    {**entry, "reason": "rule has no linked lesson step (scenario_step_id is NOT NULL)"}
                )
                continue
            for step in steps:
                candidates.append(
                    {
                        "key": f"cand_{len(candidates):03d}",
                        **entry,
                        "priority": blueprint.get("priority"),
                        "rationale": blueprint.get("rationale"),
                        "blueprint": blueprint.get("blueprint"),
                        "step": step,
                    }
                )

    if not candidates:
        return {
            "word": word_text,
            "category_slug": word_category_slug,
            "properties": merged_properties,
            "candidates": [],
            "excluded_unclassified": excluded_unclassified,
            "blocked_no_step": blocked_no_step,
            "rules_considered": len(rules),
            "rules_without_template": rules_without_template,
            "counts": {"accept": 0, "review": 0, "skip": 0},
            "escalation_trail": [],
        }

    state = {
        "word": word_text,
        "category": word_category_slug,
        "properties": merged_properties,
        "candidates": [
            {
                "key": c["key"],
                "kind": c["kind"],
                "rationale": c["rationale"],
                "blueprint_instructions": c["blueprint"],
                "priority": c["priority"],
                "rule_name": c["rule_name"],
                "lesson": c["step"]["lesson"],
                "lesson_order": c["step"]["lesson_order"],
                "step_number": c["step"]["step_number"],
                "step_title": c["step"]["title"],
                "step_description": c["step"]["description"],
                "step_excerpt": c["step"]["excerpt"],
            }
            for c in candidates
        ],
    }
    questions = {}
    for candidate in candidates:
        kind = candidate["kind"]
        questions[candidate["key"]] = {
            "type": "noul",
            "instructions": (
                f"Is a {kind} exercise from this blueprint suitable for the word "
                f"'{word_text}' ({word_category_slug}) at this lesson step? "
                f"Blueprint rationale: {candidate['rationale']}. "
                f"Blueprint instructions: {candidate['blueprint']}. "
                f"Rule: {candidate['rule_name']}. "
                f"Lesson step: {candidate['step']['lesson']} step "
                f"{candidate['step']['step_number']} ({candidate['step']['title']})."
            ),
            "criteria": {
                "true": f"This {kind} exercise fits this word at this step.",
                "false": KIND_FALSE_CRITERIA.get(kind, _DEFAULT_FALSE_CRITERIA),
            },
        }

    result = decider(state, questions)
    answers = result.get("answers") or {}

    report_candidates = []
    for candidate in candidates:
        answer = answers.get(candidate["key"]) or {}
        probability = answer.get("probability")
        report_candidates.append(
            {
                "key": candidate["key"],
                "grammar_rule_id": candidate["grammar_rule_id"],
                "rule_name": candidate["rule_name"],
                "kind": candidate["kind"],
                "blueprint_index": candidate["blueprint_index"],
                "rationale": candidate["rationale"],
                "priority": candidate["priority"],
                "step_id": candidate["step"]["step_id"],
                "lesson": candidate["step"]["lesson"],
                "lesson_order": candidate["step"]["lesson_order"],
                "step_number": candidate["step"]["step_number"],
                "step_title": candidate["step"]["title"],
                "probability": probability,
                "band": band_of(probability),
                "label": answer.get("label"),
                "confident": answer.get("confident"),
                "source_model": answer.get("source_model"),
                "tier": answer.get("tier"),
            }
        )

    if log_decisions:
        for candidate, report_row in zip(candidates, report_candidates):
            log_decision_result(
                db,
                {"answers": {candidate["key"]: answers.get(candidate["key"]) or {}},
                 "escalation_trail": result.get("escalation_trail"),
                 "raw": result.get("raw"), "primary_model": result.get("primary_model")},
                family="suitability",
                word_text=word_text,
                language_id=language_id,
                base_word_id=base_word.id if base_word else None,
                word_category_id=category.id,
                grammar_rule_id=uuid.UUID(candidate["grammar_rule_id"]),
                scenario_step_id=uuid.UUID(candidate["step"]["step_id"]),
                exercise_kind=candidate["kind"],
                state=state,
                commit=False,
            )
        db.commit()

    counts = {"accept": 0, "review": 0, "skip": 0}
    for row in report_candidates:
        counts[row["band"]] += 1

    return {
        "word": word_text,
        "category_slug": word_category_slug,
        "properties": merged_properties,
        "candidates": report_candidates,
        "excluded_unclassified": excluded_unclassified,
        "blocked_no_step": blocked_no_step,
        "rules_considered": len(rules),
        "rules_without_template": rules_without_template,
        "counts": counts,
        "escalation_trail": result.get("escalation_trail"),
    }
