"""One-off: mark the hubiera-formation sentenceTransformation blueprint
excluded from suitability (dry-run default).

The "Formation with hubiera + past participle" rule's
sentenceTransformation blueprint (index 2) repeatedly produced
double-auxiliary sentences in agent pipeline sessions 6-8 (43-42
exercises per session, all deleted pre-approval; see
docs/agent-sessions/2026-12-28-verb-evaluation.md session 6 #1).
The blueprint's compound parts are structurally correct; the failure
mode is at sentence-generation time. Per the owner-approved fix, this
triple is excluded from suitability going forward via the generic
`exclude_from_suitability` template metadata consumed by
services/word_suitability.py. The table and wordTransformation
blueprints of the same rule are unaffected (their exercises were
correct).

Dry-run (default) prints the planned change and writes nothing.
Apply with: uv run python3 scripts/mark_hubiera_blueprint_excluded.py --apply
Idempotent: an already-marked blueprint is reported and skipped.
"""

import argparse
import copy
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from database import SessionLocal  # noqa: E402
import models.video_scenario_steps  # noqa: E402,F401  (FK target registration)
import models.word_categories  # noqa: E402,F401
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate  # noqa: E402
from models.grammar_rules import GrammarRule  # noqa: E402

RULE_NAME = "Formation with hubiera + past participle"
TARGET_KIND = "sentenceTransformation"


def plan(db):
    rules = db.query(GrammarRule).filter_by(name=RULE_NAME).all()
    changes = []
    for rule in rules:
        row = (
            db.query(GrammarRuleExerciseTemplate)
            .filter_by(grammar_rule_id=rule.id)
            .one_or_none()
        )
        if row is None:
            changes.append((rule, None, None, "no template row"))
            continue
        blueprints = (row.template or {}).get("exercise_blueprints") or []
        for index, blueprint in enumerate(blueprints):
            if blueprint.get("kind") != TARGET_KIND:
                continue
            already = blueprint.get("exclude_from_suitability") is True
            changes.append((rule, row, index, "already marked" if already else "mark"))
    return changes


def apply_changes(db, changes):
    for rule, row, index, action in changes:
        if row is None or action != "mark":
            continue
        template = copy.deepcopy(row.template or {})
        template["exercise_blueprints"][index]["exclude_from_suitability"] = True
        row.template = template
        print(f"marked rule {rule.name!r} blueprint[{index}] ({TARGET_KIND})")
    db.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    args = parser.parse_args()
    with SessionLocal() as session:
        planned = plan(session)
        print(f"planned entries: {len(planned)}")
        for rule, row, index, action in planned:
            print(f"  rule={rule.name!r} blueprint_index={index} action={action}")
        if args.apply:
            apply_changes(session, planned)
            print("applied.")
        else:
            print("dry-run only; pass --apply to write.")
