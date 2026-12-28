"""Read-only es-specific audit of legacy construction-name fallbacks.

Run against the development DB before onboarding another target language.
It reports rules whose names matched the deleted Spanish fallbacks and whether
their saved blueprint examples contain explicit parts/sourceRuleId metadata.
This is a historical audit helper, not runtime routing logic; do not extend its
Spanish name patterns into application services.
"""

import json
import re
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from database import SessionLocal
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rules import GrammarRule


LEGACY_PATTERNS = {
    "compound_auxiliary": re.compile(
        r"(haber|haya|hubiera|hube).{0,40}participle|participle.{0,40}(haber|haya|hubiera)"
        r"|ir a \+ infinitive|estar \+ gerund",
        re.IGNORECASE,
    ),
    "negative_command": re.compile(r"negative.*command", re.IGNORECASE),
}


def _slots(value):
    if isinstance(value, dict):
        if isinstance(value.get("slots"), list):
            for slot in value["slots"]:
                if isinstance(slot, dict):
                    yield slot
        for key, child in value.items():
            if key != "slots":
                yield from _slots(child)
    elif isinstance(value, list):
        for child in value:
            yield from _slots(child)


def audit(db) -> list[dict]:
    report = []
    for rule in db.query(GrammarRule).order_by(GrammarRule.name).all():
        matches = [key for key, pattern in LEGACY_PATTERNS.items() if pattern.search(rule.name or "")]
        if not matches:
            continue
        saved = (
            db.query(GrammarRuleExerciseTemplate)
            .filter_by(grammar_rule_id=rule.id)
            .one_or_none()
        )
        blueprints = (saved.template or {}).get("exercise_blueprints", []) if saved else []
        parts = []
        for blueprint in blueprints:
            if not isinstance(blueprint, dict):
                continue
            for slot in _slots(blueprint.get("example") or {}):
                slot_parts = slot.get("parts") or []
                if len(slot_parts) > 1 or (isinstance(slot.get("value"), str) and " " in slot["value"].strip()):
                    parts.append({
                        "kind": blueprint.get("kind"),
                        "value": slot.get("value"),
                        "parts": [
                            {
                                "role": part.get("role"),
                                "baseWord": part.get("baseWord"),
                                "sourceRuleId": part.get("sourceRuleId") or part.get("ruleId"),
                            }
                            for part in slot_parts if isinstance(part, dict)
                        ],
                    })
        report.append({
            "rule_id": str(rule.id),
            "rule_name": rule.name,
            "legacy_patterns": matches,
            "has_template": bool(saved),
            "multiword_examples": parts,
            "needs_admin_review": not parts or any(
                not example["parts"] or any(
                    part.get("baseWord") and not part.get("sourceRuleId")
                    for part in example["parts"]
                )
                for example in parts
            ),
        })
    return report


if __name__ == "__main__":
    with SessionLocal() as session:
        print(json.dumps(audit(session), ensure_ascii=False, indent=2))
