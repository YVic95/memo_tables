"""Spanish-only migration helper: assign subtypes to existing es blueprints.

Do not rerun this one-off for other languages; profile vocabularies and rule data differ.

Assign word_subtypes to existing blueprints by exact rule name (admin-approved).

Only paradigm-pattern rules are tagged — where a pattern mismatch makes
the exercise wrong (e.g. a regular verb in an o->ue stem-changing lesson).
Generic/usage/compound-tense rules stay untagged (empty = any word of the
word_types; Jev still judges those). Deterministic filtering in
services/word_suitability.py then excludes mismatched words before the
decider, visibly, as `excluded_pattern`.

Each changed template is validated as a full ExerciseTemplateDocument and
persisted with version+1 (mirrors routers/exercise_templates._persist_document),
one transaction per template row.

Usage:
  uv run python scripts/apply_blueprint_subtypes.py [--dry-run] [--contains TEXT]
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.orm import Session  # noqa: E402

from database import SessionLocal  # noqa: E402
from graphs.exercise_template_models import ExerciseBlueprint, ExerciseTemplateDocument  # noqa: E402
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate  # noqa: E402
from models.grammar_rules import GrammarRule  # noqa: E402

# Exact rule name -> subtypes assigned to every blueprint of that rule.
RULE_SUBTYPES: dict[str, list[str]] = {
    # verbs — pattern-specific paradigm lessons
    "Completely irregular present subjunctive verbs ser, estar, ir and saber": ["suppletive", "irregular_yo"],
    "Completely irregular pretérito indefinido verbs ser, ir, dar, ver, hacer and decir": ["suppletive", "irregular_preterite"],
    "E to I stem-changing verbs in the present tense": ["stem_e_i"],
    "E to IE stem-changing verbs in the present tense": ["stem_e_ie"],
    "O to UE stem-changing verbs in the present tense": ["stem_o_ue"],
    "Highly irregular stems in the Spanish futuro simple": ["irregular_future", "suppletive"],
    "Highly irregular verbs ser, estar and ir": ["suppletive"],
    "Imperfect subjunctive forms of ser, ir, dar and ver": ["suppletive", "irregular_preterite"],
    "Imperfect subjunctive with irregular preterite stems": ["irregular_preterite"],
    "Irregular affirmative tu imperatives": ["irregular_yo", "suppletive"],
    "Irregular and stem-changing verbs in negative and formal commands": ["stem_e_ie", "stem_o_ue", "stem_e_i", "irregular_yo"],
    "Irregular gerundio forms with stem and spelling changes": ["stem_e_i", "stem_o_ue"],
    "Irregular past participles": ["irregular_participle"],
    "Irregular pretérito imperfecto verbs ser, ir, ver": ["suppletive"],
    "Irregular stems with special pretérito indefinido endings": ["irregular_preterite"],
    "Irregular yo forms in the present tense": ["irregular_yo"],
    "Patterned irregular stems in the Spanish futuro simple": ["irregular_future"],
    "Regular present tense endings for -ar, -er, -ir verbs": ["regular"],
    "Regular formation of the present subjunctive": ["regular"],
    "Stem-changing reflexive verbs in the present tense": ["stem_e_ie", "stem_o_ue"],
    "Stem-changing tu and vosotros imperatives": ["stem_e_ie", "stem_o_ue", "stem_e_i"],
    "Stem-changing verbs are regular in the pretérito imperfecto": ["stem_e_ie", "stem_o_ue", "stem_e_i"],
    "Stem-changing verbs in the present subjunctive": ["stem_e_ie", "stem_o_ue", "stem_e_i"],
    "Verbs with double present irregularity": ["double_irregular", "stem_e_ie", "irregular_yo"],
    "Yo-based irregular stems in the present subjunctive": ["irregular_yo", "suppletive"],
    # nouns
    "Gender Exceptions and el with Stressed A": ["gender_exception"],
    "Nouns with Different Meanings by Gender": ["meaning_by_gender"],
    "Formation and meaning of compound nouns": ["compound"],
    "Plural forms of compound nouns": ["compound", "plural_invariable"],
    # adjectives
    "Invariable adjectives": ["invariable_gender"],
    "Shortened adjective forms (apocope)": ["apocopated"],
    "Irregular comparatives mejor, peor, mayor, menor": ["irregular_comparative"],
    # adverbs
    "Formation of -mente adverbs from adjectives": ["mente_derived"],
    "Coordination of two -mente adverbs with y": ["mente_derived"],
    "Irregular adverbs bien, mal, mejor and peor": ["irregular_suppletive"],
    "Adverbs of time: hoy, ayer, mañana and others": ["time"],
    "Adverbs of place: aquí, ahí, allí and others": ["place"],
    "Adverbs of frequency: siempre, nunca, a veces and others": ["frequency"],
    "Placement of time, place and frequency adverbs": ["time", "place", "frequency"],
    "Adverbs of manner and bien/mal vs bueno/malo": ["manner", "irregular_suppletive", "mente_derived"],
    "Expressing manner with de manera, de forma and fixed phrases": ["manner"],
    "Adverbs of degree and quantity and what they modify": ["degree"],
    "Contrasts poco/un poco, bastante/demasiado, tan/tanto, más/menos": ["degree"],
    "Muy vs mucho and agreement with nouns": ["degree"],
    "Word order with manner and degree adverbs together": ["manner", "degree"],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--contains", default=None)
    args = parser.parse_args()

    db: Session = SessionLocal()
    changed_templates = changed_blueprints = 0
    try:
        templates = db.query(GrammarRuleExerciseTemplate).all()
        for tpl in templates:
            rule = db.get(GrammarRule, tpl.grammar_rule_id)
            if rule is None or rule.name not in RULE_SUBTYPES:
                continue
            if args.contains and args.contains.lower() not in rule.name.lower():
                continue
            tags = RULE_SUBTYPES[rule.name]
            document_data = dict(tpl.template or {})
            blueprints = document_data.get("exercise_blueprints") or []
            touched = False
            for bp in blueprints:
                if bp.get("word_subtypes"):
                    continue
                bp["word_subtypes"] = list(tags)
                touched = True
                changed_blueprints += 1
                print(f"{rule.name} | {bp.get('kind')} -> {tags}")
            if not touched:
                continue
            # validate the whole document through the schema before writing
            document = ExerciseTemplateDocument.model_validate(document_data)
            if args.dry_run:
                changed_templates += 1
                continue
            tpl.version += 1
            tpl.template = document.model_dump(mode="json")
            tpl.updated_at = datetime.now(timezone.utc)
            # The loaded JSON dict was mutated in place above (shared
            # references), so SQLAlchemy sees no net change on assignment;
            # flag it explicitly or the subtypes silently don't persist.
            from sqlalchemy.orm.attributes import flag_modified

            flag_modified(tpl, "template")
            db.commit()
            changed_templates += 1
        print(f"\n{'Dry run — nothing written.' if args.dry_run else 'Saved.'} "
              f"Templates changed: {changed_templates}, blueprints tagged: {changed_blueprints}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
