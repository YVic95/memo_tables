"""Sentence persistence with bare-minimum stub creation (plan §7.2, Phase 4).

Persisting a generated sentence materializes one `SentenceSegment` per
token, and every segment needs a `BaseWord`. Missing segment lemmas become
depth-1 stubs (§7.4 anti-spiral): a bare BaseWord row plus a queued
`sentence_stub` word task — no forms, assignments, or generation. Existing
words are linked as-is. The caller owns the transaction (commit=False
throughout; flush only).

Limited sub-path (§7.2 step 4): a missing lemma that is a known LIGHT-class
seed-inventory token (e.g. `la` -> article; seed inventories are disjoint
across categories, so membership is a deterministic category) is filed
under that LIGHT category — overriding the rule-category guess — and, when
exactly one covering rule exists for that category+language, assigned to
it immediately (assignment only: no forms, no translation, no LLM). The
stub task stays `pending`/`needs_review` with `suggested_rule_id` set, so
the later full run still picks it up.
"""

import uuid

from sqlalchemy.orm import Session

from crud.table_data import get_or_create_base_word, get_or_create_word_rule_assignment
from crud.word_tasks import get_or_create_task
from models.base_words import BaseWord
from models.grammar_rules import GrammarRule
from models.language import Language
from models.sentence_segments import SentenceSegment
from models.sentences import Sentence
from models.word_categories import WordCategory

_TRAILING_PUNCT = ".,:;!?()"


def _light_seed_category_slug(db: Session, language_id: uuid.UUID, lemma: str) -> tuple[str | None, uuid.UUID | None]:
    """(slug, category_id) if `lemma` is a known LIGHT seed-inventory token
    for the language (§7.2 step 4), else (None, None). Deterministic only:
    languages/categories without a seed inventory never match, and the
    category row must exist in the DB."""
    from graphs.category_table_config import is_light_class_slug
    from services.closed_class_inventories import SEED_INVENTORIES

    language = db.get(Language, language_id)
    if language is None:
        return None, None
    folded = lemma.casefold()
    for slug, tokens in SEED_INVENTORIES.get(language.code, {}).items():
        if folded not in tokens or not is_light_class_slug(slug):
            continue
        category = db.query(WordCategory).filter_by(slug=slug).first()
        if category is not None:
            return slug, category.id
    return None, None


def _sentence_row_position(db: Session, grammar_rule_id: uuid.UUID) -> int:
    count = (
        db.query(Sentence.id)
        .filter_by(grammar_rule_id=grammar_rule_id)
        .count()
    )
    return count


def ensure_segment_base_word(
    db: Session,
    *,
    language_id: uuid.UUID,
    lemma: str,
    surface: str | None = None,
    category_slug: str | None = None,
    suggested_category_id: uuid.UUID | None = None,
    reason: str | None = None,
) -> tuple[BaseWord, bool]:
    """Resolve a segment lemma to a BaseWord, creating a depth-1 stub when
    missing. Returns (word, created_stub). Lookup is by (language, lemma)
    across categories first (segment lemmas come from generated content,
    not a lemmatizer — plan §7.2 step 1)."""
    lemma = (lemma or "").strip()
    if not lemma:
        raise ValueError("segment lemma must be non-empty")
    existing = (
        db.query(BaseWord)
        .filter_by(language_id=language_id, text=lemma)
        .order_by(BaseWord.id)
        .first()
    )
    if existing is not None:
        return existing, False

    # §7.2 step 4 sub-path trigger: known LIGHT seed-inventory membership
    # deterministically wins over the guessed category (seeds are disjoint
    # across categories). Otherwise the generator's category_slug, else
    # the caller's suggested category (usually the rule's), stands.
    seed_slug, seed_category_id = _light_seed_category_slug(db, language_id, lemma)

    category_id = suggested_category_id
    if category_slug:
        category = (
            db.query(WordCategory).filter_by(slug=category_slug.strip()).first()
        )
        if category is not None:
            category_id = category.id
    if seed_category_id is not None:
        category_id = seed_category_id
    if category_id is None:
        raise ValueError(
            f"no category guess available for sentence segment lemma {lemma!r}"
        )

    # The lookup above missed for every category, so this creates a new
    # stub word (§7.2 step 3): bare minimum only — no forms or exercises;
    # depth=1 queued task for later processing (§7.4). The step-4
    # exception: a LIGHT seed token with exactly one covering rule is
    # assigned to it now (deterministic, decider-free — multi-rule
    # categories get no assignment); the task stays pending/needs_review.
    word = get_or_create_base_word(
        db, lemma, language_id, category_id, commit=False
    )
    suggested_rule_id = None
    light_assignment = None
    if seed_slug is not None:
        from services.closed_class_inventories import (
            _assign_covering_rule,
            _rules_for_category,
        )

        rule = _assign_covering_rule(
            db,
            lemma,
            _rules_for_category(db, category_id, language_id),
            decider=None,
            state_extra={"category": seed_slug},
        )
        light_assignment = {
            "category_slug": seed_slug,
            "rule_id": str(rule.id) if rule else None,
        }
        if rule is not None:
            get_or_create_word_rule_assignment(db, word.id, rule.id, commit=False)
            suggested_rule_id = rule.id
    details = {
        "needs_review": True,
        "surface": surface or lemma,
        "source": reason,
    }
    if light_assignment is not None:
        details["light_assignment"] = light_assignment
    get_or_create_task(
        db,
        word.id,
        "sentence_stub",
        depth=1,
        reason=reason or f"sentence segment {surface or lemma!r}",
        suggested_category_id=category_id,
        suggested_rule_id=suggested_rule_id,
        details=details,
        commit=False,
    )
    return word, True


def persist_sentence(
    db: Session,
    *,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID,
    grammar_rule_id: uuid.UUID,
    segments: list[dict],
    template: str | None = None,
) -> tuple[Sentence, list[SentenceSegment], list[uuid.UUID]]:
    """Insert one Sentence + its segments (stub-creating missing lemmas).

    Each segment dict: {text, base_word (lemma, optional), base_word_id
    (optional), word_form_id (optional), category_slug (optional)}.
    Returns (sentence, segment_rows, stub_word_ids_created).
    """
    if not segments:
        raise ValueError("sentence needs at least one segment")
    rule = db.get(GrammarRule, grammar_rule_id)
    sentence = Sentence(
        template=template
        or " ".join(str(seg.get("text", "")).strip() for seg in segments),
        language_id=language_id,
        word_category_id=word_category_id,
        grammar_rule_id=grammar_rule_id,
        row_position=_sentence_row_position(db, grammar_rule_id),
    )
    db.add(sentence)
    db.flush()

    stub_ids: list[uuid.UUID] = []
    rows: list[SentenceSegment] = []
    for position, seg in enumerate(segments):
        text = str(seg.get("text") or "").strip()
        if not text:
            raise ValueError("sentence segment text must be non-empty")
        base_word_id = seg.get("base_word_id")
        if base_word_id is not None:
            if db.get(BaseWord, base_word_id) is None:
                raise ValueError(f"segment base_word_id {base_word_id} not found")
        else:
            lemma = (
                str(seg.get("base_word") or "").strip()
                or text.strip(_TRAILING_PUNCT)
            )
            word, created = ensure_segment_base_word(
                db,
                language_id=language_id,
                lemma=lemma,
                surface=text,
                category_slug=seg.get("category_slug"),
                suggested_category_id=word_category_id,
                reason=f"sentence for rule {rule.name if rule else grammar_rule_id}: {sentence.template}",
            )
            base_word_id = word.id
            if created:
                stub_ids.append(word.id)
        row = SentenceSegment(
            sentence_id=sentence.id,
            position=position,
            text=text,
            base_word_id=base_word_id,
            word_form_id=seg.get("word_form_id"),
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return sentence, rows, stub_ids
