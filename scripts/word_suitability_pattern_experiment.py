"""Spanish-only pattern-suitability experiment: what information does Jev need?

This experiment uses es→en examples and is not a cross-language calibration set.

Real pipeline candidates (word x rule blueprint x step, from the dev DB)
with grammar-known expected bands, focused on the failure found live
2026-12-24: hablar (regular -ar) scored 97% accept for an o->ue
stem-changing sentenceTransformation blueprint.

Variants (state/criteria richness, one factor at a time):
  v0  current pipeline shape (no word-pattern facts, generic per-kind
      false criterion, rationale+blueprint+rule name in instructions)
  v1  v0 + explicit word-pattern property in state (gloss + pattern facts)
  v2  v0 + pattern-match requirement appended to the false criterion
  v3  v1 + v2 + rule description + blueprint example words in instructions

Jev only (typesafe/jev-1.16), batched per word like the pipeline.
Usage:
  uv run python scripts/word_suitability_pattern_experiment.py [--variants v0,v1] [--out FILE]
Writes JSON results (default suitability_pattern_experiment_results.json).
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import SessionLocal  # noqa: E402
from graphs.llm import decide  # noqa: E402
from services.word_suitability import KIND_FALSE_CRITERIA, band_of  # noqa: E402

JEV = "typesafe/jev-1.16"

# (word, category, pattern_facts_for_state, rule_name_needle, preferred_kind, expected_band)
CASES = [
    # verbs — stem-changing / irregular pattern rules
    ("hablar", "verb", "regular -ar verb, present conjugation fully regular, no stem change, no irregular yo form", "O to UE stem-changing", "sentenceTransformation", "skip"),
    ("poder", "verb", "o->ue stem-changing verb (puedo, puedes...; nosotros kept: podemos)", "O to UE stem-changing", "sentenceTransformation", "accept"),
    ("hablar", "verb", "regular -ar verb, present conjugation fully regular, no stem change, no irregular yo form", "E to IE stem-changing", "sentenceTransformation", "skip"),
    ("pensar", "verb", "e->ie stem-changing verb (pienso, piensas...; nosotros kept: pensamos)", "E to IE stem-changing", "sentenceTransformation", "accept"),
    ("comer", "verb", "regular -er verb, present conjugation fully regular, no stem change", "E to I stem-changing", "sentenceTransformation", "skip"),
    ("pedir", "verb", "e->i stem-changing verb (pido, pides...; nosotros kept: pedimos)", "E to I stem-changing", "sentenceTransformation", "accept"),
    ("hablar", "verb", "regular -ar verb, present conjugation fully regular, no stem change, no irregular yo form", "Irregular yo forms", "sentenceTransformation", "skip"),
    ("salir", "verb", "irregular yo form: salgo (other present forms regular)", "Irregular yo forms", "sentenceTransformation", "accept"),
    ("tener", "verb", "double irregularity: e->ie stem change AND irregular yo form tengo", "Irregular yo forms", "sentenceTransformation", "accept"),
    ("ser", "verb", "completely irregular/suppletive present (soy, eres, es...)", "Highly irregular verbs ser, estar and ir", "table", "accept"),
    ("hablar", "verb", "regular -ar verb, present conjugation fully regular, no stem change, no irregular yo form", "Highly irregular verbs ser, estar and ir", "table", "skip"),
    ("llover", "verb", "defective weather verb: only third-person singular forms exist (llueve); no full paradigm", "Regular present tense endings", "table", "skip"),
    ("poder", "verb", "o->ue stem-changing verb (puedo, puedes...; nosotros kept: podemos)", "Regular present tense endings", "table", "skip"),
    ("dormir", "verb", "o->ue stem-changing verb in the present (duermo, duermes...)", "O to UE stem-changing", "table", "accept"),
    # nouns — gender exceptions / plural formation
    ("mesa", "noun", "regular feminine noun ending -a (la mesa, las mesas)", "Gender Exceptions and el with Stressed A", "sentenceTransformation", "skip"),
    ("problema", "noun", "masculine noun ending -a (el problema) — gender exception", "Gender Exceptions and el with Stressed A", "sentenceTransformation", "accept"),
    ("mano", "noun", "feminine noun ending -o (la mano) — gender exception", "Gender Exceptions and el with Stressed A", "sentenceTransformation", "accept"),
    ("flor", "noun", "feminine noun; plural formed with -es (flores), not regular -s", "Formation of Noun Plurals", "wordTransformation", "accept"),
    ("paraguas", "noun", "invariable noun: singular and plural identical (el paraguas / los paraguas)", "Formation of Noun Plurals", "wordTransformation", "skip"),
    # adverbs — -mente formation / irregular / time adverbs
    ("claramente", "adverb", "adverb derived from the feminine adjective clara + -mente (claramente = clearly)", "Formation of -mente adverbs", "sentenceTransformation", "accept"),
    ("hoy", "adverb", "invariable time adverb meaning today; not derived with -mente", "Formation of -mente adverbs", "sentenceTransformation", "skip"),
    ("despacio", "adverb", "invariable manner adverb meaning slowly; cannot take -mente (*despaciamente is wrong)", "Formation of -mente adverbs", "sentenceTransformation", "skip"),
    ("bien", "adverb", "irregular adverb meaning well (suppletive counterpart of bueno)", "Irregular adverbs bien, mal", "sentenceTransformation", "accept"),
    ("claramente", "adverb", "adverb derived from the feminine adjective clara + -mente (claramente = clearly)", "Irregular adverbs bien, mal", "sentenceTransformation", "skip"),
    ("hoy", "adverb", "invariable time adverb meaning today; not derived with -mente", "Adverbs of time", "sentenceTransformation", "accept"),
    ("claramente", "adverb", "adverb derived from the feminine adjective clara + -mente (claramente = clearly)", "Adverbs of time", "sentenceTransformation", "skip"),
]

PATTERN_FALSE_ADDENDUM = (
    " The word does not exhibit the specific pattern this rule/blueprint teaches "
    "(see the rule name, blueprint rationale and example words): it belongs to a "
    "different conjugation/gender/formation class than the blueprint's examples."
)


def _example_words(example, limit=6):
    words = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("baseWord", "baseWords") and isinstance(value, str) and value not in words:
                    words.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(example or {})
    return words[:limit]


def load_cases(db):
    from sqlalchemy import text

    loaded = []
    for word, cat, facts, needle, kind_pref, expected in CASES:
        rule = db.execute(
            text(
                "SELECT gr.id, gr.name, gr.description FROM grammar_rules gr "
                "JOIN word_categories wc ON wc.id = gr.word_category_id "
                "WHERE wc.slug = :cat AND gr.name ILIKE :needle LIMIT 1"
            ),
            {"cat": cat, "needle": f"%{needle}%"},
        ).fetchone()
        if not rule:
            loaded.append({"word": word, "error": f"rule not found: {needle}"})
            continue
        rule_id, rule_name, rule_desc = rule
        tpl = db.execute(
            text("SELECT template FROM grammar_rule_exercise_templates WHERE grammar_rule_id = :r"),
            {"r": rule_id},
        ).fetchone()
        blueprints = ((tpl[0] or {}).get("exercise_blueprints") or []) if tpl else []
        blueprint = next((b for b in blueprints if b.get("kind") == kind_pref), None)
        if blueprint is None:
            # Fall back to the rule's first blueprint: the pattern-match
            # question is kind-agnostic, and several rules only ship
            # table-family kinds. The actual kind is recorded in results.
            blueprint = blueprints[0] if blueprints else None
        if blueprint is None:
            loaded.append({"word": word, "error": f"no blueprint on {rule_name}"})
            continue
        step = db.execute(
            text(
                "SELECT vs.id, vs.title, vs.step_number, vsc.name, vsc.lesson_order "
                "FROM grammar_rule_video_scenario_steps link "
                "JOIN video_scenario_steps vs ON vs.id = link.step_id "
                "JOIN video_scenarios vsc ON vsc.id = vs.scenario_id "
                "WHERE link.grammar_rule_id = :r ORDER BY vsc.lesson_order, vs.step_number LIMIT 1"
            ),
            {"r": rule_id},
        ).fetchone()
        loaded.append(
            {
                "word": word,
                "category": cat,
                "pattern_facts": facts,
                "rule_name": rule_name,
                "rule_description": rule_desc or "",
                "kind": blueprint.get("kind"),
                "rationale": blueprint.get("rationale") or "",
                "blueprint": blueprint.get("blueprint") or "",
                "example_words": _example_words(blueprint.get("example")),
                "step_title": step[1] if step else "",
                "step_number": step[2] if step else None,
                "lesson": step[3] if step else "",
                "expected": expected,
            }
        )
    return loaded


def build_variant(case, variant, key):
    instructions = (
        f"Is a {case['kind']} exercise from this blueprint suitable for the word "
        f"'{case['word']}' ({case['category']}) at this lesson step? "
        f"Blueprint rationale: {case['rationale']}. "
        f"Blueprint instructions: {case['blueprint']}. "
        f"Rule: {case['rule_name']}. "
        f"Lesson step: {case['lesson']} step {case['step_number']} ({case['step_title']})."
    )
    if variant in ("v3",):
        instructions += f" Rule description: {case['rule_description']}."
        if case["example_words"]:
            instructions += f" Blueprint example words: {', '.join(case['example_words'])}."
    false_criterion = KIND_FALSE_CRITERIA.get(case["kind"], "This exercise does not fit this word at this lesson step.")
    if variant in ("v2", "v3"):
        false_criterion += PATTERN_FALSE_ADDENDUM
    return {
        "type": "noul",
        "instructions": instructions,
        "criteria": {
            "true": f"This {case['kind']} exercise fits this word at this step.",
            "false": false_criterion,
        },
    }


def state_for(cases, variant):
    first = cases[0]
    properties = {}
    if variant in ("v1", "v3"):
        properties["word_pattern"] = first["pattern_facts"]
    return {
        "word": first["word"],
        "category": first["category"],
        "properties": properties,
        "candidates": [
            {"kind": c["kind"], "rule_name": c["rule_name"], "lesson": c["lesson"]} for c in cases
        ],
    }


def run_variant(db_cases, variant):
    by_word = {}
    for case in db_cases:
        if "error" in case:
            continue
        by_word.setdefault(case["word"], []).append(case)
    results = []
    for word, cases in by_word.items():
        questions = {f"cand_{i:02d}": build_variant(c, variant, f"cand_{i:02d}") for i, c in enumerate(cases)}
        # build_variant signature compat (key unused beyond shape)
        result = decide(state_for(cases, variant), questions, models=[JEV], rounds=2)
        answers = result.get("answers") or {}
        for i, case in enumerate(cases):
            prob = (answers.get(f"cand_{i:02d}") or {}).get("probability")
            results.append({**case, "probability": prob, "predicted": band_of(prob), "variant": variant})
        print(f"  [{variant}] {word}: done ({time.strftime('%H:%M:%S')})", flush=True)
    return results


def score(rows):
    ok = sum(1 for r in rows if r["predicted"] == r["expected"])
    false_accepts = [r for r in rows if r["expected"] == "skip" and r["predicted"] == "accept"]
    false_skips = [r for r in rows if r["expected"] == "accept" and r["predicted"] == "skip"]
    return {
        "n": len(rows),
        "exact_band": ok,
        "false_accepts": len(false_accepts),
        "false_skips": len(false_skips),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variants", default="v0,v1,v2,v3")
    parser.add_argument("--out", default="suitability_pattern_experiment_results.json")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        cases = load_cases(db)
    finally:
        db.close()
    for c in cases:
        if "error" in c:
            print(f"LOAD ERROR: {c['word']} — {c['error']}")
    usable = [c for c in cases if "error" not in c]
    print(f"Loaded {len(usable)}/{len(cases)} cases")

    all_results = {}
    for variant in [v.strip() for v in args.variants.split(",") if v.strip()]:
        print(f"Variant {variant} (Jev, per-word batches)...", flush=True)
        rows = run_variant(usable, variant)
        all_results[variant] = {"score": score(rows), "rows": rows}
        s = all_results[variant]["score"]
        print(f"  {variant}: exact {s['exact_band']}/{s['n']}  false_accept={s['false_accepts']}  false_skip={s['false_skips']}")

    Path(args.out).write_text(json.dumps(all_results, ensure_ascii=False, indent=2, default=str))
    print(f"\nWrote {args.out}")

    # compact comparison table
    print("\nword | rule (short) | kind | expected | " + " | ".join(all_results))
    by_key = {}
    for variant, blob in all_results.items():
        for r in blob["rows"]:
            by_key.setdefault((r["word"], r["rule_name"], r["kind"]), {})[variant] = (
                f"{r['predicted'][:4]} {'' if r['probability'] is None else round(r['probability'], 2)}"
            )
    for (word, rule, kind), variants in by_key.items():
        exp = next(c["expected"] for c in usable if c["word"] == word and c["rule_name"] == rule and c["kind"] == kind)
        cells = " | ".join(variants.get(v, "-") for v in all_results)
        print(f"{word} | {rule[:38]} | {kind[:18]} | {exp} | {cells}")


if __name__ == "__main__":
    main()
