"""Spanish-only dry-run subtype suggestions for existing es blueprints (writes NOTHING).

Do not rerun this one-off for other languages; it uses Spanish rule-name keywords.

Proposes `word_subtypes` per blueprint from rule-name keywords, for admin
review in the template editor (plan: deterministic pattern routing).
Blueprints that already carry word_subtypes, or whose rule name matches
no keyword row, are reported as generic/untagged.

Usage:
  uv run python scripts/suggest_blueprint_subtypes.py [--contains TEXT]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import SessionLocal  # noqa: E402
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate  # noqa: E402
from models.grammar_rules import GrammarRule  # noqa: E402
from models.word_categories import WordCategory  # noqa: E402

# (needle in rule name, category slug or None=any, suggested tags)
RULES = [
    ("o to ue stem-changing", "verb", ["stem_o_ue"]),
    ("e to ie stem-changing", "verb", ["stem_e_ie"]),
    ("e to i stem-changing", "verb", ["stem_e_i"]),
    ("stem-changing verbs in the present subjunctive", "verb", ["stem_e_ie", "stem_o_ue", "stem_e_i"]),
    ("stem-changing tu and vosotros imperatives", "verb", ["stem_e_ie", "stem_o_ue", "stem_e_i"]),
    ("stem-changing reflexive", "verb", ["stem_e_ie", "stem_o_ue", "stem_e_i"]),
    ("stem-changing verbs are regular in the pretérito imperfecto", "verb", ["stem_e_ie", "stem_o_ue", "stem_e_i"]),
    ("irregular and stem-changing verbs in negative and formal commands", "verb", ["stem_e_ie", "stem_o_ue", "stem_e_i", "irregular_yo"]),
    ("irregular yo forms", "verb", ["irregular_yo"]),
    ("double present irregularity", "verb", ["double_irregular"]),
    ("yo-based irregular stems", "verb", ["irregular_yo"]),
    ("patterned irregular stems in the spanish futuro", "verb", ["irregular_future"]),
    ("highly irregular stems in the spanish futuro", "verb", ["irregular_future", "suppletive"]),
    ("irregular stems with special pretérito indefinido", "verb", ["irregular_preterite"]),
    ("spelling changes and third-person stem changes", "verb", ["stem_e_i", "stem_o_ue"]),
    ("irregular past participles", "verb", ["irregular_participle"]),
    ("irregular affirmative tu imperatives", "verb", ["irregular_yo", "suppletive"]),
    ("highly irregular verbs ser, estar and ir", "verb", ["suppletive"]),
    ("completely irregular", "verb", ["suppletive"]),
    ("regular present tense endings", "verb", ["regular"]),
    ("regular formation of the gerundio", "verb", ["regular", "stem_e_ie", "stem_o_ue", "stem_e_i"]),
    ("regular past participle", "verb", ["regular"]),
    ("gender exceptions", "noun", ["gender_exception"]),
    ("different meanings by gender", "noun", ["meaning_by_gender"]),
    ("formation of noun plurals", "noun", ["plural_es", "plural_invariable"]),
    ("plural forms of compound nouns", "noun", ["compound", "plural_invariable"]),
    ("invariable adjectives", "adjective", ["invariable_gender"]),
    ("shortened adjective forms", "adjective", ["apocopated"]),
    ("irregular comparatives", "adjective", ["irregular_comparative"]),
    ("formation of -mente", "adverb", ["mente_derived"]),
    ("irregular adverbs", "adverb", ["irregular_suppletive"]),
    ("adverbs of time", "adverb", ["time"]),
    ("adverbs of place", "adverb", ["place"]),
    ("adverbs of frequency", "adverb", ["frequency"]),
]


def suggest(rule_name: str, category_slug: str):
    low = rule_name.lower()
    for needle, cat, tags in RULES:
        if needle in low and (cat is None or cat == category_slug):
            return tags
    return []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--contains", default=None)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        templates = db.query(GrammarRuleExerciseTemplate).all()
        suggested = generic = already = 0
        for tpl in templates:
            rule = db.get(GrammarRule, tpl.grammar_rule_id)
            if rule is None:
                continue
            category = db.get(WordCategory, rule.word_category_id)
            category_slug = category.slug if category else "?"
            if args.contains and args.contains.lower() not in rule.name.lower():
                continue
            tags = suggest(rule.name, category_slug)
            for bp in (tpl.template or {}).get("exercise_blueprints") or []:
                if bp.get("word_subtypes"):
                    already += 1
                    continue
                if tags:
                    suggested += 1
                    print(f"{rule.name} | [{category_slug}] {bp.get('kind')} -> {tags}")
                else:
                    generic += 1
        print(f"\nDry run only — nothing written. Suggested: {suggested}, "
              f"generic (no suggestion): {generic}, already tagged: {already}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
