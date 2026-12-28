"""One-off backfill of legacy compound-blueprint part metadata (dry-run default).

Legacy blueprint examples decompose multiword cells as bare slot values,
without the explicit parts/sourceRuleId metadata the writer now requires:
auxiliary parts (haber/estar/ir compounds) fail with "needs an explicit
sourceRuleId" and negative-command cells tokenize to role-less parts that
assembly rejects. This script, run once against the dev DB:

1. For every template part with a baseWord, a value, and no sourceRuleId:
   resolve the source rule as the unique same-language rule under which
   that base word has a stored form equal to the part value (data-driven,
   no name parsing). Ambiguous or unresolved parts are reported and left
   untouched.
2. For negative-command slots (rule name matches /negative/i — this is a
   Spanish audit-style data script, cf.
   scripts/audit_spanish_construction_blueprints.py) whose slot value is
   a two-token string without parts: rewrite as explicit parts
   [literal token1, verb token2 with baseWord = the slot's column lexeme
   and sourceRuleId = the present-subjunctive formation rule], which is
   the rule negative commands are built from (their forms are present
   subjunctive forms; verified against stored forms of processed words).

Dry-run (default) prints the planned changes and writes nothing.
Apply with: uv run python3 scripts/backfill_compound_blueprint_parts.py --apply
"""

import argparse
import copy
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from database import SessionLocal  # noqa: E402
import models.video_scenario_steps  # noqa: E402,F401  (FK target registration)
import models.word_categories  # noqa: E402,F401
from models.base_words import BaseWord  # noqa: E402
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate  # noqa: E402
from models.grammar_rules import GrammarRule  # noqa: E402
from models.word_forms import WordForm  # noqa: E402
from models.word_rule_assignments import WordRuleAssignment  # noqa: E402

NEGATIVE_RULE = re.compile(r"negative", re.IGNORECASE)
# Negative commands are formed from present-subjunctive forms.
NEGATIVE_SOURCE_RULE_NAME = "Regular formation of the present subjunctive"


def _resolve_source_rule_id(db, language_id, word_text, form_text):
    """Rule IDs under which `word_text` has a stored form == form_text."""
    word = (
        db.query(BaseWord)
        .filter_by(text=word_text, language_id=language_id)
        .first()
    )
    if word is None:
        return []
    rule_ids = []
    for assignment in db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all():
        if db.query(WordForm).filter_by(
            word_rule_assignment_id=assignment.id, form=form_text
        ).first():
            rule = db.get(GrammarRule, assignment.grammar_rule_id)
            if rule is not None and rule.language_id == language_id:
                rule_ids.append(str(rule.id))
    return sorted(set(rule_ids))


def _walk_slots(node):
    """Yield (slot_dict, table_dict) for every slot in a template example."""
    if isinstance(node, dict):
        slots = node.get("slots")
        if isinstance(slots, list):
            for slot in slots:
                if isinstance(slot, dict):
                    yield slot, node
        for key, child in node.items():
            if key != "slots":
                yield from _walk_slots(child)
    elif isinstance(node, list):
        for child in node:
            yield from _walk_slots(child)


def plan(db):
    changes = []
    skipped = []
    negative_source = {}
    for template_row in db.query(GrammarRuleExerciseTemplate).all():
        rule = db.get(GrammarRule, template_row.grammar_rule_id)
        if rule is None:
            continue
        template = template_row.template or {}
        for bp_index, blueprint in enumerate(template.get("exercise_blueprints") or []):
            if not isinstance(blueprint, dict):
                continue
            example = blueprint.get("example") or {}
            table = ((example.get("table") or {}) if isinstance(example, dict) else {})
            columns = table.get("columns") or []
            for slot, _parent in _walk_slots(example):
                # 1. Explicit parts missing sourceRuleId. Multi-part
                # context only: the slot itself carries >1 parts, or it is
                # one of several per-part slots in its cell (combined
                # blueprints decompose that way). Single-part cells need
                # no component resolution.
                sibling_count = len((_parent or {}).get("slots") or [])
                if len(slot.get("parts") or []) <= 1 and sibling_count <= 1:
                    parts_to_resolve = []
                else:
                    parts_to_resolve = slot.get("parts") or []
                for part in parts_to_resolve:
                    if not isinstance(part, dict):
                        continue
                    if part.get("sourceRuleId") or part.get("ruleId"):
                        continue
                    base_word = part.get("baseWord")
                    value = part.get("value")
                    if not base_word or not isinstance(value, str) or not value.strip():
                        continue
                    candidates = _resolve_source_rule_id(
                        db, rule.language_id, base_word, value.strip()
                    )
                    candidates = [c for c in candidates if c != str(rule.id)]
                    if len(candidates) != 1:
                        skipped.append({
                            "rule": rule.name, "blueprint_index": bp_index,
                            "reason": f"part baseWord={base_word!r} value={value!r}: "
                                      f"{len(candidates)} candidate rules",
                        })
                        continue
                    changes.append({
                        "rule": rule.name, "blueprint_index": bp_index,
                        "kind": "sourceRuleId",
                        "detail": f"part baseWord={base_word!r} value={value!r} "
                                  f"-> sourceRuleId={candidates[0]}",
                        "_template_row_id": str(template_row.id),
                        "_apply": ("part", template_row.id, bp_index, slot, part, candidates[0]),
                    })
                # 2. Negative-command two-token slot values without parts.
                if not NEGATIVE_RULE.search(rule.name or ""):
                    continue
                value = slot.get("value")
                if slot.get("parts") or not isinstance(value, str):
                    continue
                tokens = value.split()
                if len(tokens) != 2:
                    continue
                col_index = slot.get("baseWordIndex")
                lexeme = None
                if isinstance(col_index, int) and 0 <= col_index < len(columns):
                    lexeme = (columns[col_index] or {}).get("label")
                if not lexeme:
                    skipped.append({
                        "rule": rule.name, "blueprint_index": bp_index,
                        "reason": f"slot value={value!r}: no column lexeme",
                    })
                    continue
                key = str(rule.language_id)
                if key not in negative_source:
                    src = db.query(GrammarRule).filter_by(
                        name=NEGATIVE_SOURCE_RULE_NAME, language_id=rule.language_id
                    ).all()
                    negative_source[key] = str(src[0].id) if len(src) == 1 else None
                source_id = negative_source[key]
                if not source_id:
                    skipped.append({
                        "rule": rule.name, "blueprint_index": bp_index,
                        "reason": f"slot value={value!r}: source rule "
                                  f"{NEGATIVE_SOURCE_RULE_NAME!r} not uniquely found",
                    })
                    continue
                changes.append({
                    "rule": rule.name, "blueprint_index": bp_index,
                    "kind": "explicit_parts",
                    "detail": f"slot value={value!r} lexeme={lexeme!r} -> "
                              f"[literal {tokens[0]!r}, verb {tokens[1]!r} "
                              f"sourceRuleId={source_id}]",
                    "_template_row_id": str(template_row.id),
                    "_apply": ("slot", template_row.id, bp_index, slot, tokens, lexeme, source_id),
                })
    return changes, skipped


def apply_changes(db, changes):
    by_row: dict = {}
    for change in changes:
        by_row.setdefault(change["_template_row_id"], []).append(change["_apply"])
    for row_id, actions in by_row.items():
        row = db.get(GrammarRuleExerciseTemplate, row_id)
        template = copy.deepcopy(row.template or {})
        # Re-walk the copied template and match actions by object identity
        # is fragile across the copy; instead replay by blueprint index
        # and slot value/part descriptors recorded in the plan.
        for action in actions:
            kind = action[0]
            if kind == "part":
                _, _, bp_index, _slot, part, source_id = action
                for slot, _parent in _walk_slots(
                    (template.get("exercise_blueprints") or [])[bp_index].get("example") or {}
                ):
                    for candidate in slot.get("parts") or []:
                        if (
                            isinstance(candidate, dict)
                            and candidate.get("baseWord") == part.get("baseWord")
                            and candidate.get("value") == part.get("value")
                            and not candidate.get("sourceRuleId")
                            and not candidate.get("ruleId")
                        ):
                            candidate["sourceRuleId"] = source_id
            else:
                _, _, bp_index, _slot, tokens, lexeme, source_id = action
                for slot, _parent in _walk_slots(
                    (template.get("exercise_blueprints") or [])[bp_index].get("example") or {}
                ):
                    if slot.get("parts"):
                        continue
                    if slot.get("value") == " ".join(tokens):
                        slot["parts"] = [
                            {"role": "literal", "mode": None, "value": tokens[0]},
                            {
                                "role": "verb", "mode": "transformation",
                                "value": tokens[1], "baseWord": lexeme,
                                "sourceRuleId": source_id,
                            },
                        ]
        row.template = template
    db.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = parser.parse_args()
    with SessionLocal() as session:
        planned, skipped = plan(session)
        print(f"planned changes: {len(planned)}")
        for change in planned:
            print(f"  [{change['kind']}] {change['rule']} bp{change['blueprint_index']}: {change['detail']}")
        print(f"skipped: {len(skipped)}")
        for item in skipped:
            print(f"  SKIP {item['rule']} bp{item['blueprint_index']}: {item['reason']}")
        if args.apply:
            apply_changes(session, planned)
            print("applied.")
        else:
            print("dry-run only; pass --apply to write.")
