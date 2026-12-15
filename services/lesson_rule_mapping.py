"""Read and validate the lesson/catalog context used by the mapping workflow."""

import hashlib
import json
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session, aliased

from crud.canonical_rules import get_canonical_rules_for_pair
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.grammar_rules import GrammarRule
from models.language import Language
from models.language_pairs import LanguagePair
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_step_timings import VideoScenarioStepTiming
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from routers.video_lessons import _fetch_storage_object, _storage_client


MAX_SCENARIO_MARKDOWN_BYTES = 128 * 1024


def _read_markdown(db: Session, scenario: VideoScenario) -> str:
    asset = (
        db.query(VideoScenarioAsset)
        .filter_by(scenario_id=scenario.id, original_relative_path="scenario/scenario.md")
        .one_or_none()
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="Scenario Markdown is not available for this lesson")
    if asset.file_size_bytes and asset.file_size_bytes > MAX_SCENARIO_MARKDOWN_BYTES:
        raise HTTPException(status_code=413, detail="Scenario Markdown exceeds the analysis size limit")

    client = _storage_client()
    stored = _fetch_storage_object(client, {"Bucket": asset.storage_bucket, "Key": asset.object_key})
    body = stored["Body"]
    try:
        content = body.read(MAX_SCENARIO_MARKDOWN_BYTES + 1)
    finally:
        body.close()
    if len(content) > MAX_SCENARIO_MARKDOWN_BYTES:
        raise HTTPException(status_code=413, detail="Scenario Markdown exceeds the analysis size limit")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="Scenario Markdown is not valid UTF-8") from exc


def _coverage(steps: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = [step["status"] for step in steps]
    if not statuses or any(status == "unreviewed" for status in statuses):
        overall = "unreviewed"
    elif any(status == "needs_rule" for status in statuses):
        overall = "pending"
    else:
        overall = "complete"
    return {"status": overall, "total_steps": len(steps), "accounted_steps": sum(
        status in {"linked", "no_rule"} for status in statuses
    )}


def get_mapping_lesson(
    db: Session,
    scenario_id: UUID,
    *,
    include_markdown: bool = False,
    include_catalog: bool = True,
) -> dict[str, Any]:
    scenario = db.get(VideoScenario, scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    pair = db.get(LanguagePair, scenario.language_pair_id)
    if pair is None:
        raise HTTPException(status_code=409, detail="Lesson language pair is missing")
    native = db.get(Language, pair.native_language_id)
    target = db.get(Language, pair.target_language_id)
    if native is None or target is None:
        raise HTTPException(status_code=409, detail="Lesson language is missing")

    rows = (
        db.query(VideoScenarioStep, WordCategory)
        .join(WordCategory, WordCategory.id == VideoScenarioStep.word_category_id)
        .filter(VideoScenarioStep.scenario_id == scenario.id)
        .order_by(VideoScenarioStep.step_number)
        .all()
    )
    step_ids = [step.id for step, _ in rows]
    timings_by_step: dict[UUID, list[VideoScenarioStepTiming]] = {}
    if step_ids:
        timing_rows = (
            db.query(VideoScenarioStepTiming)
            .filter(VideoScenarioStepTiming.step_id.in_(step_ids))
            .order_by(VideoScenarioStepTiming.step_id, VideoScenarioStepTiming.position)
            .all()
        )
        for timing in timing_rows:
            timings_by_step.setdefault(timing.step_id, []).append(timing)
    links: dict[UUID, GrammarRule] = {}
    if step_ids:
        linked_rows = (
            db.query(GrammarRuleVideoScenarioStep, GrammarRule)
            .join(GrammarRule, GrammarRule.id == GrammarRuleVideoScenarioStep.grammar_rule_id)
            .filter(GrammarRuleVideoScenarioStep.step_id.in_(step_ids))
            .all()
        )
        links = {link.step_id: rule for link, rule in linked_rows}

    steps = []
    for step, category in rows:
        linked_rule = links.get(step.id)
        if step.requires_grammar_rule is None:
            status = "unreviewed"
        elif step.requires_grammar_rule is False:
            status = "no_rule"
        elif linked_rule is None:
            status = "needs_rule"
        else:
            status = "linked"
        steps.append({
            "id": str(step.id),
            "step_number": step.step_number,
            "step_key": step.step_key,
            "title": step.title,
            "description": step.description,
            "word_category_id": str(category.id),
            "word_category": category.name,
            "timings": [
                {"start_ms": timing.start_ms, "end_ms": timing.end_ms}
                for timing in timings_by_step.get(step.id, [])
            ],
            "requires_grammar_rule": step.requires_grammar_rule,
            "status": status,
            "linked_rule_id": str(linked_rule.id) if linked_rule else None,
            "linked_rule_name": linked_rule.name if linked_rule else None,
            "linked_rule_description": linked_rule.description if linked_rule else None,
        })

    SecondaryCategory = aliased(WordCategory)
    rule_rows = (
        db.query(GrammarRule, WordCategory, SecondaryCategory)
        .join(WordCategory, WordCategory.id == GrammarRule.word_category_id)
        .outerjoin(SecondaryCategory, SecondaryCategory.id == GrammarRule.secondary_word_category_id)
        .filter(GrammarRule.language_id == target.id)
        .order_by(GrammarRule.name, GrammarRule.id)
        .all()
    ) if include_catalog else []
    rules = []
    for index, (rule, category, secondary) in enumerate(rule_rows, start=1):
        key = f"RULE-{index:04d}"
        rules.append({
            "key": key,
            "id": str(rule.id),
            "name": rule.name,
            "description": rule.description or "",
            "word_category_id": str(category.id),
            "word_category": category.name,
            "secondary_word_category_id": str(secondary.id) if secondary else None,
            "secondary_word_category": secondary.name if secondary else None,
            "canonical_rule_id": str(rule.canonical_rule_id),
        })

    canonical_rules = (
        get_canonical_rules_for_pair(db, pair.native_language_id, pair.target_language_id)
        if include_catalog else []
    )
    canonicals = []
    for index, canonical in enumerate(canonical_rules, start=1):
        key = f"CANONICAL-{index:04d}"
        category = db.get(WordCategory, canonical.word_category_id)
        secondary = db.get(WordCategory, canonical.secondary_word_category_id) if canonical.secondary_word_category_id else None
        canonicals.append({
            "key": key,
            "id": str(canonical.id),
            "name": canonical.name,
            "description": canonical.description,
            "level": canonical.level,
            "word_category_id": str(canonical.word_category_id),
            "word_category": category.name if category else "",
            "secondary_word_category_id": str(canonical.secondary_word_category_id) if canonical.secondary_word_category_id else None,
            "secondary_word_category": secondary.name if secondary else None,
        })

    category_rows = db.query(WordCategory).order_by(WordCategory.name).all() if include_catalog else []
    categories = [{"key": f"CATEGORY-{i:04d}", "id": str(row.id), "name": row.name, "slug": row.slug}
                  for i, row in enumerate(category_rows, start=1)]

    result: dict[str, Any] = {
        "id": str(scenario.id),
        "name": scenario.name,
        "lesson_order": scenario.lesson_order,
        "description": scenario.description or "",
        "language_pair": {
            "native_language": native.name,
            "native_language_id": str(native.id),
            "target_language": target.name,
            "target_language_id": str(target.id),
        },
        "steps": steps,
        "coverage": _coverage(steps),
        "rules": rules,
        "canonical_rules": canonicals,
        "categories": categories,
    }
    if include_markdown:
        result["markdown"] = _read_markdown(db, scenario)
        snapshot_payload = {
            "lesson_id": str(scenario.id),
            "lesson_name": scenario.name,
            "lesson_order": scenario.lesson_order,
            "lesson_description": scenario.description,
            "language_pair": [str(pair.native_language_id), str(pair.target_language_id)],
            "steps": [
                (
                    step["id"], step["step_number"], step["title"], step["description"],
                    step["word_category_id"], step["requires_grammar_rule"],
                    step["linked_rule_id"], step["timings"],
                )
                for step in steps
            ],
            "rules": [
                (r["id"], r["name"], r["description"], r["word_category_id"],
                 r["secondary_word_category_id"], r["canonical_rule_id"])
                for r in rules
            ],
            "canonical_rules": [
                (r["id"], r["name"], r["description"], r["word_category_id"],
                 r["secondary_word_category_id"], r["level"])
                for r in canonicals
            ],
            "categories": [(c["id"], c["name"], c["slug"]) for c in categories],
            "markdown_sha256": hashlib.sha256(result["markdown"].encode()).hexdigest(),
        }
        encoded = json.dumps(snapshot_payload, sort_keys=True, ensure_ascii=False).encode()
        result["snapshot_token"] = hashlib.sha256(encoded).hexdigest()
    return result


def public_lesson(lesson: dict[str, Any]) -> dict[str, Any]:
    result = {
        key: value for key, value in lesson.items()
        if not key.startswith("_") and key not in {"markdown", "snapshot_token"}
    }
    if "markdown" in lesson:
        result["scenario_markdown"] = lesson["markdown"]
    return result


def model_context(lesson: dict[str, Any]) -> dict[str, Any]:
    return {
        "lesson": {
            "name": lesson["name"],
            "description": lesson["description"],
            "native_language": lesson["language_pair"]["native_language"],
            "target_language": lesson["language_pair"]["target_language"],
            "steps": [
                {key: step[key] for key in ("step_number", "title", "description", "word_category", "timings", "linked_rule_name")}
                for step in lesson["steps"]
            ],
        },
        "scenario_markdown": lesson.get("markdown", ""),
        "existing_grammar_rules": [
            {key: rule[key] for key in ("key", "name", "description", "word_category", "secondary_word_category")}
            for rule in lesson["rules"]
        ],
        "canonical_rules": [
            {key: rule[key] for key in ("key", "name", "description", "level", "word_category", "secondary_word_category")}
            for rule in lesson["canonical_rules"]
        ],
        "word_categories": [{"key": category["key"], "name": category["name"]} for category in lesson["categories"]],
    }
