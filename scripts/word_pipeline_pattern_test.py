"""Spanish-only whole-pipeline pattern test (UI-2 run path, Jev-only decider).

This experiment uses es→en examples and is not a cross-language calibration set.

For each case word: the REAL run_word_ingestion_events pipeline
(lookup -> classify -> pattern derive -> chunked suitability) with
- lemmatizer identity (case words are lemmas),
- decider = Jev only via graphs.llm.decide (tier-1 behaviour isolated;
  no tier-2/3 escalation, no decision logging),
- pattern derivation = the real generative extractor (default).

Assertions per case:
- classification primary slug == expected category,
- derived pattern label/facts mention the expected pattern tokens,
- no ACCEPT (>=0.9) on pattern-specific skip rules for this word,
- at least one ACCEPT on a core rule (the word's own pattern lesson),
  unless the case declares core_accept=False (defective verbs).

Usage:
  uv run python scripts/word_pipeline_pattern_test.py [--words hablar,poder] [--out FILE]
Writes JSON (default word_pipeline_pattern_test_results.json). Slow by
design: suitability is ~80 sequential Jev calls per verb.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import SessionLocal  # noqa: E402
from graphs.llm import decide  # noqa: E402
from services.word_ingestion_run import run_word_ingestion_events  # noqa: E402

JEV = "typesafe/jev-1.16"

# Pattern-specific rule-name fragments a regular/own-pattern word must
# never accept on (verbs). Applied per case via skip_keywords too.
VERB_PATTERN_SKIP = [
    "stem-changing", "irregular yo", "highly irregular", "completely irregular",
    "irregular stems", "spelling changes", "double present", "yo-based",
    "irregular affirmative tu", "irregular and stem-changing",
    "ser, estar and ir", "irregular pretérito", "irregular gerundio",
    "irregular past participles", "reflexive",
]

CASES = [
    # word, category, pattern_tokens (any in pattern label/facts), core_accept_keywords, skip_keywords, core_required
    ("hablar", "verb", ["regular"], ["Regular present tense endings"], VERB_PATTERN_SKIP, True),
    ("comer", "verb", ["regular"], ["Regular present tense endings"], VERB_PATTERN_SKIP, True),
    ("pensar", "verb", ["e->ie", "e_to_ie", "stem"], ["E to IE"], ["O to UE", "E to I stem", "Irregular yo", "Highly irregular", "Completely irregular", "Patterned irregular", "Irregular stems with special", "double present", "reflexive"], True),
    ("poder", "verb", ["o->ue", "o_to_ue", "stem"], ["O to UE"], ["E to IE", "E to I stem", "Irregular yo", "Highly irregular", "Completely irregular", "Patterned irregular", "double present", "reflexive"], True),
    ("pedir", "verb", ["e->i", "e_to_i", "stem"], ["E to I"], ["O to UE", "E to IE", "Irregular yo", "Highly irregular", "Completely irregular", "Patterned irregular", "double present", "reflexive"], True),
    ("salir", "verb", ["irregular yo", "yogo", "-go", "salgo"], ["Irregular yo"], ["O to UE", "E to IE", "E to I stem", "Highly irregular verbs", "Completely irregular", "double present", "stem-changing reflexive", "Stem-changing verbs in the present subjunctive"], True),
    ("tener", "verb", ["irregular", "tengo"], ["Irregular yo", "E to IE"], ["O to UE", "E to I stem", "Highly irregular verbs", "Completely irregular", "reflexive"], True),
    ("ser", "verb", ["suppletive", "irregular"], ["Highly irregular verbs ser"], [], True),
    ("llover", "verb", ["defective", "third-person", "weather"], ["Regular present tense endings"], [], False),
    ("mesa", "noun", ["feminine", "regular"], ["Masculine and Feminine Gender"], ["Gender Exceptions"], True),
    ("problema", "noun", ["masculine", "exception"], ["Gender Exceptions"], [], True),
    ("flor", "noun", ["-es", "plural"], ["Formation of Noun Plurals"], ["Gender Exceptions"], True),
    ("grande", "adjective", ["invariable", "apocope", "gran"], ["Number agreement of adjectives"], [], True),
    ("feliz", "adjective", ["invariable"], ["Number agreement of adjectives"], ["Gender agreement of adjectives"], True),
    ("claramente", "adverb", ["-mente", "derived"], ["Formation of -mente"], ["Irregular adverbs"], True),
    ("bien", "adverb", ["irregular", "suppletive"], ["Irregular adverbs"], ["Formation of -mente"], True),
    ("hoy", "adverb", ["time", "invariable"], ["Adverbs of time"], ["Formation of -mente"], True),
]


def jev_only(state, questions):
    return decide(state, questions, models=[JEV], rounds=2)


def run_case(db, es_id, en_id, case):
    word, cat, pattern_tokens, core_keywords, skip_keywords, core_required = case
    started = time.time()
    done = None
    batches = 0
    for event_name, data in run_word_ingestion_events(
        db,
        {
            "text": word,
            "language_id": es_id,
            "native_language_id": en_id,
            "use_generative_lemmatizer": False,
        },
        lemmatize=lambda text: text,
        decider=jev_only,
        log_decisions=False,
    ):
        if event_name == "suitability_batch":
            batches += 1
        elif event_name == "done":
            done = data
        elif event_name == "error":
            return {"word": word, "error": data.get("message"), "stage": data.get("stage")}
    if done is None:
        return {"word": word, "error": "no done event"}

    classification = done.get("classification") or {}
    pattern = done.get("word_pattern") or {}
    suitability = done.get("suitability") or {}
    candidates = suitability.get("candidates") or []

    def matches(rule_name, keywords):
        low = (rule_name or "").lower()
        return any(k.lower() in low for k in keywords)

    dangerous_accepts = [
        c for c in candidates
        if c["band"] == "accept" and matches(c["rule_name"], skip_keywords)
    ]
    pattern_reviews = [
        c for c in candidates
        if c["band"] == "review" and matches(c["rule_name"], skip_keywords)
    ]
    core_accepts = [
        c for c in candidates
        if c["band"] == "accept" and matches(c["rule_name"], core_keywords)
    ]
    pattern_blob = f"{pattern.get('pattern','')} {pattern.get('facts','')}".lower()
    checks = {
        "route_full": done.get("route") == "full",
        "classification_primary": classification.get("primary_slug") == cat,
        "pattern_tokens_present": any(t.lower() in pattern_blob for t in pattern_tokens),
        "no_pattern_accepts": len(dangerous_accepts) == 0,
        "core_accept_present": bool(core_accepts) if core_required else True,
    }
    return {
        "word": word,
        "category": cat,
        "passed": all(checks.values()),
        "checks": checks,
        "classification_primary": classification.get("primary_slug"),
        "classification_top_probability": classification.get("top_probability"),
        "word_pattern": pattern,
        "counts": suitability.get("counts"),
        "candidates_total": len(candidates),
        "batches_streamed": batches,
        "dangerous_accepts": [
            {"rule": c["rule_name"], "kind": c["kind"], "probability": c["probability"]}
            for c in dangerous_accepts
        ],
        "pattern_reviews": [
            {"rule": c["rule_name"], "kind": c["kind"], "probability": c["probability"]}
            for c in pattern_reviews
        ],
        "core_accepts": [
            {"rule": c["rule_name"], "kind": c["kind"], "probability": c["probability"]}
            for c in core_accepts[:5]
        ],
        "elapsed_s": round(time.time() - started, 1),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--words", default=None, help="comma-separated subset")
    parser.add_argument("--out", default="word_pipeline_pattern_test_results.json")
    args = parser.parse_args()

    cases = CASES
    if args.words:
        wanted = {w.strip() for w in args.words.split(",")}
        cases = [c for c in CASES if c[0] in wanted]

    db = SessionLocal()
    try:
        from sqlalchemy import text

        es_id = db.execute(text("SELECT id FROM languages WHERE code='es'")).fetchone()[0]
        en_id = db.execute(text("SELECT id FROM languages WHERE code='en'")).fetchone()[0]
        results = []
        for case in cases:
            print(f"[{time.strftime('%H:%M:%S')}] {case[0]} ({case[1]}) ...", flush=True)
            try:
                result = run_case(db, es_id, en_id, case)
            except Exception as exc:  # keep going: one word must not kill the sweep
                result = {"word": case[0], "error": f"{type(exc).__name__}: {exc}"}
                db.rollback()
            results.append(result)
            status = "PASS" if result.get("passed") else "FAIL"
            print(f"  -> {status} {result.get('error') or result.get('checks')} "
                  f"counts={result.get('counts')} batches={result.get('batches_streamed')}", flush=True)
    finally:
        db.close()

    passed = sum(1 for r in results if r.get("passed"))
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    print(f"\n{passed}/{len(results)} passed. Wrote {args.out}")


if __name__ == "__main__":
    main()
