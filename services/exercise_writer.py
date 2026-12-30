"""Phase 3 slice 2: learner-exercise writer, table-kind pilot (plan §6 Step 7/8).

Deterministic assembly from already-ensured paradigm data (slice 1): one
word x rule x blueprint x linked step -> one draft `table` exercise:
row axes from the rule's GrammarRuleRows (blueprint rows resolved by
(table_no, position) when present, else label+order — §11.8 fallback),
a single column axis for the word, cells from its WordForms.

Idempotency (Step 8.3): content_hash over canonical content incl.
scenario_step_id; an existing (rule, kind, content_hash) row is reused.
Completeness is strict for the pilot: every resolved row must have a form
(cells require a value) — incomplete paradigms raise instead of writing
a holey exercise.
"""

import uuid

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.base_words import BaseWord
from models.exercise_axes import ExerciseAxis
from models.exercise_cell_part_options import ExerciseCellPartOption
from models.exercise_item_options import ExerciseItemOption
from models.exercise_items import ExerciseItem
from models.exercise_pairs import ExercisePair
from models.exercise_table_cell_blanks import ExerciseTableCellBlank
from models.exercise_table_cell_parts import ExerciseTableCellPart
from models.exercise_table_cell_sentences import ExerciseTableCellSentence
from models.exercise_table_cells import ExerciseTableCell
from models.exercises import Exercise
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_rows import GrammarRuleRow
from models.grammar_rules import GrammarRule
from models.language import Language
from models.sentence_segments import SentenceSegment
from models.sentence_wrong_variants import SentenceWrongVariant
from models.sentences import Sentence
from models.word_form_translations import WordFormTranslation
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from models.word_translations import WordTranslation
from services.exercise_content_hash import compute_content_hash
from services.sentence_persistence import (
    persist_sentence,
    skeleton_hash_for_segments,
    skeleton_text_for_segments,
)
from services.language_profiles import get_profile
from services.word_paradigm_ensure import (
    _ensure_multiword_prerequisites,
    _find_aux_rule,
    _rule_is_multiword_construction,
    _stem_word_for,
    cached_decomposition,
    clitic_for_label,
    find_form_by_row_label as _find_form_by_row_label,
    find_own_token_form as _find_own_token_form,
    find_stem_form,
    multiword_part_templates,
    person_key,
)


def _token_word_and_form(db, word, token):
    """(BaseWord, WordForm|None) for a selection token looked up by text."""
    token_word = (
        db.query(BaseWord)
        .filter_by(text=token, language_id=word.language_id)
        .first()
    )
    if token_word is None:
        return None, None
    form = (
        db.query(WordForm)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(
            WordRuleAssignment.base_word_id == token_word.id,
            WordForm.form == token,
        )
        .first()
    )
    return token_word, form


def _resolve_rows(db: Session, rule_id: uuid.UUID, blueprint: dict) -> list[GrammarRuleRow]:
    entries = ((blueprint.get("example") or {}).get("table") or {}).get("rows") or []
    if not entries:
        raise ValueError("blueprint example.table.rows is empty")
    db_rows = (
        db.query(GrammarRuleRow)
        .filter_by(grammar_rule_id=rule_id)
        .order_by(GrammarRuleRow.table_no, GrammarRuleRow.position)
        .all()
    )
    by_key = {(r.table_no, r.position): r for r in db_rows}
    used: set[uuid.UUID] = set()
    resolved: list[GrammarRuleRow] = []
    for index, entry in enumerate(entries):
        row = None
        if isinstance(entry, dict) and entry.get("table_no") is not None and entry.get("position") is not None:
            candidate = by_key.get((entry["table_no"], entry["position"]))
            if candidate is not None and candidate.id not in used:
                row = candidate
        if row is None:
            label = entry.get("label") if isinstance(entry, dict) else None
            row = next(
                (r for r in db_rows if r.label == label and r.id not in used), None
            )
        if row is None and index < len(db_rows) and db_rows[index].id not in used:
            row = db_rows[index]  # label+order legacy fallback (§11.8)
        if row is None:
            raise ValueError(f"blueprint row {index} ({entry!r}) has no GrammarRuleRow")
        used.add(row.id)
        resolved.append(row)
    return resolved
    return None


def _example_row_target_indexes(db, blueprint: dict, rows: list, word: BaseWord, available_row_ids: set) -> list[int]:
    """Row indexes targeting `word` in an example-row blueprint (Gap 4:
    noun plurals — rows are example lexemes, not this word's paradigm
    cells). A row's declared lexeme comes from a slot part's baseWord,
    the baseWords/columns entry a slot's baseWordIndex points at, or a
    row label that is an existing lexeme in the word's language. The
    blueprint is example-row oriented when rows declare at least two
    different lexemes (paradigm blueprints declare the one example
    lexeme on every row). Target rows are those declaring this word;
    when the word is not among the example lexemes (live mesa case:
    rows libro/papel/luz...), they are the rows where this word's form
    actually exists. Returns [] for paradigm blueprints."""
    table = ((blueprint.get("example") or {}).get("table") or {})
    entries = table.get("rows") or []
    cells = table.get("cells") or []
    columns = table.get("columns") or []
    base_words = table.get("baseWords") or []
    word_cf = (word.text or "").casefold()

    def _indexed_label(index) -> str | None:
        if not isinstance(index, int):
            return None
        if 0 <= index < len(base_words) and base_words[index]:
            return str(base_words[index]).casefold()
        if 0 <= index < len(columns):
            entry = columns[index]
            label = entry.get("label") if isinstance(entry, dict) else entry
            return str(label).casefold() if label else None
        return None

    lexeme_cache: dict = {}

    def _is_lexeme(label: str) -> bool:
        folded = label.casefold()
        if folded not in lexeme_cache:
            lexeme_cache[folded] = (
                db.query(BaseWord.id)
                .filter_by(language_id=word.language_id, text=label)
                .first()
                is not None
            )
        return lexeme_cache[folded]

    declared: list[str | None] = []
    for index, row in enumerate(rows):
        lexeme: str | None = None
        if isinstance(cells, list) and index < len(cells) and isinstance(cells[index], list):
            for cell in cells[index]:
                if not isinstance(cell, dict) or lexeme:
                    continue
                for slot in cell.get("slots") or []:
                    if not isinstance(slot, dict):
                        continue
                    lexeme = _indexed_label(slot.get("baseWordIndex"))
                    if lexeme:
                        break
                    for part in slot.get("parts") or []:
                        if isinstance(part, dict) and part.get("baseWord"):
                            lexeme = str(part["baseWord"]).casefold()
                            break
                    if lexeme:
                        break
        if lexeme is None:
            entry = entries[index] if index < len(entries) else None
            entry_label = entry.get("label") if isinstance(entry, dict) else None
            for candidate in (entry_label, row.label):
                if candidate and _is_lexeme(str(candidate)):
                    lexeme = str(candidate).casefold()
                    break
        declared.append(lexeme)

    # Legacy flat-cell blueprints (cells are a flat list keyed by rowId):
    # rows are frame lexemes by construction (live: quantifiers/numbers/
    # demonstratives variantSelection; no paradigm blueprint uses this
    # shape), so entry labels themselves are the declared lexemes even
    # when they are not yet BaseWords in the lexicon.
    if (
        isinstance(cells, list) and cells
        and isinstance(cells[0], dict) and "rowId" in cells[0]
    ):
        flat_declared = [
            str(entries[i].get("label")).casefold()
            if i < len(entries) and isinstance(entries[i], dict) and entries[i].get("label")
            else declared[i]
            for i in range(len(rows))
        ]
        if len({lex for lex in flat_declared if lex}) >= 2:
            declared = flat_declared

    distinct = {lex for lex in declared if lex}
    if len(distinct) < 2:
        return []
    matched = [i for i, lex in enumerate(declared) if lex == word_cf]
    if not matched:
        matched = [i for i, row in enumerate(rows) if row.id in available_row_ids]
    return matched


SENTENCE_TABLE_KINDS = ("sentenceTransformation", "variantSelection")
ITEM_KINDS = (
    "sentenceGapChoice",
    "sentenceGapLetters",
    "correctError",
    "translationChoice",
    "translationSpelling",
    "translationMatch",
)
WRITER_KINDS = ("table", "wordTransformation", *SENTENCE_TABLE_KINDS, *ITEM_KINDS)


def _variation_for(seed_text: str) -> dict:
    """Variation-first parameters (plan §7.4): rotated by seed, never
    conditioned on existing vocabulary."""
    import hashlib

    digest = int(hashlib.sha256(seed_text.encode()).hexdigest(), 16)
    scenarios = [
        "at home in the morning", "at school or work", "in a shop or market",
        "with friends in a park", "during a trip", "in the evening at home",
        "at a cafe", "in a classroom",
    ]
    lengths = ["short (4-6 words)", "medium (6-9 words)", "short (4-6 words)"]
    registers = ["neutral statement", "friendly statement", "neutral statement"]
    return {
        "scenario": scenarios[digest % len(scenarios)],
        "length": lengths[(digest // 7) % len(lengths)],
        "register": registers[(digest // 13) % len(registers)],
    }


def _normalize_generated_segments(raw_segments, expected_targets) -> list[dict]:
    """Validate generator segments against expected target tokens.

    expected_targets: [{part_index, text, base_word_id?, word_form_id?,
    base_word?}] in part order. Returns persist-ready segment dicts with
    is_target/part_index resolved. Raises ValueError on any mismatch."""
    if not isinstance(raw_segments, list) or not raw_segments:
        raise ValueError("generated sentence has no segments")
    segments: list[dict] = []
    for seg in raw_segments:
        if not isinstance(seg, dict):
            raise ValueError("generated segment must be an object")
        text = str(seg.get("text") or "").strip()
        if not text or len(text.split()) != 1:
            raise ValueError(f"generated segment text must be one token: {text!r}")
        segments.append({
            "text": text,
            "base_word": str(seg.get("base_word") or "").strip() or None,
            "category_slug": str(seg.get("category_slug") or "").strip() or None,
            "is_target": bool(seg.get("is_target")),
            "part_index": seg.get("part_index", -1),
        })
    if expected_targets:
        targets = [s for s in segments if s["is_target"]]
        if len(targets) != len(expected_targets):
            raise ValueError(
                f"generated sentence must mark exactly {len(expected_targets)} target "
                f"segment(s), got {len(targets)}"
            )
        ordered = sorted(
            targets,
            key=lambda s: s["part_index"] if isinstance(s["part_index"], int) and s["part_index"] >= 0 else 0,
        )
        for seg, expected in zip(ordered, expected_targets):
            if seg["text"] != expected["text"]:
                raise ValueError(
                    f"generated target segment {seg['text']!r} != required form {expected['text']!r}"
                )
            seg["part_index"] = expected["part_index"]
            if expected.get("base_word_id") is not None:
                seg["base_word_id"] = expected["base_word_id"]
            if expected.get("word_form_id") is not None:
                seg["word_form_id"] = expected["word_form_id"]
            if expected.get("base_word"):
                seg["base_word"] = expected["base_word"]
    return segments


def _cell_slots(table: dict, row_index: int) -> list:
    cells = table.get("cells") if isinstance(table, dict) else None
    if not isinstance(cells, list) or row_index >= len(cells):
        return []
    row_cells = cells[row_index]
    if not isinstance(row_cells, list) or not row_cells or not isinstance(row_cells[0], dict):
        return []
    slots = row_cells[0].get("slots") or []
    return [s for s in slots if isinstance(s, dict)]


def _slot_sentence(slot: dict, table: dict) -> list | None:
    if isinstance(slot.get("sentence"), list):
        return slot["sentence"]
    sentences = table.get("sentences") if isinstance(table, dict) else None
    idx = slot.get("sentenceIndex")
    if isinstance(sentences, list) and isinstance(idx, int) and 0 <= idx < len(sentences):
        shared = sentences[idx]
        return shared if isinstance(shared, list) else None
    return None


def _assert_shared_slot_sentence(slots: list, table: dict) -> None:
    """Combined blueprints share ONE both-blanks sentence per cell
    (ExerciseTableCellSentence is one row per cell). Slots referencing
    distinct frames are unsupported — raise instead of silently writing
    slot 0's sentence for every part."""
    frames = {_slot_sentence(slot, table) is not None and (
        ("inline", repr(slot.get("sentence"))) if isinstance(slot.get("sentence"), list)
        else ("index", slot.get("sentenceIndex"))
    ) for slot in slots}
    frames.discard(False)
    if len(frames) > 1:
        raise ValueError(
            "combined blueprint cell references distinct per-slot sentences; "
            "the writer supports one shared (both-blanks) sentence per cell"
        )


def _preferred_slot_index(blueprint: dict, slots: list) -> int:
    """Slot carrying the blueprint's scalar kind, else slot 0 (whole-form
    combined blueprints repeat the full value per slot under different
    kinds; per-part blueprints share one sentence, so any slot works)."""
    kind = blueprint.get("kind")
    for index, slot in enumerate(slots):
        if slot.get("kind") == kind:
            return index
    return 0


def _blueprint_slot_sentence(blueprint: dict, table: dict, row_index: int, slot_index: int | None = None) -> list | None:
    """Sentence segments for one blueprint row's slot (inline slot
    sentence, else shared table.sentences[sentenceIndex]). Defaults to
    the slot matching the blueprint kind. Raises when combined slots
    reference distinct sentence frames."""
    slots = _cell_slots(table, row_index)
    if not slots:
        return None
    _assert_shared_slot_sentence(slots, table)
    index = slot_index if slot_index is not None else _preferred_slot_index(blueprint, slots)
    if not (0 <= index < len(slots)):
        return None
    return _slot_sentence(slots[index], table)


def _fallback_sentence_segments(blueprint_segments: list, expected_targets: list[dict]) -> list[dict]:
    """Deterministic frame substitution: blueprint sentence segments with
    blank(s) replaced by the target part token(s).

    The blueprint frame may have been authored for a non-composite example
    (2 blanks: auxiliary + participle) while this word's cell has more
    parts (composite pronoun inserted before the auxiliary). Missing
    targets are inserted adjacent to the blanks in part order — before
    the first blank with a greater part_index, or right after the last
    blank — keeping the cell phrase contiguous. A single blank still
    expands to the whole cell at that spot."""
    blanks = [s for s in blueprint_segments if isinstance(s, dict) and s.get("kind") == "blank"]
    if not blanks:
        raise ValueError("blueprint sentence has no blank for the target form")
    expand_single = len(blanks) == 1 and len(expected_targets) > 1
    by_part = {t["part_index"]: t for t in expected_targets}
    blank_part_indexes = [s.get("partIndex", 0) for s in blanks]
    if not expand_single:
        if len(blanks) > len(expected_targets) or len(set(blank_part_indexes)) != len(blank_part_indexes):
            raise ValueError(
                f"blueprint sentence has {len(blanks)} blank(s) for {len(expected_targets)} target part(s)"
            )
        for part_index in blank_part_indexes:
            if part_index not in by_part:
                raise ValueError(f"blueprint blank partIndex {part_index} has no target part")

    def _target_segment(t):
        return {
            "text": t["text"], "base_word": t.get("base_word"),
            "base_word_id": t.get("base_word_id"),
            "word_form_id": t.get("word_form_id"),
            "is_target": True, "part_index": t["part_index"],
            "category_slug": "pronoun" if t.get("role") == "pronoun" else None,
        }

    segments: list[dict] = []
    expanded = False
    emitted: set = set()
    last_blank_pos = max(
        i for i, s in enumerate(blueprint_segments)
        if isinstance(s, dict) and s.get("kind") == "blank"
    )
    for pos, seg in enumerate(blueprint_segments):
        if not isinstance(seg, dict):
            continue
        if seg.get("kind") == "blank":
            if expand_single:
                if expanded:
                    continue
                expanded = True
                for t in expected_targets:
                    segments.append(_target_segment(t))
                    emitted.add(t["part_index"])
            else:
                part_index = seg.get("partIndex", 0)
                for t in expected_targets:
                    if t["part_index"] < part_index and t["part_index"] not in emitted:
                        segments.append(_target_segment(t))
                        emitted.add(t["part_index"])
                segments.append(_target_segment(by_part[part_index]))
                emitted.add(part_index)
                if pos == last_blank_pos:
                    for t in expected_targets:
                        if t["part_index"] not in emitted:
                            segments.append(_target_segment(t))
                            emitted.add(t["part_index"])
        else:
            text = str(seg.get("text") or "").strip()
            if text:
                segments.append({
                    "text": text,
                    "base_word": str(seg.get("base_word") or text.strip(".,:;!?()¿¡")),
                    "is_target": False, "part_index": -1,
                    "category_slug": str(seg.get("category_slug") or "").strip() or None,
                })
    return segments


# Language-neutral repetition mechanics (WORD_PIPELINE_AGENT_INSTRUCTION
# s9): a skeleton — the sentence with its target token(s) replaced by {}
# — may occur at most this many times per target base word. Counting
# includes backfilled historical rows and draft-only sentences (status
# lives on Exercise, not Sentence), so drafts cannot evade the cap.
SKELETON_REPEAT_CAP = 2
# Re-asks of the generator (with a bumped variation seed) after a cap
# hit before the triple fails with ValueError (reported, not fatal).
SKELETON_MAX_RETRIES = 2


def _target_word_ids(expected_targets, fallback_word_id=None) -> list:
    """Distinct base word ids carried by the expected targets (compound
    targets span several part words), falling back to the exercise word."""
    ids: list = []
    for target in expected_targets or ():
        wid = target.get("base_word_id") if isinstance(target, dict) else None
        if wid is not None and wid not in ids:
            ids.append(wid)
    if not ids and fallback_word_id is not None:
        ids.append(fallback_word_id)
    return ids


def _skeleton_repeat_count(db, *, language_id, skeleton_hash, target_word_id) -> int:
    """Distinct existing sentences with this skeleton (same language)
    containing a segment for `target_word_id`."""
    return (
        db.query(func.count(func.distinct(Sentence.id)))
        .join(SentenceSegment, SentenceSegment.sentence_id == Sentence.id)
        .filter(
            Sentence.language_id == language_id,
            Sentence.skeleton_hash == skeleton_hash,
            SentenceSegment.base_word_id == target_word_id,
        )
        .scalar()
        or 0
    )


def _skeleton_count_for_targets(db, *, language_id, skeleton_hash, target_word_ids, pending=()) -> int:
    """Max repeat count over the distinct target base words. `pending`
    holds (skeleton_hash, target_word_id) pairs already generated in
    this batch but not yet persisted, so a single exercise cannot
    overshoot the cap across its own rows."""
    best = 0
    for wid in target_word_ids:
        count = _skeleton_repeat_count(
            db, language_id=language_id, skeleton_hash=skeleton_hash,
            target_word_id=wid,
        )
        count += sum(1 for h, w in pending if h == skeleton_hash and w == wid)
        best = max(best, count)
    return best


def _top_skeletons_for_word(db, word_id, limit=5) -> list[dict]:
    """The word's most-used skeletons as [{skeleton, count, skeleton_hash}]
    (proactive generator hint). Skeleton text is reconstructed from a
    representative sentence's target links (blanks + item targets); rows
    without target markers reconstruct as the whole template, matching
    their stored fallback hash."""
    rows = (
        db.query(Sentence.skeleton_hash, func.count(func.distinct(Sentence.id)))
        .join(SentenceSegment, SentenceSegment.sentence_id == Sentence.id)
        .filter(
            Sentence.skeleton_hash.is_not(None),
            SentenceSegment.base_word_id == word_id,
        )
        .group_by(Sentence.skeleton_hash)
        .order_by(func.count(func.distinct(Sentence.id)).desc(), Sentence.skeleton_hash)
        .limit(limit)
        .all()
    )
    result: list[dict] = []
    for skeleton_hash, count in rows:
        rep = (
            db.query(Sentence.id)
            .join(SentenceSegment, SentenceSegment.sentence_id == Sentence.id)
            .filter(
                Sentence.skeleton_hash == skeleton_hash,
                SentenceSegment.base_word_id == word_id,
            )
            .order_by(Sentence.id)
            .first()
        )
        if rep is None:
            continue
        seg_rows = (
            db.query(SentenceSegment)
            .filter_by(sentence_id=rep[0])
            .order_by(SentenceSegment.position)
            .all()
        )
        seg_ids = [s.id for s in seg_rows]
        target_ids: set = set()
        if seg_ids:
            for (sid,) in db.query(ExerciseTableCellBlank.sentence_segment_id).filter(
                ExerciseTableCellBlank.sentence_segment_id.in_(seg_ids)
            ).all():
                target_ids.add(sid)
            for (sid,) in db.query(ExerciseItem.target_segment_id).filter(
                ExerciseItem.target_segment_id.in_(seg_ids)
            ).all():
                if sid is not None:
                    target_ids.add(sid)
        text = skeleton_text_for_segments([
            {"text": s.text, "is_target": s.id in target_ids}
            for s in seg_rows
        ])
        result.append({"skeleton": text, "count": int(count), "skeleton_hash": skeleton_hash})
    return result


def _resolve_sentence_segments(
    db,
    *,
    word,
    rule,
    kind: str,
    blueprint: dict,
    row_index: int,
    expected_targets: list[dict],
    sentence_generator=None,
    row_label: str | None = None,
    skeleton_attempt: int = 0,
) -> list[dict]:
    """Segments for one cell sentence: generative when provided (validated
    against the required target tokens), else deterministic blueprint-frame
    substitution."""
    if sentence_generator is not None:
        seed = f"{word.text}|{rule.id}|{row_label}|{kind}"
        if skeleton_attempt > 0:
            seed += f"|retry={skeleton_attempt}"
        generated = sentence_generator({
            "kind": kind,
            "word_text": word.text,
            "rule_name": rule.name,
            "target_text": expected_targets[0]["text"] if expected_targets else "",
            "targets": [
                {
                    "part_index": t["part_index"],
                    "text": t["text"],
                    "base_word": t.get("base_word") or word.text,
                    "mode": t.get("mode"),
                    "source_kind": t.get("source_kind"),
                }
                for t in expected_targets
            ],
            "row_label": row_label,
            "variation": _variation_for(seed),
            "blueprint_text": blueprint.get("blueprint") or "",
            "avoid_skeletons": _top_skeletons_for_word(db, word.id) if db is not None else [],
            "skeleton_attempt": skeleton_attempt,
        })
        if not isinstance(generated, dict):
            raise ValueError("sentence generator must return a dict")
        return _normalize_generated_segments(generated.get("segments"), expected_targets)
    table = ((blueprint.get("example") or {}).get("table") or {})
    blueprint_segments = _blueprint_slot_sentence(blueprint, table, row_index)
    if not blueprint_segments:
        raise ValueError(
            f"blueprint for {rule.name!r} has no sentence segments for row {row_index} "
            "and no sentence generator was provided"
        )
    return _fallback_sentence_segments(blueprint_segments, expected_targets)


def _generate_cell_segments_with_cap(
    db,
    *,
    word,
    rule,
    kind: str,
    blueprint: dict,
    row_index: int,
    row_label: str | None,
    expected_targets: list[dict],
    sentence_generator=None,
    pending=(),
) -> list[dict]:
    """Generate -> normalize -> compute skeleton -> count, re-asking the
    generator (with a bumped variation seed) while the skeleton is at or
    over the per-target-word cap. Raises ValueError mentioning word,
    skeleton, count and cap once retries are exhausted — checked before
    any persist, so no insert-then-delete."""
    target_word_ids = _target_word_ids(expected_targets, word.id)
    last_hash = ""
    last_text = ""
    last_count = 0
    for attempt in range(SKELETON_MAX_RETRIES + 1):
        segments = _resolve_sentence_segments(
            db,
            word=word, rule=rule, kind=kind, blueprint=blueprint,
            row_index=row_index, expected_targets=expected_targets,
            sentence_generator=sentence_generator, row_label=row_label,
            skeleton_attempt=attempt,
        )
        last_hash = skeleton_hash_for_segments(segments)
        last_text = skeleton_text_for_segments(segments)
        last_count = _skeleton_count_for_targets(
            db, language_id=word.language_id, skeleton_hash=last_hash,
            target_word_ids=target_word_ids, pending=pending,
        )
        if last_count < SKELETON_REPEAT_CAP:
            return segments
    raise ValueError(
        f"skeleton repeat cap exceeded for word {word.text!r}: "
        f"skeleton {last_text!r} ({last_hash}) already used {last_count} "
        f"time(s) for this target word, cap is {SKELETON_REPEAT_CAP}"
    )


def _persist_cell_sentence(
    db,
    *,
    word,
    rule,
    kind: str,
    blueprint: dict,
    row_index: int,
    row_label: str | None,
    expected_targets: list[dict],
    cell_id,
    sentence_generator=None,
    stub_classifier=None,
    pre_generated_segments: list[dict] | None = None,
) -> tuple[int, list[str]]:
    """Persist one cell's sentence + blank links. Returns (1, stub_word_ids).

    `pre_generated_segments` (already cap-checked by the caller) skips
    generation entirely."""
    if pre_generated_segments is not None:
        segments = pre_generated_segments
    else:
        segments = _generate_cell_segments_with_cap(
            db,
            word=word, rule=rule, kind=kind, blueprint=blueprint,
            row_index=row_index, row_label=row_label,
            expected_targets=expected_targets,
            sentence_generator=sentence_generator,
        )
    sentence, rows, stub_ids = persist_sentence(
        db,
        language_id=word.language_id,
        word_category_id=rule.word_category_id,
        grammar_rule_id=rule.id,
        segments=segments,
        classifier=stub_classifier,
    )
    db.add(ExerciseTableCellSentence(cell_id=cell_id, sentence_id=sentence.id))
    for seg, row in zip(segments, rows):
        if seg.get("is_target"):
            db.add(ExerciseTableCellBlank(
                cell_id=cell_id,
                sentence_segment_id=row.id,
                part_index=seg.get("part_index") if isinstance(seg.get("part_index"), int) and seg["part_index"] >= 0 else None,
            ))
    db.flush()
    return 1, [str(s) for s in stub_ids]


def _axis_key(axis) -> tuple:
    if axis.grammar_rule_row_id is not None:
        return ("row", str(axis.grammar_rule_row_id))
    if axis.base_word_id is not None:
        return ("word", str(axis.base_word_id))
    return ("label", axis.label)


def _db_table_signature(db: Session, exercise_id) -> tuple:
    """Ordered semantic signature of a stored table-family exercise:
    per cell (row axis key, column axis key, value, parts as
    (part_index, role, value, options), sentence skeleton_hash).
    Modes/content hashes are deliberately excluded — historical hash
    drift must not duplicate semantically identical drafts (verified
    live 2026-12-26). The per-cell skeleton hash IS included: two
    exercises whose cell sentences differ only in frame are distinct
    exercises by design, and identical skeletons must still reuse.
    Cells without a sentence (or with an un-backfilled NULL hash)
    carry None."""
    axes = {
        a.id: a for a in db.query(ExerciseAxis).filter_by(exercise_id=exercise_id).all()
    }
    cells = db.query(ExerciseTableCell).filter_by(exercise_id=exercise_id).all()
    cells.sort(key=lambda c: (axes[c.row_axis_id].position, axes[c.column_axis_id].position))
    parts_by_cell: dict = {}
    options_by_part: dict = {}
    if cells:
        cell_ids = [c.id for c in cells]
        for part in (
            db.query(ExerciseTableCellPart)
            .filter(ExerciseTableCellPart.cell_id.in_(cell_ids))
            .order_by(ExerciseTableCellPart.part_index)
            .all()
        ):
            parts_by_cell.setdefault(part.cell_id, []).append(part)
        part_ids = [p.id for parts in parts_by_cell.values() for p in parts]
        if part_ids:
            for opt in (
                db.query(ExerciseCellPartOption)
                .filter(ExerciseCellPartOption.cell_part_id.in_(part_ids))
                .order_by(ExerciseCellPartOption.position)
                .all()
            ):
                options_by_part.setdefault(opt.cell_part_id, []).append(opt.text)
    skeleton_by_cell: dict = {}
    if cells:
        cell_ids = [c.id for c in cells]
        for cell_id, skeleton_hash in (
            db.query(ExerciseTableCellSentence.cell_id, Sentence.skeleton_hash)
            .join(Sentence, Sentence.id == ExerciseTableCellSentence.sentence_id)
            .filter(ExerciseTableCellSentence.cell_id.in_(cell_ids))
            .all()
        ):
            skeleton_by_cell[cell_id] = skeleton_hash
    return tuple(
        (
            _axis_key(axes[c.row_axis_id]),
            _axis_key(axes[c.column_axis_id]),
            c.value,
            tuple(
                (p.part_index, p.role, p.value, tuple(options_by_part.get(p.id, ())))
                for p in parts_by_cell.get(c.id, [])
            ),
            skeleton_by_cell.get(c.id),
        )
        for c in cells
    )


def _find_identical_table_exercise(db: Session, rule_id, kind, step_id, signature: tuple):
    """Existing exercise (rule, kind, step) with identical table signature,
    or None. Second-chance reuse after a content_hash miss, so hash drift
    across code versions reuses instead of duplicating.

    Every signature from _resolved_table_signature carries the target word
    as its column key on every cell, so a matching stored exercise must
    have that word on a column axis. Pre-filtering candidates by that
    axis avoids computing a full DB signature for every exercise in the
    (rule, kind, step) bucket — other words' exercises can never match,
    and the bucket grows with every processed word (Session 18 finding 3:
    this scan, not stub classification, dominated Step E wall time)."""
    if not signature:
        return None
    candidates = db.query(Exercise).filter_by(
        grammar_rule_id=rule_id, kind=kind, scenario_step_id=step_id
    )
    column_keys = {cell[1] for cell in signature}
    if len(column_keys) == 1:
        (key_type, key_value), = column_keys
        if key_type == "word":
            try:
                word_id = uuid.UUID(str(key_value))
            except (ValueError, AttributeError, TypeError):
                word_id = None
            if word_id is not None:
                candidates = candidates.filter(
                    Exercise.id.in_(
                        db.query(ExerciseAxis.exercise_id).filter_by(
                            base_word_id=word_id
                        )
                    )
                )
    for existing in candidates.all():
        if _db_table_signature(db, existing.id) == signature:
            return existing
    return None


def _resolved_table_signature(word, cell_specs) -> tuple:
    """In-memory signature matching _db_table_signature. cell_specs:
    [(row_key, value, [(part_index, role, value, options), ...]), ...]
    in row order; the single column axis is always this word. An
    optional 4th element per spec carries the cell sentence's
    skeleton_hash (None when the cell takes no sentence)."""
    column_key = ("word", str(word.id))
    out = []
    for spec in cell_specs:
        if len(spec) == 4:
            row_key, value, parts, skeleton_hash = spec
        else:
            row_key, value, parts = spec
            skeleton_hash = None
        out.append((row_key, column_key, value, tuple(parts), skeleton_hash))
    return tuple(out)


def _write_compound_exercise(db, word, rule, blueprint, *, step_id, template_row, sentence_generator=None, stub_classifier=None) -> dict:
    """Assemble a multiword-cell exercise from ordered single-token parts."""
    kind = blueprint.get("kind")
    templates = multiword_part_templates(db, rule.id)
    if not templates:
        raise ValueError(f"rule {rule.name!r} has no multi-part blueprint template to assemble from")
    # Composite words (agent decomposition cached at ensure time): pronoun
    # parts resolve to clitic tokens, verb parts to stem-lexeme forms.
    decomp = cached_decomposition(db, word)
    stem_word = _stem_word_for(db, word, decomp) if decomp else None
    composite = stem_word is not None
    if any(t.get("role") == "pronoun" for t in templates) and not composite:
        raise ValueError(
            f"rule {rule.name!r} has pronoun parts but no agent decomposition "
            f"is cached for {word.text!r}; run Generate paradigms (step 4) first"
        )
    rows = _resolve_rows(db, rule.id, blueprint)

    resolved_rows = []
    for row in rows:
        parts = []
        templates_for_row = templates
        for part_index, template in enumerate(templates_for_row):
            base_text = (template.get("base_word") or "").lower()
            role = template.get("role")
            if role == "literal":
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": template.get("value") or "",
                    "word_form_id": None, "base_word_id": None,
                    "_form": None, "_word": None,
                })
            elif role == "pronoun":
                token = clitic_for_label(decomp, row.label, get_profile(db, word.language_id)) if decomp else None
                if not token:
                    raise ValueError(
                        f"missing attached token for {word.text!r} at row {row.label!r}; "
                        "run Generate paradigms (step 4) first"
                    )
                token_word, token_form = _token_word_and_form(db, word, token)
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode") or "selection", "value": token,
                    "word_form_id": str(token_form.id) if token_form else None,
                    "base_word_id": str(token_word.id) if token_word else None,
                    "_form": token_form, "_word": token_word,
                })
            elif (
                base_text in get_profile(db, word.language_id).auxiliary_words
                or (
                    template.get("source_rule_id")
                    and role not in ("verb", "form")
                )
            ) and base_text != word.text.lower():
                if not template.get("source_rule_id"):
                    raise ValueError(
                        f"auxiliary part {base_text!r} in rule {rule.name!r} needs an explicit sourceRuleId"
                    )
                aux_word = (
                    db.query(BaseWord)
                    .filter(BaseWord.text == base_text, BaseWord.language_id == word.language_id)
                    .first()
                )
                aux_rule = _find_aux_rule(db, base_text, rule, template.get("source_rule_id")) if aux_word else None
                form = (
                    _find_form_by_row_label(
                        db, aux_word.id, row.label,
                        preferred_rule_id=aux_rule.id if aux_rule else None,
                    )
                    if aux_word else None
                )
                if form is None:
                    raise ValueError(
                        f"missing component form: {base_text!r} at row {row.label!r}; "
                        "run Generate paradigms (step 4) so prerequisites are ensured"
                    )
                parts.append({
                    "part_index": part_index, "role": role or "verb",
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(aux_word.id),
                    "_form": form, "_word": aux_word,
                })
            elif template.get("source_rule_id") and (
                # The part's base word is this word itself, ...
                base_text == word.text.lower()
                # ... or the blueprint's example lexeme (base_word of the
                # authored example, not this word): a verb/form part with
                # an explicit source rule resolves the target word's own
                # form under that rule. Auxiliary bases stay in the
                # branch above.
                or (
                    role in ("verb", "form")
                    and base_text not in get_profile(db, word.language_id).auxiliary_words
                    and not composite
                )
            ):
                try:
                    source_rule_id = uuid.UUID(str(template["source_rule_id"]))
                except (ValueError, TypeError):
                    raise ValueError(f"invalid sourceRuleId for part {part_index}") from None
                form = _find_form_by_row_label(
                    db, word.id, row.label, preferred_rule_id=source_rule_id
                )
                if form is None:
                    raise ValueError(
                        f"missing form for {word.text!r} at row {row.label!r} "
                        "under the explicitly referenced source rule"
                    )
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(word.id),
                    "_form": form, "_word": word,
                })
            elif role == "verb" and composite:
                form = find_stem_form(db, stem_word, rule.name, row.label)
                if form is None:
                    raise ValueError(
                        f"missing stem form for {stem_word.text!r} at row {row.label!r} "
                        f"in rule {rule.name!r}; run Generate paradigms (step 4) first"
                    )
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str(stem_word.id),
                    "_form": form, "_word": stem_word,
                })
            elif role == "infinitive":
                infinitive_word = stem_word or word
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": infinitive_word.text,
                    "word_form_id": None, "base_word_id": str(infinitive_word.id),
                    "_form": None, "_word": infinitive_word,
                })
            elif role not in ("participle", "gerund"):
                raise ValueError(
                    f"unsupported part role {role!r} in rule {rule.name!r} "
                    f"at row {row.label!r}; assembly is blocked for this rule"
                )
            else:
                form = _find_own_token_form(db, stem_word or word, role)
                if form is None:
                    raise ValueError(
                        f"missing own-token form for {word.text!r} at row {row.label!r} "
                        f"(role={role!r}); run Generate paradigms (step 4) first"
                    )
                parts.append({
                    "part_index": part_index, "role": role,
                    "mode": template.get("mode"), "value": form.form,
                    "word_form_id": str(form.id), "base_word_id": str((stem_word or word).id),
                    "_form": form, "_word": stem_word or word,
                })
        # Parts were appended 1:1 in template order: carry each template's
        # slot kind (combined blueprints) onto its resolved part.
        for _part, _template in zip(parts, templates_for_row):
            _part["source_kind"] = _template.get("source_kind")
        resolved_rows.append((row, parts))

    if kind == "variantSelection" or any(
        p.get("source_kind") == "variantSelection"
        for _row, _parts in resolved_rows for p in _parts
    ):
        # Selection parts get options sampled from the other rows' values
        # for the same part (distractors from the paradigm grid);
        # transformation parts keep their template mode (hybrid cells).
        # Combined blueprints: only parts from a variantSelection slot
        # (or legacy templates without source_kind under a scalar
        # variantSelection blueprint) receive options.
        for row_index, (_row, parts) in enumerate(resolved_rows):
            for part in parts:
                if part.get("mode") == "transformation":
                    continue
                if part.get("source_kind") not in (None, "variantSelection"):
                    continue
                part["mode"] = "selection"
                others = []
                for other_index, (_orow, other_parts) in enumerate(resolved_rows):
                    if other_index == row_index:
                        continue
                    value = other_parts[part["part_index"]]["value"] if part["part_index"] < len(other_parts) else None
                    if value and value != part["value"] and value not in others:
                        others.append(value)
                options = others[:2] + [part["value"]]
                if len(options) < 2:
                    raise ValueError(
                        f"variantSelection needs at least one distractor form for part "
                        f"{part['value']!r} in rule {rule.name!r}; the paradigm has too few rows"
                    )
                part["_options"] = options

    content = {
        "kind": kind,
        "grammar_rule_id": str(rule.id),
        "scenario_step_id": str(step_id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "parts_template": [
            {"role": t.get("role"), "base_word": t.get("base_word")} for t in templates
        ],
        "rows": [
            {
                "grammar_rule_row_id": str(row.id),
                "label": row.label,
                "parts": [
                    {k: p[k] for k in ("part_index", "role", "value", "word_form_id", "base_word_id")}
                    for p in parts
                ],
            }
            for row, parts in resolved_rows
        ],
    }
    # NOTE: per-part source_kind/mode are persisted on cell parts but NOT
    # hashed — adding them changed hashes for combined blueprints and
    # duplicated live drafts on re-Generate (verified 2026-12-26).
    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(resolved_rows),
        }
    identical = _find_identical_table_exercise(
        db, rule.id, kind, step_id,
        _resolved_table_signature(word, [
            (
                ("row", str(row.id)),
                " ".join(p["value"] for p in parts),
                [
                    (p["part_index"], p["role"], p["value"], tuple(p.get("_options") or ()))
                    for p in parts
                ],
            )
            for row, parts in resolved_rows
        ]),
    )
    if identical is not None:
        return {
            "created": False,
            "exercise_id": str(identical.id),
            "status": identical.status,
            "content_hash": identical.content_hash,
            "cells": len(resolved_rows),
        }

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=f"{word.text} — {rule.name}",
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    try:
        db.flush()
        row_axes = []
        for index, row in enumerate(rows):
            axis = ExerciseAxis(
                exercise_id=exercise.id, side="row", position=index,
                grammar_rule_row_id=row.id,
            )
            db.add(axis)
            row_axes.append(axis)
        column_axis = ExerciseAxis(
            exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
        )
        db.add(column_axis)
        db.flush()
        sentences_created = 0
        stub_ids: list[str] = []
        for row_index, (axis, (row, parts)) in enumerate(zip(row_axes, resolved_rows)):
            own_form = next(
                (p["_form"] for p in parts if p["_word"] is not None and p["_word"].id == word.id and p["_form"]),
                None,
            )
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=own_form.id if own_form else None,
                base_word_id=word.id,
                value=" ".join(p["value"] for p in parts),
                translation=None if kind == "variantSelection" else None,
            )
            db.add(cell)
            db.flush()
            for part in parts:
                cell_part = ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=part["part_index"],
                    role=part["role"],
                    mode=part["mode"],
                    value=part["value"],
                    word_form_id=part["_form"].id if part["_form"] else None,
                    base_word_id=part["_word"].id if part["_word"] is not None else None,
                    source_kind=part.get("source_kind"),
                )
                db.add(cell_part)
                if part.get("_options"):
                    db.flush()
                    for opt_pos, opt_text in enumerate(part["_options"]):
                        db.add(ExerciseCellPartOption(
                            cell_part_id=cell_part.id, position=opt_pos, text=opt_text,
                        ))
            _bp_table = ((blueprint.get("example") or {}).get("table") or {})
            if kind in SENTENCE_TABLE_KINDS and (
                sentence_generator is not None
                or _blueprint_slot_sentence(blueprint, _bp_table, row_index)
            ):
                db.flush()
                expected_targets = [
                    {
                        "part_index": p["part_index"],
                        "text": p["value"],
                        "role": p["role"],
                        "mode": p.get("mode"),
                        "source_kind": p.get("source_kind"),
                        "base_word": p["_word"].text if p["_word"] is not None else None,
                        "base_word_id": p["_word"].id if p["_word"] is not None else None,
                        "word_form_id": p["_form"].id if p["_form"] else None,
                    }
                    for p in parts
                ]
                created_count, created_stubs = _persist_cell_sentence(
                    db,
                    word=word, rule=rule, kind=kind, blueprint=blueprint,
                    row_index=row_index, row_label=row.label,
                    expected_targets=expected_targets, cell_id=cell.id,
                    sentence_generator=sentence_generator, stub_classifier=stub_classifier,
                )
                sentences_created += created_count
                stub_ids.extend(created_stubs)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(resolved_rows),
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": len(resolved_rows),
        "parts_per_cell": len(templates),
        "sentences_created": sentences_created if kind in SENTENCE_TABLE_KINDS else 0,
        "stubs_created": stub_ids if kind in SENTENCE_TABLE_KINDS else [],
    }


def _apply_variant_selection_options(resolved_rows, rule) -> None:
    """For selection-mode parts, attach distractor options sampled from
    the other rows' values for the same part index (deterministic order)."""
    for row_index, (_row, parts) in enumerate(resolved_rows):
        for part in parts:
            if part.get("mode") == "transformation":
                continue
            if part.get("source_kind") not in (None, "variantSelection"):
                continue
            part["mode"] = "selection"
            others: list[str] = []
            for other_index, (_orow, other_parts) in enumerate(resolved_rows):
                if other_index == row_index:
                    continue
                value = (
                    other_parts[part["part_index"]]["value"]
                    if part["part_index"] < len(other_parts)
                    else None
                )
                if value and value != part["value"] and value not in others:
                    others.append(value)
            options = others[:2] + [part["value"]]
            if len(options) < 2:
                raise ValueError(
                    f"variantSelection needs at least one distractor form for part "
                    f"{part['value']!r} in rule {rule.name!r}; the paradigm has too few rows"
                )
            part["_options"] = options


def _write_sentence_table_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    blueprint: dict,
    *,
    step_id: uuid.UUID,
    template_row,
    sentence_generator=None,
    stub_classifier=None,
) -> dict:
    """sentenceTransformation / variantSelection over the nested table
    shape: paradigm cells (+parts/options) plus a persisted sentence per
    row when the blueprint slot carries one (or a generator is given)."""
    kind = blueprint.get("kind")
    assignment = (
        db.query(WordRuleAssignment)
        .filter_by(base_word_id=word.id, grammar_rule_id=rule.id)
        .one_or_none()
    )
    if assignment is None:
        raise LookupError(
            f"no WordRuleAssignment for {word.text!r} x {rule.name!r}; run ensure-paradigms first"
        )
    rows = _resolve_rows(db, rule.id, blueprint)
    forms = {
        f.grammar_rule_row_id: f
        for f in db.query(WordForm)
        .filter_by(word_rule_assignment_id=assignment.id)
        .all()
    }
    decomp = cached_decomposition(db, word)
    stem_word = _stem_word_for(db, word, decomp) if decomp else None
    stem_forms: dict = {}
    if stem_word is not None:
        stem_assignment = (
            db.query(WordRuleAssignment)
            .filter_by(base_word_id=stem_word.id, grammar_rule_id=rule.id)
            .one_or_none()
        )
        if stem_assignment is not None:
            stem_forms = {
                f.grammar_rule_row_id: f
                for f in db.query(WordForm)
                .filter_by(word_rule_assignment_id=stem_assignment.id)
                .all()
            }
    # Example-row blueprints (rows are example lexemes/frame nouns, not
    # this word's paradigm cells): keep only target rows, preserving
    # original indexes for blueprint slot/sentence lookup. A filtered
    # variantSelection with <2 rows then fails explicitly at distractor
    # sampling instead of silently writing a holey exercise.
    _matched = _example_row_target_indexes(
        db, blueprint, rows, word, set(forms) | set(stem_forms)
    )
    _example_row_filtered = bool(_matched and len(_matched) < len(rows))
    _use_row_indexes = _matched if _example_row_filtered else list(range(len(rows)))
    missing = [
        rows[i].label for i in _use_row_indexes
        if rows[i].id not in forms and rows[i].id not in stem_forms
    ]
    if missing:
        raise ValueError(f"incomplete paradigm for {word.text!r}: no form for rows {missing}")
    if _example_row_filtered and kind == "variantSelection" and len(_use_row_indexes) < 2:
        raise ValueError(
            f"variantSelection on example-row blueprint for {word.text!r} has a single "
            "target row; no distractor rows to sample options from"
        )

    # Per-part role/mode defaults from the blueprint slot matching the
    # scalar kind (whole-form combined) — never blindly slot 0, which in
    # per-part shapes is the pronoun slot.
    part_role, part_mode = "form", "transformation"
    example_cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
    _first_cell = (
        example_cells[0][0]
        if example_cells and isinstance(example_cells[0], list) and example_cells[0]
        and isinstance(example_cells[0][0], dict)
        else None
    )
    first_slots = [s for s in (_first_cell.get("slots") or []) if isinstance(s, dict)] if _first_cell else []
    first_parts = []
    if first_slots:
        preferred = first_slots[_preferred_slot_index(blueprint, first_slots)]
        first_parts = preferred.get("parts") or []
    if first_parts and isinstance(first_parts[0], dict):
        part_role = first_parts[0].get("role") or part_role
        part_mode = first_parts[0].get("mode") or part_mode

    resolved_rows = []
    resolved_row_indexes: list[int] = []
    for row_index in _use_row_indexes:
        row = rows[row_index]
        form = forms.get(row.id) or stem_forms[row.id]
        row_slots = []
        try:
            row_slots = [
                s for s in (example_cells[row_index][0].get("slots") or [])
                if isinstance(s, dict)
            ]
        except Exception:
            row_slots = []
        slot_parts = []
        if row_slots:
            preferred_slot = row_slots[_preferred_slot_index(blueprint, row_slots)]
            slot_parts = preferred_slot.get("parts") or []
        clitic = clitic_for_label(decomp, row.label, get_profile(db, word.language_id)) if stem_word is not None else None
        stem_form = stem_forms.get(row.id)
        blueprint_has_pronoun_part = any(
            isinstance(part, dict) and part.get("role") == "pronoun"
            for part in slot_parts
        )
        if clitic and stem_form is not None and blueprint_has_pronoun_part:
            token_word, token_form = _token_word_and_form(db, word, clitic)
            parts = [
                {
                    "part_index": 0, "role": "pronoun", "mode": "selection",
                    "value": clitic, "word_form_id": str(token_form.id) if token_form else None,
                    "base_word_id": str(token_word.id) if token_word else None,
                    "_form": token_form, "_word": token_word,
                },
                {
                    "part_index": 1, "role": part_role, "mode": part_mode,
                    "value": stem_form.form, "word_form_id": str(stem_form.id),
                    "base_word_id": str(stem_word.id),
                    "_form": stem_form, "_word": stem_word,
                },
            ]
            main_form = stem_form
        else:
            parts = [{
                "part_index": 0, "role": part_role, "mode": part_mode,
                "value": form.form, "word_form_id": str(form.id),
                "base_word_id": str(word.id), "_form": form, "_word": word,
            }]
            main_form = form
        # Combined shapes: per-part slots (one part per slot, aligned with
        # the synthesized parts in order) set each part's role/mode/kind;
        # whole-form slots align via the preferred slot's full part list.
        per_part_slots = (
            len(row_slots) > 1
            and len(row_slots) == len(parts)
            and all(len(s.get("parts") or []) == 1 for s in row_slots)
        )
        if per_part_slots:
            for part, slot in zip(parts, row_slots):
                slot_part = (slot.get("parts") or [{}])[0]
                if isinstance(slot_part, dict):
                    part["role"] = slot_part.get("role") or part["role"]
                    part["mode"] = slot_part.get("mode") or part["mode"]
                part["source_kind"] = slot.get("kind")
        elif len(slot_parts) == len(parts):
            for part, slot_part in zip(parts, slot_parts):
                if isinstance(slot_part, dict):
                    part["role"] = slot_part.get("role") or part["role"]
                    part["mode"] = slot_part.get("mode") or part["mode"]
            if len(row_slots) > 1:
                preferred_kind = row_slots[_preferred_slot_index(blueprint, row_slots)].get("kind")
                for part in parts:
                    part["source_kind"] = preferred_kind
        resolved_rows.append((row, parts, main_form))
        resolved_row_indexes.append(row_index)

    if kind == "variantSelection" or any(
        p.get("source_kind") == "variantSelection"
        for _row, _parts, _f in resolved_rows for p in _parts
    ):
        _apply_variant_selection_options(
            [(row, parts) for row, parts, _f in resolved_rows], rule
        )

    # Sentence-bearing rows are generated BEFORE the reuse checks (in
    # memory only) so each row's skeleton_hash can enter both the
    # content hash and the identical-exercise signature: a different
    # frame for the same (word, rule, step, parts) is a distinct
    # exercise, while an identical frame still reuses. Reuse is checked
    # before the per-word skeleton cap — reusing persists nothing, so
    # the cap must not block it; the cap only gates creation. On a cap
    # hit the whole batch regenerates with a bumped attempt seed.
    _bp_table_early = ((blueprint.get("example") or {}).get("table") or {})

    def _targets_for(parts):
        return [
            {
                "part_index": p["part_index"],
                "text": p["value"],
                "role": p["role"],
                "mode": p.get("mode"),
                "source_kind": p.get("source_kind"),
                "base_word": p["_word"].text if p["_word"] is not None else None,
                "base_word_id": p["_word"].id if p["_word"] is not None else None,
                "word_form_id": p["_form"].id if p["_form"] else None,
            }
            for p in parts
        ]

    _row_needs_sentence = [
        sentence_generator is not None
        or _blueprint_slot_sentence(blueprint, _bp_table_early, row_index)
        for row_index in resolved_row_indexes
    ]
    _has_sentences = any(_row_needs_sentence)
    pre_generated: list[list[dict] | None] = [None] * len(resolved_rows)
    content_hash = None
    for attempt in range(SKELETON_MAX_RETRIES + 1):
        _generated: list[list[dict] | None] = []
        _hashes: list[str | None] = []
        for (row, parts, _f), row_index, needs in zip(
            resolved_rows, resolved_row_indexes, _row_needs_sentence
        ):
            if not needs:
                _generated.append(None)
                _hashes.append(None)
                continue
            segs = _resolve_sentence_segments(
                db,
                word=word, rule=rule, kind=kind, blueprint=blueprint,
                row_index=row_index, expected_targets=_targets_for(parts),
                sentence_generator=sentence_generator, row_label=row.label,
                skeleton_attempt=attempt,
            )
            _generated.append(segs)
            _hashes.append(skeleton_hash_for_segments(segs))

        def _content_row(row, parts, skeleton_hash):
            entry = {
                "grammar_rule_row_id": str(row.id),
                "label": row.label,
                "value": " ".join(p["value"] for p in parts),
                "parts": [
                    {k: p[k] for k in ("part_index", "role", "mode", "value", "word_form_id", "base_word_id")}
                    for p in parts
                ],
            }
            if _has_sentences:
                entry["skeleton_hash"] = skeleton_hash
            return entry

        content = {
            "kind": kind,
            "grammar_rule_id": str(rule.id),
            "scenario_step_id": str(step_id),
            "base_word_id": str(word.id),
            "word_text": word.text,
            "rows": [
                _content_row(row, parts, h)
                for (row, parts, _f), h in zip(resolved_rows, _hashes)
            ],
        }
        # source_kind persisted on parts but intentionally not hashed (see
        # _write_compound_exercise note: hash changes duplicate live drafts).
        attempt_hash = compute_content_hash(content)
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=attempt_hash)
            .one_or_none()
        )
        if existing is not None:
            return {
                "created": False,
                "exercise_id": str(existing.id),
                "status": existing.status,
                "content_hash": attempt_hash,
                "cells": len(resolved_rows),
            }
        identical = _find_identical_table_exercise(
            db, rule.id, kind, step_id,
            _resolved_table_signature(word, [
                (
                    ("label", word.text)
                    if _example_row_filtered and (row.label or "").casefold() != word.text.casefold()
                    else ("row", str(row.id)),
                    " ".join(p["value"] for p in parts),
                    [
                        (p["part_index"], p["role"], p["value"], tuple(p.get("_options") or ()))
                        for p in parts
                    ],
                    h,
                )
                for (row, parts, _f), h in zip(resolved_rows, _hashes)
            ]),
        )
        if identical is not None:
            return {
                "created": False,
                "exercise_id": str(identical.id),
                "status": identical.status,
                "content_hash": identical.content_hash,
                "cells": len(resolved_rows),
            }

        violation = None
        _seen_pending: list = []
        for idx, ((row, parts, _f), needs, h) in enumerate(
            zip(resolved_rows, _row_needs_sentence, _hashes)
        ):
            if not needs or h is None:
                continue
            target_ids = _target_word_ids(_targets_for(parts), word.id)
            count = _skeleton_count_for_targets(
                db, language_id=word.language_id, skeleton_hash=h,
                target_word_ids=target_ids, pending=tuple(_seen_pending),
            )
            if count >= SKELETON_REPEAT_CAP:
                violation = (h, skeleton_text_for_segments(_generated[idx]), count)
                break
            for wid in target_ids:
                _seen_pending.append((h, wid))
        if violation is None:
            content_hash = attempt_hash
            pre_generated = _generated
            break
        if attempt >= SKELETON_MAX_RETRIES:
            h, text, count = violation
            raise ValueError(
                f"skeleton repeat cap exceeded for word {word.text!r}: "
                f"skeleton {text!r} ({h}) already used {count} time(s) "
                f"for this target word, cap is {SKELETON_REPEAT_CAP}"
            )

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=f"{word.text} — {rule.name}",
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    sentences_created = 0
    stub_ids: list[str] = []
    try:
        db.flush()
        row_axes = []
        for index, (row, _parts, _f) in enumerate(resolved_rows):
            if _example_row_filtered and (row.label or "").casefold() != word.text.casefold():
                axis = ExerciseAxis(
                    exercise_id=exercise.id, side="row", position=index,
                    label=word.text,
                )
            else:
                axis = ExerciseAxis(
                    exercise_id=exercise.id, side="row", position=index,
                    grammar_rule_row_id=row.id,
                )
            db.add(axis)
            row_axes.append(axis)
        column_axis = ExerciseAxis(
            exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
        )
        db.add(column_axis)
        db.flush()
        bp_table = ((blueprint.get("example") or {}).get("table") or {})
        for _pos, (axis, (row, parts, main_form), row_index) in enumerate(zip(row_axes, resolved_rows, resolved_row_indexes)):
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=main_form.id,
                base_word_id=word.id,
                value=" ".join(p["value"] for p in parts),
            )
            db.add(cell)
            db.flush()
            for part in parts:
                cell_part = ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=part["part_index"],
                    role=part["role"],
                    mode=part["mode"],
                    value=part["value"],
                    word_form_id=part["_form"].id if part["_form"] else None,
                    base_word_id=part["_word"].id if part["_word"] is not None else None,
                    source_kind=part.get("source_kind"),
                )
                db.add(cell_part)
                if part.get("_options"):
                    db.flush()
                    for opt_pos, opt_text in enumerate(part["_options"]):
                        db.add(ExerciseCellPartOption(
                            cell_part_id=cell_part.id, position=opt_pos, text=opt_text,
                        ))
            if sentence_generator is not None or _blueprint_slot_sentence(blueprint, bp_table, row_index):
                expected_targets = [
                    {
                        "part_index": p["part_index"],
                        "text": p["value"],
                        "role": p["role"],
                        "mode": p.get("mode"),
                        "source_kind": p.get("source_kind"),
                        "base_word": p["_word"].text if p["_word"] is not None else None,
                        "base_word_id": p["_word"].id if p["_word"] is not None else None,
                        "word_form_id": p["_form"].id if p["_form"] else None,
                    }
                    for p in parts
                ]
                created_count, created_stubs = _persist_cell_sentence(
                    db,
                    word=word, rule=rule, kind=kind, blueprint=blueprint,
                    row_index=row_index, row_label=row.label,
                    expected_targets=expected_targets, cell_id=cell.id,
                    sentence_generator=sentence_generator, stub_classifier=stub_classifier,
                    pre_generated_segments=pre_generated[_pos],
                )
                sentences_created += created_count
                stub_ids.extend(created_stubs)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(resolved_rows),
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": len(resolved_rows),
        "sentences_created": sentences_created,
        "stubs_created": stub_ids,
    }


def _native_language_id(db: Session, target_language_id) -> uuid.UUID:
    from models.language_pairs import LanguagePair

    pair = (
        db.query(LanguagePair)
        .filter_by(target_language_id=target_language_id)
        .order_by(LanguagePair.pair_id)
        .first()
    )
    if pair is None:
        raise ValueError(
            f"no language pair found for target language {target_language_id}; "
            "translation exercises need a native language"
        )
    return pair.native_language_id


def _word_translation_text(db: Session, word_id, native_language_id) -> str | None:
    row = (
        db.query(WordTranslation)
        .filter_by(base_word_id=word_id, language_id=native_language_id)
        .first()
    )
    return row.translation if row else None


def _form_for_text(db: Session, word: BaseWord, text: str):
    """(form, base_word) for an option text belonging to this word, else
    (None, existing word with that exact text in the language or None)."""
    form = (
        db.query(WordForm)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(WordRuleAssignment.base_word_id == word.id, WordForm.form == text)
        .first()
    )
    if form is not None:
        return form, word
    other = (
        db.query(BaseWord)
        .filter_by(text=text, language_id=word.language_id)
        .order_by(BaseWord.id)
        .first()
    )
    return None, other


def _item_dedupe_key(content: dict) -> str:
    """Content hash ignoring scenario_step_id (P2): identical item-kind
    content generated for two different steps is one exercise, not a
    per-step duplicate. The stored content_hash still includes the
    step (fan-out semantics for the primary key); this key only drives
    the second-chance reuse check in _find_identical_item_exercise."""
    stripped = {k: v for k, v in content.items() if k != "scenario_step_id"}
    return compute_content_hash(stripped)


def _stored_item_dedupe_key(db: Session, exercise: Exercise) -> str | None:
    """Reconstruct _item_dedupe_key's preimage from a stored item
    exercise's rows (mirrors the content dicts built in
    _write_item_exercise kind by kind), or None if not reconstructible."""
    kind = exercise.kind
    base: dict = {"kind": kind, "grammar_rule_id": str(exercise.grammar_rule_id)}
    if kind == "translationMatch":
        pairs = (
            db.query(ExercisePair)
            .filter_by(exercise_id=exercise.id)
            .order_by(ExercisePair.position)
            .all()
        )
        if not pairs:
            return None
        base["base_word_id"] = str(pairs[0].base_word_id)
        base["pairs"] = [
            {"word": p.word_snapshot, "translation": p.translation_snapshot} for p in pairs
        ]
        return _item_dedupe_key(base)

    items = (
        db.query(ExerciseItem)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseItem.position)
        .all()
    )
    if not items:
        return None

    def _options(item):
        return [
            o.text
            for o in db.query(ExerciseItemOption)
            .filter_by(item_id=item.id)
            .order_by(ExerciseItemOption.position)
            .all()
        ]

    def _target_word_id(item):
        seg = db.get(SentenceSegment, item.target_segment_id) if item.target_segment_id else None
        return str(seg.base_word_id) if seg else None

    if kind in ("translationSpelling", "translationChoice"):
        if items[0].prompt_base_word_id is None:
            return None
        base["base_word_id"] = str(items[0].prompt_base_word_id)
        base["items"] = [
            {
                "prompt_text": item.prompt_text,
                "answer_text": item.answer_text,
                "options": _options(item),
            }
            for item in items
        ]
    elif kind == "sentenceGapChoice":
        sentence = db.get(Sentence, items[0].prompt_sentence_id)
        word_id = _target_word_id(items[0])
        if sentence is None or word_id is None:
            return None
        base["base_word_id"] = word_id
        base["sentence"] = sentence.template
        base["options"] = _options(items[0])
    elif kind == "sentenceGapLetters":
        sentence = db.get(Sentence, items[0].prompt_sentence_id)
        word_id = _target_word_id(items[0])
        if sentence is None or word_id is None:
            return None
        base["base_word_id"] = word_id
        base["sentence"] = sentence.template
        base["answer_text"] = items[0].answer_text
    elif kind == "correctError":
        sentence = db.get(Sentence, items[0].correct_sentence_id)
        word_id = _target_word_id(items[0])
        if sentence is None or word_id is None:
            return None
        base["base_word_id"] = word_id
        base["sentence"] = sentence.template
        base["wrong_sentences"] = [
            o.text
            for o in db.query(ExerciseItemOption)
            .filter_by(item_id=items[0].id)
            .order_by(ExerciseItemOption.position)
            .all()
            if o.sentence_id is None
        ]
    else:
        return None
    return _item_dedupe_key(base)


def _find_identical_item_exercise(db: Session, word, rule, kind, dedupe_key: str):
    """Existing item exercise (rule, kind, any step) linked to `word`
    whose reconstructed step-ignoring content matches, or None.
    Second-chance reuse after the content_hash miss, mirroring
    _find_identical_table_exercise for the table family."""
    if not dedupe_key:
        return None
    linked_ids: set = set()
    linked_ids.update(
        row[0]
        for row in db.query(ExercisePair.exercise_id)
        .filter_by(base_word_id=word.id)
        .all()
    )
    linked_ids.update(
        row[0]
        for row in db.query(ExerciseItem.exercise_id)
        .filter(ExerciseItem.prompt_base_word_id == word.id)
        .all()
    )
    linked_ids.update(
        row[0]
        for row in db.query(ExerciseItem.exercise_id)
        .join(SentenceSegment, SentenceSegment.id == ExerciseItem.target_segment_id)
        .filter(SentenceSegment.base_word_id == word.id)
        .all()
    )
    if not linked_ids:
        return None
    candidates = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind)
        .filter(Exercise.id.in_(linked_ids))
        .all()
    )
    for existing in candidates:
        if _stored_item_dedupe_key(db, existing) == dedupe_key:
            return existing
    return None


def _write_item_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    blueprint: dict,
    *,
    step_id: uuid.UUID,
    template_row,
    sentence_generator=None,
    stub_classifier=None,
) -> dict:
    """Item-family kinds (gap/letters/correctError/translations).

    Translation kinds are deterministic from the word's stored translation.
    Sentence kinds use the generative sentence generator (validated hard
    constraints) — there is no deterministic fallback, because blueprint
    item examples contain example words whose frames must not be copied.
    """
    kind = blueprint.get("kind")
    native_id = _native_language_id(db, word.language_id) if kind.startswith("translation") else None
    pairs_payload: list[dict] = []
    items_payload: list[dict] = []
    stubs_created: list[str] = []
    sentences_created = 0

    if kind == "translationMatch":
        translation = _word_translation_text(db, word.id, native_id)
        if not translation:
            raise ValueError(
                f"no translation for {word.text!r}; translationMatch needs the word's translation"
            )
        pairs_payload.append({
            "base_word_id": word.id, "word_form_id": None,
            "word_snapshot": word.text, "translation_snapshot": translation,
        })
        seen_translations = {translation}
        assignment_ids = [
            a.id for a in db.query(WordRuleAssignment).filter_by(base_word_id=word.id).all()
        ]
        if assignment_ids:
            form_rows = (
                db.query(WordForm, WordFormTranslation.translation)
                .join(WordFormTranslation, WordFormTranslation.word_form_id == WordForm.id)
                .filter(
                    WordForm.word_rule_assignment_id.in_(assignment_ids),
                    WordFormTranslation.language_id == native_id,
                )
                .order_by(WordForm.id)
                .all()
            )
            for form, form_translation in form_rows:
                if form_translation in seen_translations:
                    continue
                seen_translations.add(form_translation)
                pairs_payload.append({
                    "base_word_id": word.id, "word_form_id": form.id,
                    "word_snapshot": form.form, "translation_snapshot": form_translation,
                })
        content = {
            "kind": kind, "grammar_rule_id": str(rule.id),
            "scenario_step_id": str(step_id), "base_word_id": str(word.id),
            "pairs": [
                {"word": p["word_snapshot"], "translation": p["translation_snapshot"]}
                for p in pairs_payload
            ],
        }
    elif kind in ("translationSpelling", "translationChoice"):
        translation = _word_translation_text(db, word.id, native_id)
        if not translation:
            raise ValueError(
                f"no translation for {word.text!r}; {kind} needs the word's translation"
            )
        if kind == "translationSpelling":
            items_payload.append({
                "prompt_kind": "translation", "response_kind": "letterTiles",
                "prompt_text": translation, "answer_text": word.text,
                "prompt_base_word_id": word.id, "options": [],
            })
        else:
            distractors = (
                db.query(BaseWord, WordTranslation.translation)
                .join(WordTranslation, WordTranslation.base_word_id == BaseWord.id)
                .filter(
                    BaseWord.language_id == word.language_id,
                    BaseWord.id != word.id,
                    WordTranslation.language_id == native_id,
                )
                .order_by(BaseWord.id)
                .limit(2)
                .all()
            )
            option_texts = [word.text] + [w.text for w, _t in distractors]
            if len(option_texts) < 2:
                raise ValueError(
                    f"translationChoice for {word.text!r} needs at least one distractor word with a translation"
                )
            # Deterministic rotation so the correct answer is not always first.
            import hashlib as _hashlib

            rotate = int(_hashlib.sha256(f"{word.id}|{rule.id}".encode()).hexdigest(), 16) % len(option_texts)
            rotated = option_texts[rotate:] + option_texts[:rotate]
            correct_key = chr(ord("a") + rotated.index(word.text))
            items_payload.append({
                "prompt_kind": "translation", "response_kind": "singleChoice",
                "prompt_text": translation, "answer_text": None,
                "prompt_base_word_id": word.id,
                "correct_option_key": correct_key,
                "options": [
                    {"key": chr(ord("a") + i), "text": text}
                    for i, text in enumerate(rotated)
                ],
            })
        content = {
            "kind": kind, "grammar_rule_id": str(rule.id),
            "scenario_step_id": str(step_id), "base_word_id": str(word.id),
            "items": [
                {
                    "prompt_text": it["prompt_text"], "answer_text": it.get("answer_text"),
                    "options": [o["text"] for o in it.get("options", [])],
                }
                for it in items_payload
            ],
        }
    elif kind in ("sentenceGapChoice", "sentenceGapLetters", "correctError"):
        if sentence_generator is None:
            raise ValueError(
                f"{kind} requires a sentence generator; pass sentence_generator "
                "(the endpoint supplies the generative one)"
            )
        target_form, _tw = _form_for_text(db, word, word.text)
        expected_targets = [{
            "part_index": 0, "text": word.text, "base_word": word.text,
            "base_word_id": word.id,
            "word_form_id": target_form.id if target_form else None,
        }]
        # Generate -> normalize -> skeleton -> count, re-asking with a
        # bumped variation seed while the skeleton is at/over the
        # per-target-word cap; checked before any persist_sentence call
        # in all three branches below.
        generated = None
        segments = None
        _last_hash = ""
        _last_text = ""
        _last_count = 0
        for attempt in range(SKELETON_MAX_RETRIES + 1):
            seed = f"{word.text}|{rule.id}|{kind}"
            if attempt > 0:
                seed += f"|retry={attempt}"
            candidate = sentence_generator({
                "kind": kind,
                "word_text": word.text,
                "rule_name": rule.name,
                "target_text": word.text,
                "targets": [{"part_index": 0, "text": word.text, "base_word": word.text}],
                "variation": _variation_for(seed),
                "blueprint_text": blueprint.get("blueprint") or "",
                "avoid_skeletons": _top_skeletons_for_word(db, word.id),
                "skeleton_attempt": attempt,
            })
            if not isinstance(candidate, dict):
                raise ValueError("sentence generator must return a dict")
            cand_segments = _normalize_generated_segments(
                candidate.get("segments"), expected_targets
            )
            _last_hash = skeleton_hash_for_segments(cand_segments)
            _last_text = skeleton_text_for_segments(cand_segments)
            _last_count = _skeleton_count_for_targets(
                db, language_id=word.language_id, skeleton_hash=_last_hash,
                target_word_ids=_target_word_ids(expected_targets, word.id),
            )
            if _last_count < SKELETON_REPEAT_CAP:
                generated = candidate
                segments = cand_segments
                break
        if generated is None or segments is None:
            raise ValueError(
                f"skeleton repeat cap exceeded for word {word.text!r}: "
                f"skeleton {_last_text!r} ({_last_hash}) already used "
                f"{_last_count} time(s) for this target word, "
                f"cap is {SKELETON_REPEAT_CAP}"
            )
        target_positions = [i for i, s in enumerate(segments) if s.get("is_target")]
        if kind == "sentenceGapChoice":
            options = [str(o).strip() for o in (generated.get("options") or [])]
            if len(options) < 2 or len(set(options)) != len(options) or options.count(word.text) != 1:
                raise ValueError(
                    "sentenceGapChoice options must be at least two distinct texts "
                    "including the target exactly once"
                )
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
                classifier=stub_classifier,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            items_payload.append({
                "prompt_kind": "sentence", "response_kind": "singleChoice",
                "prompt_sentence_id": sentence.id,
                "target_segment_id": seg_rows[target_positions[0]].id,
                "correct_option_key": chr(ord("a") + options.index(word.text)),
                "options": [{"key": chr(ord("a") + i), "text": text} for i, text in enumerate(options)],
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template,
                "options": options,
            }
        elif kind == "sentenceGapLetters":
            answer = word.text
            provided = generated.get("answer_text") or generated.get("options")
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
                classifier=stub_classifier,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            items_payload.append({
                "prompt_kind": "sentence", "response_kind": "letterTiles",
                "prompt_sentence_id": sentence.id,
                "target_segment_id": seg_rows[target_positions[0]].id,
                "answer_text": answer,
                "options": [],
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template, "answer_text": answer,
            }
        else:  # correctError
            correct_texts = [s["text"] for s in segments]
            wrong_texts = [str(w).strip() for w in (generated.get("wrong_sentences") or [])]
            if not wrong_texts or len(set(wrong_texts)) != len(wrong_texts):
                raise ValueError("correctError needs at least one distinct wrong sentence")
            for wrong in wrong_texts:
                wrong_tokens = wrong.split()
                if wrong == " ".join(correct_texts) or len(wrong_tokens) != len(correct_texts):
                    raise ValueError("correctError wrong variants must differ from the correct sentence")
                for pos, (wt, ct) in enumerate(zip(wrong_tokens, correct_texts)):
                    if pos not in target_positions and wt != ct:
                        raise ValueError(
                            "correctError wrong variants may differ only in the target segment"
                        )
            sentence, seg_rows, stub_ids = persist_sentence(
                db, language_id=word.language_id,
                word_category_id=rule.word_category_id, grammar_rule_id=rule.id,
                segments=segments,
                classifier=stub_classifier,
            )
            sentences_created += 1
            stubs_created.extend(str(s) for s in stub_ids)
            target_row = seg_rows[target_positions[0]]
            variants = []
            for wrong in wrong_texts:
                wrong_tokens = wrong.split()
                differing = wrong_tokens[target_positions[0]]
                wform, _wb = _form_for_text(db, word, differing)
                variant = SentenceWrongVariant(
                    sentence_id=sentence.id,
                    grammar_rule_id=rule.id,
                    target_segment_id=target_row.id,
                    wrong_word_form_id=wform.id if wform else None,
                    wrong_sentence_text=wrong,
                    reviewed=False,
                )
                db.add(variant)
                variants.append(variant)
            db.flush()
            option_texts = list(wrong_texts)
            import hashlib as _hashlib2

            insert_at = int(_hashlib2.sha256(f"{word.id}|{rule.id}|correct".encode()).hexdigest(), 16) % (len(option_texts) + 1)
            option_texts.insert(insert_at, sentence.template)
            options_payload = []
            for i, text in enumerate(option_texts):
                if text == sentence.template:
                    options_payload.append({
                        "key": chr(ord("a") + i), "text": text,
                        "sentence_id": sentence.id, "wrong_variant_id": None,
                    })
                else:
                    variant = variants[wrong_texts.index(text)]
                    options_payload.append({
                        "key": chr(ord("a") + i), "text": text,
                        "sentence_id": None, "wrong_variant_id": variant.id,
                    })
            items_payload.append({
                "prompt_kind": "sentenceChoice", "response_kind": "selectSentence",
                "correct_sentence_id": sentence.id,
                "target_segment_id": target_row.id,
                "correct_option_key": chr(ord("a") + insert_at),
                "options": options_payload,
            })
            content = {
                "kind": kind, "grammar_rule_id": str(rule.id),
                "scenario_step_id": str(step_id), "base_word_id": str(word.id),
                "sentence": sentence.template, "wrong_sentences": wrong_texts,
            }
    else:
        raise ValueError(f"item writer does not support kind {kind!r}")

    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        db.rollback()
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": 0,
        }
    # P2 second chance: identical content under a different step reuses
    # (translation kinds duplicated per step otherwise). Rollback drops
    # any sentence persisted above for this call.
    identical_item = _find_identical_item_exercise(
        db, word, rule, kind, _item_dedupe_key(content)
    )
    if identical_item is not None:
        db.rollback()
        return {
            "created": False,
            "exercise_id": str(identical_item.id),
            "status": identical_item.status,
            "content_hash": identical_item.content_hash,
            "cells": 0,
        }

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=f"{word.text} — {rule.name}",
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    try:
        db.flush()
        for pos, pair in enumerate(pairs_payload):
            db.add(ExercisePair(
                exercise_id=exercise.id, position=pos,
                base_word_id=pair["base_word_id"], word_form_id=pair["word_form_id"],
                word_snapshot=pair["word_snapshot"],
                translation_snapshot=pair["translation_snapshot"],
            ))
        for pos, item in enumerate(items_payload):
            row = ExerciseItem(
                exercise_id=exercise.id, position=pos,
                prompt_kind=item["prompt_kind"], response_kind=item["response_kind"],
                correct_option_key=item.get("correct_option_key"),
                answer_text=item.get("answer_text"),
                prompt_text=item.get("prompt_text"),
                prompt_base_word_id=item.get("prompt_base_word_id"),
                prompt_sentence_id=item.get("prompt_sentence_id"),
                target_segment_id=item.get("target_segment_id"),
                correct_sentence_id=item.get("correct_sentence_id"),
            )
            db.add(row)
            db.flush()
            for opos, option in enumerate(item.get("options") or []):
                opt_form, opt_word = (None, None)
                if option.get("sentence_id") is None and option.get("wrong_variant_id") is None:
                    opt_form, opt_word = _form_for_text(db, word, option["text"])
                db.add(ExerciseItemOption(
                    item_id=row.id, position=opos, option_key=option["key"],
                    text=option["text"],
                    base_word_id=opt_word.id if opt_word else None,
                    word_form_id=opt_form.id if opt_form else None,
                    sentence_id=option.get("sentence_id"),
                    wrong_variant_id=option.get("wrong_variant_id"),
                ))
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": 0,
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": 0,
        "items": len(items_payload),
        "pairs": len(pairs_payload),
        "sentences_created": sentences_created,
        "stubs_created": stubs_created,
    }


def write_table_exercise(
    db: Session,
    word: BaseWord,
    rule: GrammarRule,
    *,
    blueprint_index: int,
    step_id: uuid.UUID,
    sentence_generator=None,
    stub_classifier=None,
) -> dict:
    """Write (or reuse) one draft exercise for word x rule x step.

    Dispatches by blueprint kind (Phase 4): table-family kinds assemble
    paradigm cells (compound rules from ordered parts); sentence kinds
    additionally persist sentences/segments/blanks with stub creation;
    item kinds persist items/options/pairs (gap/correctError content is
    generative, translation kinds are deterministic)."""
    template_row = (
        db.query(GrammarRuleExerciseTemplate)
        .filter_by(grammar_rule_id=rule.id)
        .one_or_none()
    )
    if template_row is None:
        raise LookupError(f"rule {rule.name!r} has no exercise template")
    blueprints = (template_row.template or {}).get("exercise_blueprints") or []
    if not (0 <= blueprint_index < len(blueprints)):
        raise ValueError(f"blueprint_index {blueprint_index} out of range")
    blueprint = blueprints[blueprint_index]
    kind = blueprint.get("kind")
    if kind in ITEM_KINDS:
        return _write_item_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator, stub_classifier=stub_classifier,
        )
    if _rule_is_multiword_construction(db, rule.id):
        # Multiword cells ("he corrido") are assembled from ordered
        # single-token parts, each part a form of its own word (plan §8).
        if kind not in ("table", "wordTransformation", *SENTENCE_TABLE_KINDS):
            raise ValueError(
                f"compound writer supports kinds 'table'/'wordTransformation'/"
                f"'sentenceTransformation'/'variantSelection', blueprint is {kind!r}"
            )
        return _write_compound_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator, stub_classifier=stub_classifier,
        )
    if kind in SENTENCE_TABLE_KINDS:
        return _write_sentence_table_exercise(
            db, word, rule, blueprint, step_id=step_id,
            template_row=template_row, sentence_generator=sentence_generator, stub_classifier=stub_classifier,
        )
    if kind not in ("table", "wordTransformation"):
        raise ValueError(f"writer does not support blueprint kind {kind!r}")

    assignment = (
        db.query(WordRuleAssignment)
        .filter_by(base_word_id=word.id, grammar_rule_id=rule.id)
        .one_or_none()
    )
    if assignment is None:
        raise LookupError(
            f"no WordRuleAssignment for {word.text!r} x {rule.name!r}; run ensure-paradigms first"
        )

    rows = _resolve_rows(db, rule.id, blueprint)
    forms = {
        f.grammar_rule_row_id: f
        for f in db.query(WordForm)
        .filter_by(word_rule_assignment_id=assignment.id)
        .all()
    }

    # Composite words (agent decomposition): cells are clitic + stem form
    # as separate parts, never the composite word's own stored form alone.
    # Composite assignments stay form-less (except enclitic imperatives),
    # so completeness is judged on stem forms too.
    _decomp_simple = cached_decomposition(db, word)
    _stem_simple = _stem_word_for(db, word, _decomp_simple) if _decomp_simple else None
    stem_forms: dict = {}
    if _stem_simple is not None:
        _stem_assignment_all = (
            db.query(WordRuleAssignment)
            .filter_by(base_word_id=_stem_simple.id, grammar_rule_id=rule.id)
            .one_or_none()
        )
        if _stem_assignment_all is not None:
            stem_forms = {
                f.grammar_rule_row_id: f
                for f in db.query(WordForm)
                .filter_by(word_rule_assignment_id=_stem_assignment_all.id)
                .all()
            }
    # Example-row blueprints (noun plurals: rows are example lexemes, not
    # this word's paradigm cells): write only the row(s) targeting this
    # word (single-target-cell) instead of demanding a form per example
    # row. No match (paradigm blueprint) keeps every row as before.
    _matched = _example_row_target_indexes(
        db, blueprint, rows, word, set(forms) | set(stem_forms)
    )
    _example_row_filtered = bool(_matched and len(_matched) < len(rows))
    if _example_row_filtered:
        rows = [rows[i] for i in _matched]

    _example_table = (blueprint.get("example") or {}).get("table") or {}
    _example_cells = _example_table.get("cells") or []
    _blueprint_has_pronoun_part = any(
        isinstance(part, dict) and part.get("role") == "pronoun"
        for cell_column in _example_cells if isinstance(cell_column, list)
        for cell in cell_column if isinstance(cell, dict)
        for slot in (cell.get("slots") or []) if isinstance(slot, dict)
        for part in (slot.get("parts") or [])
    )

    missing = [
        r.label for r in rows if r.id not in forms and r.id not in stem_forms
    ]
    if missing:
        raise ValueError(f"incomplete paradigm for {word.text!r}: no form for rows {missing}")

    def _simple_cell(row, form):
        if _stem_simple is not None:
            clitic = clitic_for_label(_decomp_simple, row.label, get_profile(db, word.language_id))
            stem_assignment = (
                db.query(WordRuleAssignment)
                .filter_by(base_word_id=_stem_simple.id, grammar_rule_id=rule.id)
                .one_or_none()
            )
            stem_form = (
                db.query(WordForm)
                .filter_by(
                    word_rule_assignment_id=stem_assignment.id,
                    grammar_rule_row_id=row.id,
                )
                .first()
                if stem_assignment
                else None
            )
            if clitic and stem_form and _blueprint_has_pronoun_part:
                return f"{clitic} {stem_form.form}", stem_form, _stem_simple, clitic
        return form.form, form, word, None

    # wordTransformation cells carry one transformation part per cell
    # (role/mode from the blueprint example's first slot part when present).
    part_role, part_mode = "form", "transformation"
    if kind == "wordTransformation":
        example_cells = ((blueprint.get("example") or {}).get("table") or {}).get("cells") or []
        _fc = (
            example_cells[0][0]
            if example_cells and isinstance(example_cells[0], list) and example_cells[0]
            and isinstance(example_cells[0][0], dict)
            else None
        )
        first_slots = (_fc.get("slots") or []) if _fc else []
        first_parts = (first_slots[0].get("parts") or []) if first_slots else []
        if first_parts and isinstance(first_parts[0], dict):
            part_role = first_parts[0].get("role") or part_role
            part_mode = first_parts[0].get("mode") or part_mode

    content = {
        "kind": kind,
        "grammar_rule_id": str(rule.id),
        "scenario_step_id": str(step_id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "rows": [
            {
                "grammar_rule_row_id": str(row.id),
                "label": row.label,
                "value": _simple_cell(row, forms.get(row.id) or stem_forms[row.id])[0],
                "word_form_id": str(_simple_cell(row, forms.get(row.id) or stem_forms[row.id])[1].id),
            }
            for row in rows
        ],
    }
    content_hash = compute_content_hash(content)
    existing = (
        db.query(Exercise)
        .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
        .one_or_none()
    )
    if existing is not None:
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(rows),
        }

    def _simple_signature_specs():
        specs = []
        for row in rows:
            form = forms.get(row.id) or stem_forms[row.id]
            cell_value, main_form, _main_word, clitic = _simple_cell(row, form)
            if clitic:
                parts = [
                    (0, "pronoun", clitic, ()),
                    (1, part_role, main_form.form, ()),
                ]
            elif kind == "wordTransformation":
                parts = [(0, part_role, form.form, ())]
            else:
                parts = []
            row_key = (
                ("label", word.text)
                if _example_row_filtered and (row.label or "").casefold() != word.text.casefold()
                else ("row", str(row.id))
            )
            specs.append((row_key, cell_value, parts))
        return specs

    identical = _find_identical_table_exercise(
        db, rule.id, kind, step_id,
        _resolved_table_signature(word, _simple_signature_specs()),
    )
    if identical is not None:
        return {
            "created": False,
            "exercise_id": str(identical.id),
            "status": identical.status,
            "content_hash": identical.content_hash,
            "cells": len(rows),
        }

    max_position = (
        db.query(Exercise.position)
        .filter_by(scenario_step_id=step_id)
        .order_by(Exercise.position.desc())
        .first()
    )
    title = f"{word.text} — {rule.name}"
    exercise = Exercise(
        grammar_rule_id=rule.id,
        scenario_step_id=step_id,
        kind=kind,
        title=title,
        position=(max_position[0] + 1) if max_position else 0,
        status="draft",
        source_template_version=template_row.version,
        content_hash=content_hash,
    )
    db.add(exercise)
    try:
        db.flush()
        row_axes = []
        for index, row in enumerate(rows):
            # Example-row filtered rows may belong to another lexeme's
            # GrammarRuleRow (mesa's form stored at the 'libro' row): label
            # the axis with this word instead of showing the wrong lexeme.
            if _example_row_filtered and (row.label or "").casefold() != word.text.casefold():
                axis = ExerciseAxis(
                    exercise_id=exercise.id,
                    side="row",
                    position=index,
                    label=word.text,
                )
            else:
                axis = ExerciseAxis(
                    exercise_id=exercise.id,
                    side="row",
                    position=index,
                    grammar_rule_row_id=row.id,
                )
            db.add(axis)
            row_axes.append(axis)
        column_axis = ExerciseAxis(
            exercise_id=exercise.id, side="column", position=0, base_word_id=word.id
        )
        db.add(column_axis)
        db.flush()
        for axis, row in zip(row_axes, rows):
            form = forms.get(row.id) or stem_forms[row.id]
            cell_value, main_form, main_word, clitic = _simple_cell(row, form)
            cell = ExerciseTableCell(
                exercise_id=exercise.id,
                row_axis_id=axis.id,
                column_axis_id=column_axis.id,
                word_form_id=main_form.id,
                base_word_id=word.id,
                value=cell_value,
            )
            db.add(cell)
            if clitic:
                db.flush()
                token_word, token_form = _token_word_and_form(db, word, clitic)
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=0,
                    role="pronoun",
                    mode="selection",
                    value=clitic,
                    word_form_id=token_form.id if token_form else None,
                    base_word_id=token_word.id if token_word else None,
                ))
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=1,
                    role=part_role,
                    mode=part_mode,
                    value=main_form.form,
                    word_form_id=main_form.id,
                    base_word_id=main_word.id,
                ))
            elif kind == "wordTransformation":
                db.flush()
                db.add(ExerciseTableCellPart(
                    cell_id=cell.id,
                    part_index=0,
                    role=part_role,
                    mode=part_mode,
                    value=form.form,
                    word_form_id=form.id,
                    base_word_id=word.id,
                ))
        db.commit()
    except IntegrityError:
        db.rollback()  # concurrent writer won the unique race: reuse its row
        existing = (
            db.query(Exercise)
            .filter_by(grammar_rule_id=rule.id, kind=kind, content_hash=content_hash)
            .one_or_none()
        )
        if existing is None:
            raise
        return {
            "created": False,
            "exercise_id": str(existing.id),
            "status": existing.status,
            "content_hash": content_hash,
            "cells": len(rows),
        }
    db.refresh(exercise)
    return {
        "created": True,
        "exercise_id": str(exercise.id),
        "status": exercise.status,
        "title": exercise.title,
        "position": exercise.position,
        "content_hash": content_hash,
        "cells": len(rows),
    }


def write_chosen_table_exercises(
    db: Session, word: BaseWord, chosen: list[dict], *, forms_generator=None,
    sentence_generator=None,
    stub_classifier=None,
) -> dict:
    """Write/reuse draft exercises for every chosen supported triple.

    Supports all Phase 3+4 kinds (WRITER_KINDS). Per-triple failures (no
    assignment yet, incomplete paradigm, missing generator/translation)
    are reported, not fatal — the batch continues with the rest.
    Multiword-construction triples first ensure their parts in the
    background (auxiliary forms + this word's own token), then assemble.
    Sentence-bearing triples persist sentences and create depth-1 stubs
    for missing segment words (§7.2); created exercise dicts carry
    `stubs_created` word ids.
    """
    if forms_generator is None:
        from services.word_light_generation import make_generative_forms_generator

        language = db.get(Language, word.language_id)
        forms_generator = make_generative_forms_generator(
            target_language_name=(language.name if language else "") or "the target language"
        )
    created: list[dict] = []
    reused: list[dict] = []
    errors: list[dict] = []
    seen: set[tuple[str, int, str]] = set()
    prerequisites_done: set[str] = set()
    for entry in chosen:
        if entry.get("kind") not in WRITER_KINDS:
            continue
        triple = (
            str(entry.get("grammar_rule_id")),
            int(entry.get("blueprint_index") or 0),
            str(entry.get("step_id")),
        )
        if triple in seen:
            continue
        seen.add(triple)
        rule_id, blueprint_index, step_id = triple
        try:
            rule = db.get(GrammarRule, uuid.UUID(rule_id))
            if rule is None:
                raise LookupError(f"grammar rule {rule_id} not found")
            if rule_id not in prerequisites_done and _rule_is_multiword_construction(db, rule.id):
                # Background: ensure auxiliary + own-token forms first,
                # then assemble this compound exercise from ordered parts.
                prerequisites_done.add(rule_id)
                _ensure_multiword_prerequisites(db, word, rule, forms_generator)
            result = write_table_exercise(
                db, word, rule,
                blueprint_index=blueprint_index, step_id=uuid.UUID(step_id),
                sentence_generator=sentence_generator, stub_classifier=stub_classifier,
            )
        except (LookupError, ValueError) as exc:
            # Roll back any partially inserted rows for this triple (e.g.
            # a sentence validated after the exercise row was flushed) so
            # the rest of the batch starts clean. Completed triples are
            # already committed per-exercise.
            db.rollback()
            errors.append({
                "grammar_rule_id": rule_id,
                "blueprint_index": blueprint_index,
                "step_id": step_id,
                "error": str(exc)[:300],
            })
            continue
        (created if result["created"] else reused).append(result)
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "triples_considered": len(seen),
        "created": created,
        "reused": reused,
        "errors": errors,
    }


def _linked_exercise_ids(db: Session, word_id) -> list:
    """All exercises linked to a word (see services/exercise_linkage.py)."""
    from services.exercise_linkage import linked_exercise_ids

    return linked_exercise_ids(db, word_id)


def list_word_exercises(db: Session, word: BaseWord) -> dict:
    """Step-5 whole-draft preview, list half: every exercise (draft or
    approved) whose column axis is this word, cheap summary rows only —
    per-exercise cell/part detail is fetched lazily by
    get_word_exercise_detail so list payloads stay small.

    Ordered by rule name, then scenario-step position, then title.
    """
    from sqlalchemy import func

    linked_ids = _linked_exercise_ids(db, word.id)
    rows = (
        db.query(Exercise, GrammarRule.name)
        .join(GrammarRule, GrammarRule.id == Exercise.grammar_rule_id)
        .filter(Exercise.id.in_(linked_ids))
        .order_by(GrammarRule.name, Exercise.position, Exercise.title, Exercise.id)
        .all()
    ) if linked_ids else []
    exercise_ids = [exercise.id for exercise, _name in rows]
    counts_by_exercise = {}
    mixed_by_exercise: dict = {}
    if exercise_ids:
        counts_by_exercise = {
            eid: count
            for eid, count in db.query(
                ExerciseTableCell.exercise_id, func.count(ExerciseTableCell.id)
            )
            .filter(ExerciseTableCell.exercise_id.in_(exercise_ids))
            .group_by(ExerciseTableCell.exercise_id)
            .all()
        }
        # Mixed marker per exercise (same derivation as the detail view):
        # first cell whose parts mix practice modes, labelled in part order.
        modes_by_cell: dict = {}
        for eid, cell_id, mode in (
            db.query(
                ExerciseTableCell.exercise_id,
                ExerciseTableCellPart.cell_id,
                ExerciseTableCellPart.mode,
            )
            .join(
                ExerciseTableCellPart,
                ExerciseTableCellPart.cell_id == ExerciseTableCell.id,
            )
            .filter(ExerciseTableCell.exercise_id.in_(exercise_ids))
            .order_by(
                ExerciseTableCell.exercise_id,
                ExerciseTableCellPart.cell_id,
                ExerciseTableCellPart.part_index,
            )
            .all()
        ):
            if mode:
                modes_by_cell.setdefault((eid, cell_id), []).append(mode)
        for (eid, _cell_id), modes in modes_by_cell.items():
            if eid not in mixed_by_exercise and len(modes) >= 2 and len(set(modes)) > 1:
                mixed_by_exercise[eid] = f"mixed ({' + '.join(modes)})"
    return {
        "base_word_id": str(word.id),
        "word_text": word.text,
        "exercises": [
            {
                "exercise_id": str(exercise.id),
                "grammar_rule_id": str(exercise.grammar_rule_id),
                "rule_name": rule_name,
                "kind": exercise.kind,
                "mixed_label": mixed_by_exercise.get(exercise.id),
                "status": exercise.status,
                "title": exercise.title,
                "scenario_step_id": str(exercise.scenario_step_id),
                "position": exercise.position,
                "cell_count": counts_by_exercise.get(exercise.id, 0),
            }
            for exercise, rule_name in rows
        ],
    }


def get_word_exercise_detail(
    db: Session, word: BaseWord, exercise_id: uuid.UUID
) -> dict:
    """Step-5 whole-draft preview, detail half: one exercise linked to this
    word (column axis), as ordered rows x columns x cell parts.

    Rows follow row-axis position (label from the linked GrammarRuleRow,
    else the axis label); cells follow column-axis position; parts follow
    part_index and carry role/mode/value plus the owning word/form ids
    and the owning word's text when known. Raises LookupError when the
    exercise does not exist or is not linked to this word.
    """
    linked = exercise_id in _linked_exercise_ids(db, word.id)
    exercise = db.get(Exercise, exercise_id) if linked else None
    if exercise is None:
        raise LookupError(
            f"exercise {exercise_id} not found for word {word.text!r}"
        )
    rule = db.get(GrammarRule, exercise.grammar_rule_id)

    row_axes = (
        db.query(ExerciseAxis)
        .filter_by(exercise_id=exercise.id, side="row")
        .order_by(ExerciseAxis.position)
        .all()
    )
    column_axes = (
        db.query(ExerciseAxis)
        .filter_by(exercise_id=exercise.id, side="column")
        .order_by(ExerciseAxis.position)
        .all()
    )
    cells = (
        db.query(ExerciseTableCell)
        .filter_by(exercise_id=exercise.id)
        .all()
    )
    cells_by_pair = {(c.row_axis_id, c.column_axis_id): c for c in cells}
    parts_by_cell: dict = {}
    word_text_by_id: dict = {}
    if cells:
        parts = (
            db.query(ExerciseTableCellPart)
            .filter(ExerciseTableCellPart.cell_id.in_([c.id for c in cells]))
            .order_by(ExerciseTableCellPart.cell_id, ExerciseTableCellPart.part_index)
            .all()
        )
        for part in parts:
            parts_by_cell.setdefault(part.cell_id, []).append(part)
            if part.base_word_id is not None:
                word_text_by_id.setdefault(part.base_word_id, None)
        for wid in [wid for wid, text in word_text_by_id.items() if text is None]:
            owner = db.get(BaseWord, wid)
            word_text_by_id[wid] = owner.text if owner else None

    def _part_payload(part) -> dict:
        return {
            "part_index": part.part_index,
            "role": part.role,
            "mode": part.mode,
            "value": part.value,
            "word_form_id": str(part.word_form_id) if part.word_form_id else None,
            "base_word_id": str(part.base_word_id) if part.base_word_id else None,
            "base_word_text": word_text_by_id.get(part.base_word_id)
            if part.base_word_id
            else None,
            "source_kind": part.source_kind,
        }

    columns = []
    for axis in column_axes:
        owner = db.get(BaseWord, axis.base_word_id) if axis.base_word_id else None
        columns.append(
            {
                "column_axis_id": str(axis.id),
                "position": axis.position,
                "label": axis.label,
                "base_word_id": str(axis.base_word_id) if axis.base_word_id else None,
                "base_word_text": owner.text if owner else None,
            }
        )

    from models.sentences import Sentence as _SentenceModel

    sentence_by_cell = {
        str(cid): tmpl
        for cid, tmpl in db.query(
            ExerciseTableCellSentence.cell_id, _SentenceModel.template
        )
        .join(_SentenceModel, _SentenceModel.id == ExerciseTableCellSentence.sentence_id)
        .filter(
            ExerciseTableCellSentence.cell_id.in_([c.id for c in cells])
        )
        .all()
    } if cells else {}

    rows_out = []
    for axis in row_axes:
        rule_row = (
            db.get(GrammarRuleRow, axis.grammar_rule_row_id)
            if axis.grammar_rule_row_id
            else None
        )
        row_cells = []
        for column_axis in column_axes:
            cell = cells_by_pair.get((axis.id, column_axis.id))
            if cell is None:
                row_cells.append(
                    {
                        "column_axis_id": str(column_axis.id),
                        "cell_id": None,
                        "value": None,
                        "word_form_id": None,
                        "base_word_id": None,
                        "parts": [],
                    }
                )
                continue
            row_cells.append(
                {
                    "column_axis_id": str(column_axis.id),
                    "cell_id": str(cell.id),
                    "translation": cell.translation,
                    "value": cell.value,
                    "word_form_id": str(cell.word_form_id) if cell.word_form_id else None,
                    "base_word_id": str(cell.base_word_id) if cell.base_word_id else None,
                    "sentence": sentence_by_cell.get(str(cell.id)),
                    "parts": [
                        _part_payload(p) for p in parts_by_cell.get(cell.id, [])
                    ],
                }
            )
        rows_out.append(
            {
                "row_axis_id": str(axis.id),
                "position": axis.position,
                "label": (rule_row.label if rule_row else axis.label),
                "grammar_rule_row_id": str(axis.grammar_rule_row_id)
                if axis.grammar_rule_row_id
                else None,
                "cells": row_cells,
            }
        )

    # Item-family payloads (gap/correctError/translations): items with
    # their sentence/options and translation-match pairs.
    from models.sentence_segments import SentenceSegment as _Segment
    from models.sentences import Sentence as _Sentence

    items_out = []
    for item in (
        db.query(ExerciseItem)
        .filter_by(exercise_id=exercise.id)
        .order_by(ExerciseItem.position)
        .all()
    ):
        sentence_text = None
        for sid in (item.prompt_sentence_id, item.correct_sentence_id):
            if sid:
                sent = db.get(_Sentence, sid)
                sentence_text = sent.template if sent else sentence_text
                break
        target_text = None
        if item.target_segment_id:
            seg = db.get(_Segment, item.target_segment_id)
            target_text = seg.text if seg else None
        options_out = []
        for opt in (
            db.query(ExerciseItemOption)
            .filter_by(item_id=item.id)
            .order_by(ExerciseItemOption.position)
            .all()
        ):
            display = opt.text
            if opt.sentence_id:
                sent = db.get(_Sentence, opt.sentence_id)
                display = sent.template if sent else display
            elif opt.wrong_variant_id:
                variant = db.get(SentenceWrongVariant, opt.wrong_variant_id)
                display = variant.wrong_sentence_text if variant else display
            options_out.append({
                "key": opt.option_key, "text": display,
                "is_correct": opt.option_key == item.correct_option_key,
            })
        items_out.append({
            "item_id": str(item.id),
            "position": item.position,
            "prompt_kind": item.prompt_kind,
            "response_kind": item.response_kind,
            "prompt_text": item.prompt_text,
            "sentence": sentence_text,
            "target_text": target_text,
            "answer_text": item.answer_text,
            "correct_option_key": item.correct_option_key,
            "options": options_out,
        })
    pairs_out = [
        {
            "position": pair.position,
            "word_snapshot": pair.word_snapshot,
            "translation_snapshot": pair.translation_snapshot,
        }
        for pair in (
            db.query(ExercisePair)
            .filter_by(exercise_id=exercise.id)
            .order_by(ExercisePair.position)
            .all()
        )
    ]

    # Mixed marker: first cell whose parts mix practice modes, labelled
    # in part order, e.g. "mixed (selection + transformation +
    # transformation)" for pronoun + auxiliary + participle cells.
    mixed_label = None
    for row in rows_out:
        for cell in row["cells"]:
            modes = [p["mode"] for p in cell["parts"] if p.get("mode")]
            if len(modes) >= 2 and len(set(modes)) > 1:
                mixed_label = f"mixed ({' + '.join(modes)})"
                break
        if mixed_label:
            break

    return {
        "exercise_id": str(exercise.id),
        "base_word_id": str(word.id),
        "word_text": word.text,
        "grammar_rule_id": str(exercise.grammar_rule_id),
        "rule_name": rule.name if rule else None,
        "kind": exercise.kind,
        "status": exercise.status,
        "mixed_label": mixed_label,
        "title": exercise.title,
        "scenario_step_id": str(exercise.scenario_step_id),
        "position": exercise.position,
        "columns": columns,
        "rows": rows_out,
        "items": items_out,
        "pairs": pairs_out,
    }


def approve_word_drafts(db: Session, word_id: uuid.UUID) -> dict:
    """Approve all draft exercises linked to this word (column axis for
    table-family; pairs/items/sentence segments for item-family)."""
    linked_ids = _linked_exercise_ids(db, word_id)
    exercise_ids = [
        row[0]
        for row in db.query(Exercise.id)
        .filter(Exercise.id.in_(linked_ids), Exercise.status == "draft")
        .all()
    ] if linked_ids else []
    outcome = approve_exercises(db, exercise_ids)
    return {"base_word_id": str(word_id), **outcome}


def approve_exercises(db: Session, exercise_ids: list[uuid.UUID]) -> dict:
    """Bulk-approve draft exercises (generate-then-review-all-drafts, §12 Q6)."""
    approved: list[str] = []
    already_approved: list[str] = []
    not_found: list[str] = []
    for exercise_id in dict.fromkeys(exercise_ids):
        exercise = db.get(Exercise, exercise_id)
        if exercise is None:
            not_found.append(str(exercise_id))
        elif exercise.status == "approved":
            already_approved.append(str(exercise_id))
        elif exercise.status == "draft":
            exercise.status = "approved"
            approved.append(str(exercise_id))
        else:
            not_found.append(str(exercise_id))
    db.commit()
    return {
        "approved": approved,
        "already_approved": already_approved,
        "not_found": not_found,
    }
