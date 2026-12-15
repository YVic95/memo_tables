"""Deterministic validation and atomic persistence for approved lesson mappings."""

from typing import Any
import hashlib
import re
import unicodedata
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.canonical_rules import CanonicalRule
from models.grammar_rules import GrammarRule
from models.video_scenario_steps import VideoScenarioStep
from services.lesson_rule_mapping import get_mapping_lesson, public_lesson

CEFR_LEVELS = {"A1", "A2", "B1", "B2", "C1", "C2"}


def validate_decisions(lesson: dict[str, Any], decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    steps = {step["step_number"]: step for step in lesson["steps"]}
    if not steps:
        raise HTTPException(status_code=409, detail="A lesson without steps cannot be approved")
    if len(decisions) != len(steps):
        raise HTTPException(status_code=422, detail="Approval must account for every lesson step")

    rule_by_key = {item["key"]: item for item in lesson["rules"]}
    canonical_by_key = {item["key"]: item for item in lesson["canonical_rules"]}
    category_by_key = {item["key"]: item for item in lesson["categories"]}
    seen: set[int] = set()
    clean: list[dict[str, Any]] = []

    for decision in decisions:
        step_number = decision.get("step_number")
        if (
            not isinstance(step_number, int)
            or isinstance(step_number, bool)
            or step_number not in steps
            or step_number in seen
        ):
            raise HTTPException(status_code=422, detail="Approval contains a missing or duplicate step")
        seen.add(step_number)
        outcome = decision.get("outcome")
        rationale = str(decision.get("rationale") or "").strip()
        if outcome not in {"existing_rule", "new_rule", "no_rule"}:
            raise HTTPException(status_code=422, detail=f"Step {step_number} has an invalid outcome")
        if not rationale:
            raise HTTPException(status_code=422, detail=f"Step {step_number} needs a rationale")

        item: dict[str, Any] = {"step_number": step_number, "outcome": outcome, "rationale": rationale}
        if outcome == "existing_rule":
            rule_key = decision.get("existing_rule_key")
            if not isinstance(rule_key, str):
                raise HTTPException(status_code=422, detail=f"Step {step_number} needs a rule selection")
            rule = rule_by_key.get(rule_key)
            if rule is None:
                raise HTTPException(status_code=422, detail=f"Step {step_number} references an unknown rule")
            category_id = steps[step_number]["word_category_id"]
            if category_id not in {rule["word_category_id"], rule["secondary_word_category_id"]}:
                raise HTTPException(status_code=422, detail=f"Rule category is incompatible with step {step_number}")
            item["existing_rule_key"] = rule_key
        elif outcome == "new_rule":
            draft = decision.get("new_rule") or {}
            if not isinstance(draft, dict):
                raise HTTPException(status_code=422, detail=f"Step {step_number} has an invalid new-rule draft")
            name, description = str(draft.get("name") or "").strip(), str(draft.get("description") or "").strip()
            category_key = draft.get("category_key")
            canonical_key = draft.get("canonical_rule_key")
            new_canonical = draft.get("new_canonical_rule")
            if not isinstance(category_key, str) or (canonical_key is not None and not isinstance(canonical_key, str)):
                raise HTTPException(status_code=422, detail=f"Step {step_number} has invalid category/canonical keys")
            if new_canonical is not None and not isinstance(new_canonical, dict):
                raise HTTPException(status_code=422, detail=f"Step {step_number} has an invalid canonical-rule draft")
            category = category_by_key.get(category_key)
            canonical = canonical_by_key.get(canonical_key)
            expected_category = steps[step_number]["word_category_id"]
            if not name or not description or len(name) > 255 or len(description) > 5000:
                raise HTTPException(status_code=422, detail=f"Step {step_number} has an incomplete new-rule draft")
            if category is None or category["id"] != expected_category:
                raise HTTPException(status_code=422, detail=f"New rule category must match step {step_number}")
            if bool(canonical_key) == bool(new_canonical):
                raise HTTPException(status_code=422, detail=f"Step {step_number} needs one existing or new canonical rule")
            if canonical_key:
                if canonical is None or category["id"] not in {
                    canonical["word_category_id"], canonical["secondary_word_category_id"]
                }:
                    raise HTTPException(status_code=422, detail=f"Canonical rule is incompatible with step {step_number}")
            else:
                canonical_name = str((new_canonical or {}).get("name") or "").strip()
                canonical_description = str((new_canonical or {}).get("description") or "").strip()
                canonical_level = str((new_canonical or {}).get("level") or "").strip().upper()
                if (
                    not canonical_name
                    or not canonical_description
                    or len(canonical_name) > 255
                    or len(canonical_description) > 5000
                ):
                    raise HTTPException(status_code=422, detail=f"Step {step_number} has an incomplete canonical-rule draft")
                if canonical_level not in CEFR_LEVELS:
                    raise HTTPException(status_code=422, detail=f"Step {step_number} has an invalid canonical-rule CEFR level")
                new_canonical = {
                    "name": canonical_name,
                    "description": canonical_description,
                    "level": canonical_level,
                }
            item["new_rule"] = {
                "name": name,
                "description": description,
                "category_key": category_key,
                "canonical_rule_key": canonical_key,
                "new_canonical_rule": new_canonical,
            }
        clean.append(item)

    return sorted(clean, key=lambda item: item["step_number"])


def _create_or_reuse_canonical(
    db: Session,
    *,
    native_language_id: UUID,
    target_language_id: UUID,
    category_id: UUID,
    draft: dict[str, str],
    cache: dict[tuple[str, str, str], tuple[UUID, str]],
) -> UUID:
    name = draft["name"]
    level = draft["level"]
    signature = (str(category_id), name.casefold(), level)
    if signature in cache:
        canonical_id, description = cache[signature]
        if description != draft["description"]:
            raise HTTPException(
                status_code=409,
                detail=f"Steps sharing canonical rule '{name}' must use the same description.",
            )
        return canonical_id

    duplicate = (
        db.query(CanonicalRule.id)
        .filter(
            CanonicalRule.native_language_id == native_language_id,
            CanonicalRule.target_language_id == target_language_id,
            CanonicalRule.word_category_id == category_id,
            func.lower(func.trim(CanonicalRule.name)) == name.casefold(),
        )
        .first()
    )
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail=f"A canonical rule named '{name}' already exists; choose it instead of creating another.",
        )

    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    slug_base = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")
    if not slug_base:
        slug_base = f"rule-{hashlib.sha256(name.encode()).hexdigest()[:10]}"
    slug = slug_base
    suffix = 2
    while db.query(CanonicalRule.id).filter(
        CanonicalRule.native_language_id == native_language_id,
        CanonicalRule.target_language_id == target_language_id,
        CanonicalRule.slug == slug,
    ).first():
        slug = f"{slug_base}-{suffix}"
        suffix += 1
    position = (
        db.query(func.max(CanonicalRule.position))
        .filter(
            CanonicalRule.native_language_id == native_language_id,
            CanonicalRule.target_language_id == target_language_id,
            CanonicalRule.level == level,
        )
        .scalar()
    ) or 0
    canonical_id = uuid4()
    db.add(CanonicalRule(
        id=canonical_id,
        native_language_id=native_language_id,
        target_language_id=target_language_id,
        word_category_id=category_id,
        secondary_word_category_id=None,
        level=level,
        name=name,
        description=draft["description"],
        position=position + 1,
        slug=slug,
        is_active=True,
    ))
    db.flush()
    cache[signature] = (canonical_id, draft["description"])
    return canonical_id


def approve_mapping(
    db: Session,
    scenario_id: UUID,
    snapshot_token: str,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    try:
        # Serialize concurrent approval attempts and ensure the lesson remains intact.
        db.execute(select(VideoScenarioStep.id).where(VideoScenarioStep.scenario_id == scenario_id).with_for_update()).all()
        lesson = get_mapping_lesson(db, scenario_id, include_markdown=True)
        if snapshot_token != lesson["snapshot_token"]:
            raise HTTPException(
                status_code=409,
                detail="Lesson, rule catalog, or approved mapping changed during review. Reload and analyze again.",
            )
        clean = validate_decisions(lesson, decisions)
        steps_by_number = {step["step_number"]: step for step in lesson["steps"]}
        rules_by_key = {rule["key"]: rule for rule in lesson["rules"]}
        categories_by_key = {item["key"]: item for item in lesson["categories"]}
        canonicals_by_key = {item["key"]: item for item in lesson["canonical_rules"]}
        canonical_drafts: dict[tuple[str, str, str], tuple[UUID, str]] = {}
        new_rules: dict[tuple[str, str], tuple[UUID, UUID, str]] = {}

        for decision in clean:
            step_data = steps_by_number[decision["step_number"]]
            step_id = UUID(step_data["id"])
            db.query(GrammarRuleVideoScenarioStep).filter_by(step_id=step_id).delete(synchronize_session=False)

            if decision["outcome"] == "no_rule":
                step = db.get(VideoScenarioStep, step_id)
                step.requires_grammar_rule = False
                continue

            if decision["outcome"] == "existing_rule":
                rule_id = UUID(rules_by_key[decision["existing_rule_key"]]["id"])
            else:
                proposal = decision["new_rule"]
                category = categories_by_key[proposal["category_key"]]
                selected_category = UUID(category["id"])
                normalized = proposal["name"].casefold()
                rule_signature = (str(selected_category), normalized)
                pending_rule = new_rules.get(rule_signature)
                canonical = (
                    canonicals_by_key[proposal["canonical_rule_key"]]
                    if proposal.get("canonical_rule_key") else None
                )
                if canonical:
                    canonical_id = UUID(canonical["id"])
                    canonical_category = UUID(canonical["word_category_id"])
                    canonical_secondary = UUID(canonical["secondary_word_category_id"]) if canonical["secondary_word_category_id"] else None
                else:
                    canonical_id = _create_or_reuse_canonical(
                        db,
                        native_language_id=UUID(lesson["language_pair"]["native_language_id"]),
                        target_language_id=UUID(lesson["language_pair"]["target_language_id"]),
                        category_id=selected_category,
                        draft=proposal["new_canonical_rule"],
                        cache=canonical_drafts,
                    )
                    canonical_category = selected_category
                    canonical_secondary = None

                if pending_rule:
                    pending_rule_id, pending_canonical_id, pending_description = pending_rule
                    if pending_description != proposal["description"] or pending_canonical_id != canonical_id:
                        raise HTTPException(
                            status_code=409,
                            detail=f"Steps sharing new rule '{proposal['name']}' must use the same canonical rule and description.",
                        )
                    rule_id = pending_rule_id
                else:
                    duplicate = (
                        db.query(GrammarRule.id)
                        .filter(
                            GrammarRule.language_id == UUID(lesson["language_pair"]["target_language_id"]),
                            GrammarRule.word_category_id == selected_category,
                            func.lower(func.trim(GrammarRule.name)) == normalized,
                        )
                        .first()
                    )
                    if duplicate:
                        raise HTTPException(
                            status_code=409,
                            detail=f"A rule named '{proposal['name']}' already exists in this category; choose the existing rule instead.",
                        )
                    secondary_category = canonical_secondary if canonical_category == selected_category else canonical_category
                    rule = GrammarRule(
                        id=uuid4(),
                        name=proposal["name"],
                        description=proposal["description"],
                        language_id=UUID(lesson["language_pair"]["target_language_id"]),
                        word_category_id=selected_category,
                        secondary_word_category_id=secondary_category,
                        canonical_rule_id=canonical_id,
                    )
                    db.add(rule)
                    db.flush()
                    rule_id = rule.id
                    new_rules[rule_signature] = (rule_id, canonical_id, proposal["description"])

            step = db.get(VideoScenarioStep, step_id)
            step.requires_grammar_rule = True
            db.add(GrammarRuleVideoScenarioStep(id=uuid4(), grammar_rule_id=rule_id, step_id=step_id))

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return public_lesson(get_mapping_lesson(db, scenario_id, include_catalog=False))
