"""Audit blueprint word_types for backfill pollution (plan §11.12, Phase 1).

Migration 9f4b2d7c1a60 backfilled every pre-existing blueprint with
``word_types: ["noun"]``. On a non-noun rule that signature means the
Phase 2 word_types filter would never route that rule's own words to the
blueprint. This script reports, per blueprint:

* ``suspect_backfill`` — word_types == ["noun"] on a rule whose primary
  (and secondary) category is not noun;
* ``missing_rule_category`` — neither the rule's primary nor secondary
  category appears in word_types;
* ``unclassified`` — empty word_types (decided semantics: exclude + flag
  for admin; reported only, never auto-fixed);
* ``unknown_slug`` — a slug not present in word_categories (report only).

``--fix`` rewrites suspect/missing blueprints to the union of their
current word_types with the rule's primary/secondary categories (never
dropping an existing slug, so nothing that matched before stops
matching). Dry-run by default; --out writes the JSON report either way.

Usage (from memo_tables/):
    uv run python scripts/audit_blueprint_word_types.py [--fix] [--out FILE]
"""

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def classify_word_types(word_types, primary_slug, secondary_slug, valid_slugs):
    """Return (status, proposed_word_types | None) for one blueprint."""
    word_types = list(word_types or [])
    if any(slug not in valid_slugs for slug in word_types):
        return "unknown_slug", None
    if not word_types:
        return "unclassified", None
    rule_categories = [s for s in (primary_slug, secondary_slug) if s]
    proposed = list(word_types)
    for slug in rule_categories:
        if slug not in proposed:
            proposed.append(slug)
    if word_types == ["noun"] and "noun" not in rule_categories:
        return "suspect_backfill", proposed
    if not any(slug in word_types for slug in rule_categories):
        return "missing_rule_category", proposed
    return "ok", None


def iter_blueprints(template):
    if isinstance(template, dict):
        for index, blueprint in enumerate(template.get("exercise_blueprints") or []):
            if isinstance(blueprint, dict):
                yield index, blueprint


def apply_fixes(template, primary_slug, secondary_slug, valid_slugs):
    """Return (new_template, changed_count); the input is not mutated."""
    updated = copy.deepcopy(template)
    changed = 0
    for _index, blueprint in iter_blueprints(updated):
        status, proposed = classify_word_types(
            blueprint.get("word_types"), primary_slug, secondary_slug, valid_slugs
        )
        if status in ("suspect_backfill", "missing_rule_category") and proposed:
            blueprint["word_types"] = proposed
            changed += 1
    return updated, changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fix", action="store_true", help="apply union fixes and commit")
    parser.add_argument("--out", help="write JSON report to this path")
    args = parser.parse_args()

    from sqlalchemy.orm import aliased

    from database import SessionLocal
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_categories import WordCategory

    primary = aliased(WordCategory)
    secondary = aliased(WordCategory)
    report = []
    counts = {}
    with SessionLocal() as db:
        valid_slugs = {slug for (slug,) in db.query(WordCategory.slug).all()}
        rows = (
            db.query(GrammarRuleExerciseTemplate, GrammarRule, primary, secondary)
            .join(GrammarRule, GrammarRule.id == GrammarRuleExerciseTemplate.grammar_rule_id)
            .join(primary, primary.id == GrammarRule.word_category_id)
            .outerjoin(secondary, secondary.id == GrammarRule.secondary_word_category_id)
            .all()
        )
        changed_templates = 0
        for template_row, rule, primary_cat, secondary_cat in rows:
            template = template_row.template if isinstance(template_row.template, dict) else {}
            for index, blueprint in iter_blueprints(template):
                status, proposed = classify_word_types(
                    blueprint.get("word_types"),
                    primary_cat.slug,
                    secondary_cat.slug if secondary_cat else None,
                    valid_slugs,
                )
                counts[status] = counts.get(status, 0) + 1
                if status != "ok":
                    report.append({
                        "rule_id": str(rule.id), "rule_name": rule.name,
                        "rule_category": primary_cat.slug,
                        "secondary_category": secondary_cat.slug if secondary_cat else None,
                        "blueprint_index": index, "kind": blueprint.get("kind"),
                        "word_types": blueprint.get("word_types") or [],
                        "status": status, "proposed_word_types": proposed,
                    })
            if args.fix:
                updated, changed = apply_fixes(
                    template, primary_cat.slug,
                    secondary_cat.slug if secondary_cat else None, valid_slugs,
                )
                if changed:
                    template_row.template = updated
                    changed_templates += changed
        if args.fix and changed_templates:
            db.commit()

    payload = {"counts": counts, "fix_applied": args.fix, "findings": report}
    print(json.dumps(counts, indent=2))
    for finding in report:
        print(finding)
    if args.out:
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
