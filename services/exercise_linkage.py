"""Shared word -> exercise linkage definition.

Single source of truth for "which exercises are linked to a word": used by
the exercise writer (list/detail/approve for one word) and by
`eligible_generation_words` (draft/approved counts for all picker words,
batched — 5 queries total, not per word).

Linkage paths (in order):
1. table-family via column axis (`ExerciseAxis.side == "column"`)
2. item-family via `ExercisePair.base_word_id`
3. item-family via `ExerciseItem.prompt_base_word_id`
4. item-family via target segment's base word
5. item-family via any segment of the item's prompt/correct sentence
   (frame words count)
"""

from sqlalchemy.orm import Session

from models.exercise_axes import ExerciseAxis
from models.exercise_items import ExerciseItem
from models.exercise_pairs import ExercisePair
from models.exercises import Exercise
from models.sentence_segments import SentenceSegment


def _linked_pairs(db: Session, word_ids: list) -> list[tuple]:
    """(word_id, exercise_id) pairs over all paths, in path order.

    Duplicates expected (path 5 joins segments; a word can be both target
    and frame segment of one sentence) — callers de-duplicate per word.
    """
    ids = list(word_ids)
    if not ids:
        return []
    pairs: list[tuple] = []
    pairs.extend(
        (wid, eid)
        for wid, eid in db.query(ExerciseAxis.base_word_id, ExerciseAxis.exercise_id)
        .filter(ExerciseAxis.side == "column", ExerciseAxis.base_word_id.in_(ids))
        .all()
    )
    pairs.extend(
        (wid, eid)
        for wid, eid in db.query(ExercisePair.base_word_id, ExercisePair.exercise_id)
        .filter(ExercisePair.base_word_id.in_(ids))
        .all()
    )
    pairs.extend(
        (wid, eid)
        for wid, eid in db.query(
            ExerciseItem.prompt_base_word_id, ExerciseItem.exercise_id
        )
        .filter(ExerciseItem.prompt_base_word_id.in_(ids))
        .all()
    )
    pairs.extend(
        (wid, eid)
        for wid, eid in db.query(SentenceSegment.base_word_id, ExerciseItem.exercise_id)
        .join(SentenceSegment, ExerciseItem.target_segment_id == SentenceSegment.id)
        .filter(SentenceSegment.base_word_id.in_(ids))
        .all()
    )
    pairs.extend(
        (wid, eid)
        for wid, eid in db.query(SentenceSegment.base_word_id, ExerciseItem.exercise_id)
        .join(
            SentenceSegment,
            (ExerciseItem.prompt_sentence_id == SentenceSegment.sentence_id)
            | (ExerciseItem.correct_sentence_id == SentenceSegment.sentence_id),
        )
        .filter(SentenceSegment.base_word_id.in_(ids))
        .all()
    )
    return pairs


def linked_exercise_ids_by_word(db: Session, word_ids) -> dict:
    """word_id -> de-duplicated linked exercise ids (path order preserved)."""
    ids = list(dict.fromkeys(word_ids))
    result: dict = {wid: [] for wid in ids}
    seen: dict = {wid: set() for wid in ids}
    if not ids:
        return result
    for wid, eid in _linked_pairs(db, ids):
        if eid not in seen[wid]:
            seen[wid].add(eid)
            result[wid].append(eid)
    return result


def linked_exercise_ids(db: Session, word_id) -> list:
    """All exercises linked to one word (see module docstring for paths)."""
    return linked_exercise_ids_by_word(db, [word_id])[word_id]


def exercise_status_counts_by_word(db: Session, word_ids) -> dict:
    """word_id -> {status: count} over linked exercises, batched.

    One linkage sweep (5 queries) + one status query for all words.
    Words with no linked exercises map to {}.
    """
    by_word = linked_exercise_ids_by_word(db, word_ids)
    all_ids = list({eid for eids in by_word.values() for eid in eids})
    status_by_id: dict = {}
    if all_ids:
        status_by_id = {
            eid: status
            for eid, status in db.query(Exercise.id, Exercise.status)
            .filter(Exercise.id.in_(all_ids))
            .all()
        }
    counts: dict = {}
    for wid, eids in by_word.items():
        per_status: dict = {}
        for eid in eids:
            status = status_by_id.get(eid)
            if status is not None:
                per_status[status] = per_status.get(status, 0) + 1
        counts[wid] = per_status
    return counts
