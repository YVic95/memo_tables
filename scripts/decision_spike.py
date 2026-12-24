"""Phase 1 known-answer spike for the OpenRouter Decisions API (plan §11.1).

Runs a small set of questions whose answers are already known through the
real saved decision model and records, per case, the normalized answers,
latency, attempts and raw response. This is what decides decider-vs-generative
fallback and the criteria/state shape the word-ingestion pipeline will use.

Usage (from memo_tables/):
    uv run python scripts/decision_spike.py [--cases casa_noul,...] [--out FILE]

The saved free decider rate-limits bursts (HTTP 429, no Retry-After), so
calls go through graphs.llm.decide() pacing/backoff — expect several minutes
for the full set. Output defaults to decision_spike_results.jsonl.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from graphs.llm import DecisionError, decide  # noqa: E402

CATEGORIES = ("noun", "verb", "adjective", "adverb")


def _category_noul_questions(word: str) -> dict:
    return {
        f"is_{cat}": {
            "type": "noul",
            "instructions": f"Is the Spanish word '{word}' used as a {cat} here?",
            "criteria": {
                "true": f"'{word}' is a {cat} in this context.",
                "false": f"'{word}' is not a {cat} in this context.",
            },
        }
        for cat in CATEGORIES
    }


CASES = [
    {
        "id": "casa_noul",
        "expected": "is_noun high (>=0.9); is_verb/is_adjective low",
        "state": {"word": "casa", "language": "es", "gloss_hint": "house"},
        "questions": _category_noul_questions("casa"),
    },
    {
        "id": "hablar_choice",
        "expected": "choice == verb (also tests whether this model serves 'choice' at all)",
        "state": {"word": "hablar", "language": "es", "gloss_hint": "to speak"},
        "questions": {
            "category": {
                "type": "choice",
                "instructions": "What part of speech is this Spanish word?",
                "criteria": {
                    "noun": "a person, place or thing",
                    "verb": "an action or state, e.g. an infinitive",
                    "adjective": "describes a noun",
                    "adverb": "describes a verb, adjective or clause",
                },
            }
        },
    },
    {
        "id": "mismo_noul",
        "expected": "is_adjective top",
        "state": {"word": "mismo", "language": "es", "gloss_hint": "same"},
        "questions": _category_noul_questions("mismo"),
    },
    {
        "id": "banco_context",
        "expected": "is_noun top (context: bench sense)",
        "state": {
            "word": "banco", "language": "es",
            "context_sentence": "Me senté en el banco.",
        },
        "questions": _category_noul_questions("banco"),
    },
    {
        "id": "este_pronoun_context",
        "expected": "is_pronoun > is_determiner ('quiero este' = I want this one)",
        "state": {
            "word": "este", "language": "es",
            "context_sentence": "Quiero este.",
        },
        "questions": {
            "is_pronoun": {
                "type": "noul",
                "instructions": "Is 'este' used as a pronoun here (standing in for a noun)?",
                "criteria": {
                    "true": "'este' replaces a noun and means 'this one'.",
                    "false": "'este' modifies a following noun.",
                },
            },
            "is_determiner": {
                "type": "noul",
                "instructions": "Is 'este' used as a determiner here (before a noun)?",
                "criteria": {
                    "true": "'este' comes directly before a noun it modifies.",
                    "false": "No noun follows 'este' here.",
                },
            },
        },
    },
    {
        "id": "mucho_adverb_context",
        "expected": "is_adverb > is_adjective ('come mucho' = eats a lot)",
        "state": {
            "word": "mucho", "language": "es",
            "context_sentence": "Come mucho.",
        },
        "questions": {
            "is_adverb": {
                "type": "noul",
                "instructions": "Is 'mucho' used as an adverb here (modifying the verb)?",
                "criteria": {
                    "true": "'mucho' modifies the verb and means 'a lot'.",
                    "false": "'mucho' does not modify a verb here.",
                },
            },
            "is_adjective": {
                "type": "noul",
                "instructions": "Is 'mucho' used as an adjective here (modifying a noun)?",
                "criteria": {
                    "true": "'mucho' directly modifies a noun.",
                    "false": "No noun is modified by 'mucho' here.",
                },
            },
        },
    },
    {
        "id": "language_check_english_word",
        "expected": "is_in_target_language low (word is English, target is Spanish)",
        "state": {"word": "house", "target_language": "es", "native_language": "en"},
        "questions": {
            "is_in_target_language": {
                "type": "noul",
                "instructions": "Is this word a word of the target language (Spanish) rather than the native language (English)?",
                "criteria": {
                    "true": "The word belongs to Spanish vocabulary.",
                    "false": "The word belongs to English, not Spanish.",
                },
            }
        },
    },
    {
        "id": "suitability_hablar_regular_vs_stemchanging",
        "expected": "regular_present_table high; stem_changing_table low (hablar is regular -ar)",
        "state": {
            "word": "hablar", "category": "verb", "language_pair": "es-en",
            "properties": "regular -ar verb; no stem change; translation not yet stored; no forms yet",
            "blueprints": "conjugation table exercises for regular vs stem-changing verbs",
        },
        "questions": {
            "regular_present_table_suitable": {
                "type": "noul",
                "instructions": "Is a present-tense conjugation table exercise for regular -ar verbs suitable for this word?",
                "criteria": {
                    "true": "The verb follows the regular -ar pattern, so the table teaches its real paradigm.",
                    "false": "The verb does not follow the regular -ar pattern.",
                },
            },
            "stem_changing_table_suitable": {
                "type": "noul",
                "instructions": "Is a stem-changing (e>ie) present-tense table exercise suitable for this word?",
                "criteria": {
                    "true": "The verb undergoes an e>ie stem change.",
                    "false": "The verb has no stem change, so this table would teach a wrong pattern.",
                },
            },
        },
    },
    {
        "id": "suitability_llover_weather_verb",
        "expected": "table_suitable low (weather verbs have no full paradigm — defective)",
        "state": {
            "word": "llover", "category": "verb", "language_pair": "es-en",
            "properties": "weather verb meaning 'to rain'; used only in 3rd person",
        },
        "questions": {
            "table_suitable": {
                "type": "noul",
                "instructions": "Is a full conjugation table exercise suitable for this word?",
                "criteria": {
                    "true": "A complete paradigm exists in real usage, so every table cell has a real value.",
                    "false": "Only a fragment of a paradigm exists (defective verb), so most cells would be empty or invented.",
                },
            }
        },
    },
    {
        "id": "suitability_mesa_without_translation",
        "expected": "translation_match_suitable low right now (no translation stored yet)",
        "state": {
            "word": "mesa", "category": "noun", "language_pair": "es-en",
            "properties": "translation into English not yet stored; all paradigm forms producible",
        },
        "questions": {
            "translation_match_suitable": {
                "type": "noul",
                "instructions": "Is a translation-match exercise suitable for this word right now?",
                "criteria": {
                    "true": "A translation is available and distinct, so pairs can be built now.",
                    "false": "No translation is stored yet, so the exercise cannot be built before translation infrastructure runs.",
                },
            }
        },
    },
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", help="comma-separated case ids (default: all)")
    parser.add_argument("--out", default="decision_spike_results.jsonl")
    args = parser.parse_args()

    selected = CASES
    if args.cases:
        wanted = set(args.cases.split(","))
        selected = [c for c in CASES if c["id"] in wanted]
        unknown = wanted - {c["id"] for c in selected}
        if unknown:
            parser.error(f"unknown case ids: {sorted(unknown)}")

    out_path = Path(args.out)
    failures = 0
    with out_path.open("a", encoding="utf-8") as fh:
        for case in selected:
            print(f"[{case['id']}] expected: {case['expected']}", flush=True)
            try:
                result = decide(case["state"], case["questions"])
                record = {
                    "case": case["id"],
                    "expected": case["expected"],
                    "model": result["model"],
                    "requested_model": result.get("requested_model"),
                    "model_attempts": result.get("model_attempts", []),
                    "latency_s": result["latency_s"],
                    "attempts": result["attempts"],
                    "usage": result["usage"],
                    "answers": {
                        key: {k: v for k, v in ans.items() if k != "raw"}
                        for key, ans in result["answers"].items()
                    },
                    "raw": result["raw"],
                }
                summary = ", ".join(
                    f"{key}={ans['probability'] if ans['probability'] is not None else ans['type']}"
                    for key, ans in result["answers"].items()
                )
                print(f"  -> {summary} (attempts={result['attempts']}, {result['latency_s']}s)", flush=True)
            except DecisionError as exc:
                failures += 1
                record = {
                    "case": case["id"],
                    "expected": case["expected"],
                    "error": str(exc),
                    "status": exc.status,
                    "body": exc.body,
                }
                print(f"  -> ERROR status={exc.status}: {exc}", flush=True)
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
    print(f"\nWrote {len(selected)} record(s) to {out_path} ({failures} failure(s))")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
