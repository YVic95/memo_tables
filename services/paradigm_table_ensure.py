"""UI-1 step 1: ensure paradigm tables from exercise templates (plan §12 Q10).

For every rule with a saved template, the blueprint `example.table.rows[]`
entries define the expected GrammarRuleRows. Rows carrying
`table_no`/`position` (Phase 1, §11.8) match by coordinates; legacy
blueprints without them fall back to (label, relative order) with
table_no=1. Existing rows are never overwritten — label mismatches are
reported. Rules whose blueprints define no paradigm rows (only non-table
kinds) are reported `blocked_no_blueprint_rows`: creating a paradigm from
nothing is the separate table-generation flow, never this service's job.
Deterministic only — no LLM calls.
"""

import uuid

from sqlalchemy.orm import Session

from crud.table_data import get_or_create_grammar_rule_row
from crud.word_ingestion_sequence import complete_step
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory


def _blueprint_row_lists(db: Session, rule_id: uuid.UUID) -> list[dict] | None:
    """All blueprint table-row entries for a rule, or None if no template."""
    template_row = (
        db.query(GrammarRuleExerciseTemplate)
        .filter(GrammarRuleExerciseTemplate.grammar_rule_id == rule_id)
        .one_or_none()
    )
    if template_row is None:
        return None
    entries = []
    for blueprint in (template_row.template or {}).get("exercise_blueprints") or []:
        table = ((blueprint.get("example") or {}).get("table") or {})
        for row in table.get("rows") or []:
            entries.append(
                {
                    "kind": blueprint.get("kind"),
                    "label": row.get("label"),
                    "table_no": row.get("table_no") if isinstance(row.get("table_no"), int) else None,
                    "position": row.get("position") if isinstance(row.get("position"), int) else None,
                }
            )
    return entries


def collect_expected_rows(db: Session, rule_id: uuid.UUID) -> dict:
    """Expected GrammarRuleRows for one rule, derived from its blueprints.

    Returns {status, rows, conflicts, mode} where status is one of
    "no_template", "blocked_no_blueprint_rows", "ready".
    """
    entries = _blueprint_row_lists(db, rule_id)
    if entries is None:
        return {"status": "no_template", "rows": [], "conflicts": [], "mode": None}
    if not entries:
        return {"status": "blocked_no_blueprint_rows", "rows": [], "conflicts": [], "mode": None}

    rows: dict[tuple[int, int], dict] = {}
    conflicts: list[dict] = []
    legacy_labels: list[str] = []
    has_coordinates = False
    has_legacy = False

    for entry in entries:
        label = entry["label"]
        if entry["table_no"] is not None and entry["position"] is not None:
            has_coordinates = True
            key = (entry["table_no"], entry["position"])
            if key in rows and rows[key]["label"] != label:
                conflicts.append(
                    {"table_no": key[0], "position": key[1],
                     "labels": [rows[key]["label"], label]}
                )
            else:
                rows[key] = {"table_no": key[0], "position": key[1], "label": label,
                             "source": "coordinates"}
        elif label:
            has_legacy = True
            if label not in legacy_labels:
                legacy_labels.append(label)

    # Legacy fallback (§11.8): (label, relative order), table_no=1. Union by
    # label preserving first-seen order across blueprints.
    for position, label in enumerate(legacy_labels):
        key = (1, position)
        if key in rows and rows[key]["label"] != label:
            conflicts.append(
                {"table_no": 1, "position": position, "labels": [rows[key]["label"], label]}
            )
            continue
        rows[key] = {"table_no": 1, "position": position, "label": label,
                     "source": "legacy_fallback"}

    mode = "coordinates" if has_coordinates and not has_legacy else (
        "legacy_fallback" if has_legacy and not has_coordinates else "mixed"
    )
    return {
        "status": "ready",
        "rows": [rows[key] for key in sorted(rows)],
        "conflicts": conflicts,
        "mode": mode,
    }


def _existing_rows(db: Session, rule_id: uuid.UUID) -> dict[tuple[int, int], GrammarRuleRow]:
    return {
        (row.table_no, row.position): row
        for row in db.query(GrammarRuleRow)
        .filter(GrammarRuleRow.grammar_rule_id == rule_id)
        .all()
    }


def audit_rule(db: Session, rule: GrammarRule) -> dict:
    expected = collect_expected_rows(db, rule.id)
    existing = _existing_rows(db, rule.id)
    category = db.get(WordCategory, rule.word_category_id)
    linked_steps = (
        db.query(GrammarRuleVideoScenarioStep)
        .filter(GrammarRuleVideoScenarioStep.grammar_rule_id == rule.id)
        .count()
    )
    missing = []
    mismatches = []
    for row in expected["rows"]:
        key = (row["table_no"], row["position"])
        current = existing.get(key)
        if current is None:
            missing.append(row)
        elif current.label != row["label"]:
            mismatches.append(
                {"table_no": key[0], "position": key[1],
                 "expected_label": row["label"], "existing_label": current.label}
            )
    first = _first_linked_step(db, rule.id)
    return {
        "grammar_rule_id": str(rule.id),
        "rule_name": rule.name,
        "category_slug": category.slug if category else None,
        "status": expected["status"],
        "mode": expected["mode"],
        "expected_count": len(expected["rows"]),
        "existing_count": len(existing),
        "missing": missing,
        "mismatches": mismatches,
        "conflicts": expected["conflicts"],
        "linked_step_count": linked_steps,
        "first_lesson_order": first["lesson_order"] if first else None,
        "first_lesson_name": first["lesson"] if first else None,
        "first_step_number": first["step_number"] if first else None,
    }


def _first_linked_step(db: Session, rule_id: uuid.UUID) -> dict | None:
    """Earliest linked step: min (lesson_order, step_number) across all links."""
    row = (
        db.query(VideoScenario.name, VideoScenario.lesson_order, VideoScenarioStep.step_number)
        .join(GrammarRuleVideoScenarioStep, GrammarRuleVideoScenarioStep.step_id == VideoScenarioStep.id)
        .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
        .filter(GrammarRuleVideoScenarioStep.grammar_rule_id == rule_id)
        .order_by(VideoScenario.lesson_order, VideoScenarioStep.step_number)
        .first()
    )
    if row is None:
        return None
    name, lesson_order, step_number = row
    return {"lesson": name, "lesson_order": lesson_order, "step_number": step_number}


def _lesson_order_keys(db: Session, rules: list[GrammarRule]) -> dict[uuid.UUID, tuple]:
    """Per-rule sort key: earliest (lesson_order, step_number); unlinked last."""
    keys: dict[uuid.UUID, tuple] = {}
    if rules:
        rows = (
            db.query(
                GrammarRuleVideoScenarioStep.grammar_rule_id,
                VideoScenario.lesson_order,
                VideoScenarioStep.step_number,
            )
            .join(VideoScenarioStep, VideoScenarioStep.id == GrammarRuleVideoScenarioStep.step_id)
            .join(VideoScenario, VideoScenario.id == VideoScenarioStep.scenario_id)
            .filter(GrammarRuleVideoScenarioStep.grammar_rule_id.in_([r.id for r in rules]))
            .all()
        )
        for rule_id, lesson_order, step_number in rows:
            candidate = (lesson_order, step_number)
            if rule_id not in keys or candidate < keys[rule_id]:
                keys[rule_id] = candidate
    return keys


def gate_status(reports: list[dict]) -> dict:
    """Derived step-1 gate: satisfied when every rule that *should* have
    rows (a ready rule — its blueprints define expected rows) is fully
    populated with no mismatches/conflicts. Blocked rules (no expected
    rows defined anywhere) and template-less rules do not block: there is
    nothing expected of them yet. Requires at least one ready rule.
    """
    ready = [r for r in reports if r["status"] == "ready"]
    incomplete = [
        r for r in ready if r["missing"] or r["mismatches"] or r["conflicts"]
    ]
    return {
        "satisfied": bool(ready) and not incomplete,
        "ready_rules": len(ready),
        "ready_fully_populated": len(ready) - len(incomplete),
        "ready_incomplete": len(incomplete),
        "blocking_reason": (
            None
            if bool(ready) and not incomplete
            else (
                "no ready rules defined yet"
                if not ready
                else f"{len(incomplete)} expected rule(s) still missing rows or mismatched"
            )
        ),
    }


def ensure_paradigm_tables(
    db: Session,
    *,
    dry_run: bool = True,
    rule_ids: list[uuid.UUID] | None = None,
    complete_sequence_if_clean: bool = True,
) -> dict:
    """Audit every rule (optionally scoped to rule_ids) and, unless dry_run,
    create missing GrammarRuleRows from blueprint expectations.

    Existing rows (including label mismatches) are left untouched. The
    forced-sequence step `table_creation` auto-completes when the derived
    gate is satisfied (see gate_status): every ready rule fully populated,
    regardless of blocked (no-expectation) rules.
    """
    query = db.query(GrammarRule)
    if rule_ids is not None:
        query = query.filter(GrammarRule.id.in_(rule_ids))
    rules = query.all()
    # Global lesson order: earliest linked (lesson_order, step_number) first;
    # unlinked rules last; name breaks ties deterministically.
    order_keys = _lesson_order_keys(db, rules)
    rules.sort(
        key=lambda r: (
            order_keys.get(r.id, (float("inf"), float("inf"))),
            r.name,
            str(r.id),
        )
    )

    reports = []
    rows_created = 0
    for rule in rules:
        report = audit_rule(db, rule)
        if report["status"] == "ready" and not dry_run:
            for row in report["missing"]:
                created = get_or_create_grammar_rule_row(
                    db,
                    rule.id,
                    row["label"],
                    None,
                    row["table_no"],
                    row["position"],
                    commit=False,
                )
                if created.label == row["label"]:
                    rows_created += 1
            report = audit_rule(db, rule)
            report["created_this_run"] = len(report["missing"]) == 0
        reports.append(report)

    if not dry_run:
        db.commit()

    blocked = [r for r in reports if r["status"] != "ready"]
    mismatched = [r for r in reports if r["mismatches"] or r["conflicts"]]
    summary = {
        "rules_considered": len(reports),
        "rules_ready": len(reports) - len(blocked),
        "blocked_no_blueprint_rows": sum(
            1 for r in blocked if r["status"] == "blocked_no_blueprint_rows"
        ),
        "no_template": sum(1 for r in blocked if r["status"] == "no_template"),
        "rules_with_mismatches": len(mismatched),
        "rows_expected": sum(r["expected_count"] for r in reports),
        "rows_existing": sum(r["existing_count"] for r in reports),
        "rows_missing": sum(len(r["missing"]) for r in reports),
        "rows_created": rows_created,
        "dry_run": dry_run,
    }

    gate = gate_status(reports)
    summary["ready_rules_fully_populated"] = gate["ready_fully_populated"]

    sequence_completed = False
    if (
        not dry_run
        and complete_sequence_if_clean
        and rule_ids is None
        and gate["satisfied"]
    ):
        complete_step(
            db,
            "table_creation",
            details=summary,
        )
        sequence_completed = True

    return {
        "rules": reports,
        "summary": summary,
        "gate": gate,
        "sequence_step_completed": sequence_completed,
    }
