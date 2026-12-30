"""Backfill `sentences.skeleton_hash` for historical rows.

Prospective-only enforcement (see the skeleton-hash handoff): existing
sentences are annotated with their skeleton hash, never rewritten or
deleted. A sentence's target segments come from the stored links —
`ExerciseTableCellBlank.sentence_segment_id` union
`ExerciseItem.target_segment_id` — because the segments table has no
`is_target` column. Rows with no target markers get the normalized
whole-template hash (the same fallback `persist_sentence` computes),
which will not collide with target-stripped skeletons.

Dry-run by default; pass --apply to write. --force recomputes rows that
already carry a hash. Batches commit per batch under --apply. After
--apply every sentence row must carry a non-null hash; the report
asserts `count(skeleton_hash IS NULL) == 0`.

Standalone scripts must register all SQLAlchemy models before any
flush (see WORD_PIPELINE_AGENT_INSTRUCTION.md s2.3).
"""

import argparse
import importlib
import pkgutil
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import models as _models_pkg  # noqa: E402,F401

for _m in pkgutil.iter_modules(_models_pkg.__path__):  # register all tables
    importlib.import_module(f"models.{_m.name}")

from sqlalchemy import func  # noqa: E402

from database import SessionLocal  # noqa: E402
from models.exercise_items import ExerciseItem  # noqa: E402
from models.exercise_table_cell_blanks import ExerciseTableCellBlank  # noqa: E402
from models.sentence_segments import SentenceSegment  # noqa: E402
from models.sentences import Sentence  # noqa: E402
from services.sentence_persistence import (  # noqa: E402
    skeleton_hash_for_segments,
    skeleton_text_for_segments,
)


def _target_segment_ids_for_batch(db, seg_ids):
    """Bulk: {sentence_segment_id} for every target-marked segment in
    the batch (blanks union item targets), in two queries."""
    targets = set()
    if not seg_ids:
        return targets
    for (sid,) in db.query(ExerciseTableCellBlank.sentence_segment_id).filter(
        ExerciseTableCellBlank.sentence_segment_id.in_(seg_ids)
    ).all():
        targets.add(sid)
    for (sid,) in db.query(ExerciseItem.target_segment_id).filter(
        ExerciseItem.target_segment_id.in_(seg_ids)
    ).all():
        if sid is not None:
            targets.add(sid)
    return targets


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--force", action="store_true", help="recompute already-hashed rows too")
    ap.add_argument("--batch-size", type=int, default=500, help="rows per batch/commit")
    args = ap.parse_args()
    if args.batch_size < 1:
        ap.error("--batch-size must be >= 1")

    db = SessionLocal()
    total = 0
    already_hashed = 0
    with_markers = 0
    fallback = 0
    updated = 0
    skeleton_counts: Counter = Counter()
    skeleton_text_by_hash: dict = {}

    last_id = None
    while True:
        query = db.query(Sentence).order_by(Sentence.id)
        if last_id is not None:
            query = query.filter(Sentence.id > last_id)
        batch = query.limit(args.batch_size).all()
        if not batch:
            break
        last_id = batch[-1].id
        touched = False
        sentence_ids = [s.id for s in batch]
        seg_rows = (
            db.query(SentenceSegment)
            .filter(SentenceSegment.sentence_id.in_(sentence_ids))
            .order_by(SentenceSegment.sentence_id, SentenceSegment.position)
            .all()
        )
        segs_by_sentence: dict = {}
        for seg in seg_rows:
            segs_by_sentence.setdefault(seg.sentence_id, []).append(seg)
        batch_target_ids = _target_segment_ids_for_batch(
            db, [s.id for s in seg_rows]
        )
        for sentence in batch:
            total += 1
            rows_for_sentence = segs_by_sentence.get(sentence.id, [])
            target_ids = {
                s.id for s in rows_for_sentence if s.id in batch_target_ids
            }
            seg_dicts = [
                {"text": s.text, "is_target": s.id in target_ids}
                for s in rows_for_sentence
            ]
            computed_hash = skeleton_hash_for_segments(seg_dicts)
            computed_text = skeleton_text_for_segments(seg_dicts)
            skeleton_counts[computed_hash] += 1
            skeleton_text_by_hash.setdefault(computed_hash, computed_text)

            if sentence.skeleton_hash is not None and not args.force:
                already_hashed += 1
                continue
            if target_ids:
                with_markers += 1
            else:
                fallback += 1
            if args.apply:
                sentence.skeleton_hash = computed_hash
                touched = True
                updated += 1
        print(f"  ...processed {total} sentences", flush=True)
        if args.apply and touched:
            db.commit()
        elif not args.apply:
            # End the read transaction per batch so a long dry-run does
            # not hold one snapshot for the whole table.
            db.rollback()

    remaining_nulls = db.query(func.count(Sentence.id)).filter(
        Sentence.skeleton_hash.is_(None)
    ).scalar()
    print(f"{'APPLIED' if args.apply else 'DRY-RUN'} sentence skeleton backfill")
    print(f"  total sentences: {total}")
    print(f"  already hashed (skipped): {already_hashed}")
    print(f"  with target markers: {with_markers}")
    print(f"  fallback (no target markers): {fallback}")
    if args.apply:
        print(f"  updated: {updated}")
    print(f"  skeleton_hash IS NULL: {remaining_nulls}")
    print("  top 10 skeletons:")
    for h, count in skeleton_counts.most_common(10):
        print(f"    {count:>6}  {skeleton_text_by_hash.get(h, '')!r}  ({h})")
    db.close()
    if args.apply and remaining_nulls != 0:
        print("ERROR: skeleton_hash IS NULL count must be 0 after --apply", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
