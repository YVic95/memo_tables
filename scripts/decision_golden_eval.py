"""Run the golden set through the saved decision chain and score it.

Usage (from memo_tables/):
    uv run python scripts/decision_golden_eval.py [--limit N] [--seed 7]
        [--family classification|suitability] [--mode chain|escalate]
        [--out FILE]

Scoring mirrors the plan bands: accept >=0.9, review 0.5-0.9 (or a close
top-2 margin for classification), skip <0.5. The dangerous error is a
false accept (expected skip, predicted accept) — those are listed
separately. --mode escalate uses decide_with_escalation() (slower, uses
the generative judge on ambiguous cases); default is the plain chain.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from graphs.llm import DecisionError, decide, decide_with_escalation  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data" / "decision_golden_set.json"
CATEGORY_GLOSS = {
    "noun": "a person, place or thing", "verb": "an action/state (incl. infinitives)",
    "adjective": "describes a noun", "adverb": "describes a verb/adjective/clause",
    "article": "el/la/los/las/un/una type article", "preposition": "links words (de/en/a/con...)",
    "pronoun": "stands in for a noun", "conjunction": "joins clauses (y/o/pero...)",
    "determiner": "this/that/my type determiner before a noun",
    "numeral": "a number word", "particle": "discourse/function particle",
    "proper_noun": "a person's or place's name", "composite": "fused contraction (del/al)",
}


def band_of(probability):
    if probability is None:
        return "review"
    if probability >= 0.9:
        return "accept"
    if probability >= 0.5:
        return "review"
    return "skip"


def classify_questions(case):
    return {
        f"is_{cat}": {
            "type": "noul",
            "instructions": f"Is the Spanish word '{case['word']}' used as a {cat} ({CATEGORY_GLOSS[cat]}) here?",
            "criteria": {"true": f"'{case['word']}' is a {cat} in this context.",
                         "false": f"'{case['word']}' is not a {cat} in this context."},
        }
        for cat in case["candidates"]
    }


def score_classification(case, answers):
    probs = {cat: answers[f"is_{cat}"]["probability"] for cat in case["candidates"]
             if answers.get(f"is_{cat}") and answers[f"is_{cat}"]["probability"] is not None}
    if not probs:
        return "review", None, {}
    ranked = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
    top_cat, top_p = ranked[0]
    margin = top_p - ranked[1][1] if len(ranked) > 1 else 1.0
    predicted = "accept" if top_p >= 0.9 and margin >= 0.2 else "review"
    return predicted, top_cat, probs


def suitability_questions(case):
    b = case["blueprint"]
    return {
        "suitable": {
            "type": "noul",
            "instructions": f"Is this exercise suitable for this word right now? Exercise: {b['label']}. "
                            f"Purpose: {b['rationale']}",
            "criteria": {
                "true": "The word's properties satisfy this blueprint's requirements; the exercise can be built correctly now.",
                "false": "The word does not fit this blueprint (wrong paradigm class, no such forms, missing prerequisites, or light-class words which never get exercises).",
            },
        }
    }


def score_suitability(case, answers):
    ans = answers.get("suitable") or {}
    return band_of(ans.get("probability")), ans.get("probability")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="stratified random subset size (seeded)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--family", choices=["classification", "suitability"])
    parser.add_argument("--mode", choices=["chain", "escalate"], default="chain")
    parser.add_argument("--out", default="decision_golden_results.jsonl")
    args = parser.parse_args()

    cases = json.loads(DATA.read_text(encoding="utf-8"))["cases"]
    if args.family:
        cases = [c for c in cases if c["family"] == args.family]
    if args.limit and args.limit < len(cases):
        picked = set(random.Random(args.seed).sample(range(len(cases)), args.limit))
        cases = [c for i, c in enumerate(cases) if i in picked]

    run = decide_with_escalation if args.mode == "escalate" else decide
    stats = {"n": 0, "correct": 0, "false_accept": [], "errors": 0, "seconds": 0.0, "cost": 0.0}
    with Path(args.out).open("a", encoding="utf-8") as fh:
        for case in cases:
            started = time.time()
            if case["family"] == "classification":
                state = {"word": case["word"], "language": "es", "context_sentence": case["context"]}
                questions = classify_questions(case)
            else:
                state = {"word": case["word"], "category": case["word_category"],
                         "properties": case["properties"], "blueprint": case["blueprint"]}
                questions = suitability_questions(case)
            try:
                result = run(state, questions)
                answers = result["answers"]
                stats["cost"] += float((result.get("usage") or {}).get("cost") or 0)
                if case["family"] == "classification":
                    predicted, top, detail = score_classification(case, answers)
                else:
                    predicted, detail = score_suitability(case, answers)
                    top = None
                correct = predicted == case["expected_band"]
                if case["family"] == "classification" and predicted == "accept":
                    correct = correct and top in case["acceptable_categories"]
                record = {"id": case["id"], "family": case["family"], "expected": case["expected_band"],
                          "predicted": predicted, "correct": correct, "top": top,
                          "detail": detail, "seconds": round(time.time() - started, 2),
                          "model": result.get("requested_model") or result.get("primary_model")}
            except DecisionError as exc:
                stats["errors"] += 1
                predicted, correct = "error", False
                record = {"id": case["id"], "family": case["family"], "expected": case["expected_band"],
                          "predicted": "error", "correct": False, "error": str(exc), "status": exc.status}
            stats["n"] += 1
            stats["seconds"] += time.time() - started
            stats["correct"] += int(correct)
            if predicted == "accept" and case["expected_band"] == "skip":
                stats["false_accept"].append(case["id"])
                print(f"FALSE ACCEPT {case['id']}: {case['label_reason']}", flush=True)
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"[{case['id']}] expected={case['expected_band']} predicted={predicted} "
                  f"{'OK' if correct else 'X'}", flush=True)

    acc = round(100.0 * stats["correct"] / stats["n"], 1) if stats["n"] else 0.0
    print(f"\n{stats['correct']}/{stats['n']} correct ({acc}%) | false accepts: {len(stats['false_accept'])} "
          f"{stats['false_accept']} | errors: {stats['errors']} | {stats['seconds']:.1f}s | cost ${stats['cost']:.5f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
