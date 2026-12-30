"""One-off: mark the Formation of Noun Plurals wordTransformation
blueprint (index 0) excluded from suitability (dry-run default).

Since the owner-directed sentenceTransformation blueprint (bp2) was
added to "Formation of Noun Plurals", that blueprint's table path uses
every row, so paradigms store the plural in every row. The older bp0
wordTransformation on the same rule then writes a 6-row
all-same-plural exercise for every noun — a known junk side effect
(unapproved drafts in the 2026-12-30 noun pilot/batch 2 and batch 3;
see docs/agent-sessions/2026-12-30-noun-session.md). Excluding bp0 via
the generic `exclude_from_suitability` template metadata (consumed by
services/word_suitability.py; precedents:
scripts/mark_hubiera_blueprint_excluded.py,
scripts/mark_quantifiers_variant_blueprint_excluded.py) stops offering
the unwritable-as-intended triple to the decider. The sentenceGapChoice
(bp1) and sentenceTransformation (bp2) blueprints of the same rule are
unaffected, and direct writer calls still work explicitly.

Dry-run (default) prints the planned change and writes nothing.
Apply with: uv run python3 scripts/mark_formation_wordtransformation_excluded.py --apply
Idempotent: an already-marked blueprint is reported and skipped.
"""

import argparse
import copy
import hashlib
import json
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

RULE_NAME = "Formation of Noun Plurals"
TARGET_KIND = "wordTransformation"
TARGET_INDEX = 0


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
            if index != TARGET_INDEX or blueprint.get("kind") != TARGET_KIND:
                continue
            already = blueprint.get("exclude_from_suitability") is True
            changes.append((rule, row, index, "already marked" if already else "mark"))
    return changes


def apply_changes(db, changes):
    for rule, row, index, action in changes:
        if row is None or action != "mark":
            continue
        prior_hash = hashlib.sha256(
            json.dumps(row.template or {}, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:12]
        template = copy.deepcopy(row.template or {})
        template["exercise_blueprints"][index]["exclude_from_suitability"] = True
        row.template = template
        print(f"marked rule {rule.name!r} blueprint[{index}] ({TARGET_KIND}); prior template sha256[:12]={prior_hash}")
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
