"""Recompute guide resume markers from the DB (print-only).

Pieces-done (canonical definition, WORD_PIPELINE_AGENT_INSTRUCTION.md
"Noun batches at scale" item 7 and the definition of done in §10): the
DB row for the lemma has a translation, rule assignments and forms (or
translation-only completion for rule-less light categories), AND at
least one approved exercise. Open tasks are ignored (almost every
processed word still carries a `partial` task). The marker is the
first not-pieces-done lemma in TSV rank order; lemmas past the marker
that are not pieces-done are ahead-of-marker skips to note in the
guide cell / session log.

Reads the split TSVs from the workspace root (parent of this repo) and
prints, per file, the marker, pieces-done count, and a proposed guide
table row. Writes nothing: paste the row into ES_FREQUENCY_FILES_GUIDE.md
after reviewing the ahead-of-marker skips with DB state.

Usage: uv run python3 scripts/recompute_resume_markers.py [nouns|verbs|adjectives|adverbs ...]
Default: all four split files.
"""

import argparse
import csv
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = REPO_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from database import SessionLocal  # noqa: E402
import models.video_scenario_steps  # noqa: E402,F401  (FK target registration)
import models.word_categories  # noqa: E402,F401
from models.base_words import BaseWord  # noqa: E402
from models.exercises import Exercise  # noqa: E402
from models.language import Language  # noqa: E402
from services.exercise_linkage import linked_exercise_ids  # noqa: E402
from services.word_lookup import assess_word_state  # noqa: E402

FILES = {
    "nouns": "es-frequency-2026-nouns.tsv",
    "verbs": "es-frequency-2026-verbs.tsv",
    "adjectives": "es-frequency-2026-adjectives.tsv",
    "adverbs": "es-frequency-2026-adverbs.tsv",
}


def pieces_done(db, words_by_text, lemma):
    for word in words_by_text.get(lemma, []):
        state = assess_word_state(db, word)
        if not (
            state.has_translation
            and not state.missing
            and state.assignment_count > 0
            and state.form_count > 0
        ):
            continue
        linked = linked_exercise_ids(db, word.id)
        if linked and (
            db.query(Exercise.id)
            .filter(Exercise.id.in_(linked), Exercise.status == "approved")
            .first()
            is not None
        ):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="split files to recompute (default: all)")
    args = parser.parse_args()
    keys = args.keys or list(FILES)
    with SessionLocal() as db:
        es = db.query(Language).filter_by(code="es").one()
        words_by_text = {}
        for word in db.query(BaseWord).filter_by(language_id=es.id).all():
            words_by_text.setdefault(word.text, []).append(word)
        for key in keys:
            filename = FILES[key]
            path = WORKSPACE_ROOT / filename
            if not path.exists():
                print(f"{key}: missing {path}")
                continue
            rows = list(csv.DictReader(path.open(encoding="utf-8"), delimiter="\t"))
            count = 0
            marker = None
            ahead_skips = []
            for row in rows:
                if pieces_done(db, words_by_text, row["lemma"]):
                    count += 1
                elif marker is None:
                    marker = (row["lemma"], row["rank"])
                elif len(ahead_skips) < 8:
                    ahead_skips.append(f"{row['lemma']} ({row['rank']})")
            if marker is None:
                print(f"{key}: all {len(rows)} pieces-done")
                continue
            print(f"{key}: pieces-done={count} marker=`{marker[0]}` ({marker[1]})")
            print(f"  first not-done after marker (first 8; includes simply-unprocessed lemmas): {', '.join(ahead_skips) or 'none'}")
            print(f"  proposed guide row: | `{filename}` | `{marker[0]}` ({marker[1]}) | {count} | <date + session log> |")


if __name__ == "__main__":
    main()
