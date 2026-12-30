"""Deterministic word lookup for ingestion (plan §6 Steps 1-2, §11.4).

No LLM calls: normalization, exact/homograph/as-form lookup, accent-folded
suggestions, and the derived completeness predicate. Lemma-first resolution
(§11.4) is supported via an injectable `lemmatize` callable — the caller
wires the generative lemmatizer in a later slice; classification never runs
on an inflected form because this lookup resolves the lemma first.

Outcomes: EXISTS_COMPLETE, EXISTS_STUB (any unfinished word: open task or
missing pieces — the UI treats both identically, §6 Step 0B),
EXISTS_AS_FORM, AMBIGUOUS, NOT_FOUND, MULTI_WORD.
"""

import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from graphs.category_table_config import is_light_class_slug
from models.base_words import BaseWord
from models.grammar_rules import GrammarRule
from models.word_categories import WordCategory
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from models.word_tasks import WORD_TASK_OPEN_STATUSES, WordTask
from models.word_translations import WordTranslation

EXISTS_COMPLETE = "EXISTS_COMPLETE"
EXISTS_STUB = "EXISTS_STUB"
EXISTS_AS_FORM = "EXISTS_AS_FORM"
AMBIGUOUS = "AMBIGUOUS"
NOT_FOUND = "NOT_FOUND"
MULTI_WORD = "MULTI_WORD"


def normalize_display(text: str) -> str:
    """NFC + trim + collapse internal whitespace; display casing preserved."""
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def normalize_sense_hint(sense_hint: str) -> str:
    return (sense_hint or "").strip().casefold()


def _accent_fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


@dataclass
class WordStateAssessment:
    base_word_id: uuid.UUID
    category_slug: str | None
    has_translation: bool
    assignment_count: int
    form_count: int
    open_task_statuses: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    # Admin accepted this word as translation-only (no covering rule is
    # enforced for every word): assignment/forms stop counting as missing.
    accepted_translation_only: bool = False

    @property
    def is_complete(self) -> bool:
        return not self.missing and not self.open_task_statuses

    @property
    def is_stub(self) -> bool:
        return not self.is_complete

    def to_dict(self) -> dict:
        return {
            "base_word_id": str(self.base_word_id),
            "category_slug": self.category_slug,
            "has_translation": self.has_translation,
            "assignment_count": self.assignment_count,
            "form_count": self.form_count,
            "open_task_statuses": list(self.open_task_statuses),
            "missing": list(self.missing),
            "accepted_translation_only": self.accepted_translation_only,
            "is_complete": self.is_complete,
        }


@dataclass
class LookupResult:
    outcome: str
    typed_text: str
    lookup_key: str
    language_id: uuid.UUID | None = None
    requested_category_id: uuid.UUID | None = None
    sense_hint: str = ""
    base_word: BaseWord | None = None
    candidates: list[BaseWord] = field(default_factory=list)
    as_form_matches: list[dict] = field(default_factory=list)
    accent_folded_candidates: list[BaseWord] = field(default_factory=list)
    state: WordStateAssessment | None = None
    lemma_resolution: dict = field(default_factory=lambda: {"status": "not_attempted"})

    @property
    def is_multi_word(self) -> bool:
        return self.outcome == MULTI_WORD

    def to_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "typed_text": self.typed_text,
            "lookup_key": self.lookup_key,
            "language_id": str(self.language_id) if self.language_id else None,
            "requested_category_id": (
                str(self.requested_category_id) if self.requested_category_id else None
            ),
            "sense_hint": self.sense_hint,
            "base_word_id": str(self.base_word.id) if self.base_word else None,
            "base_word_text": self.base_word.text if self.base_word else None,
            "candidates": [
                {
                    "id": str(w.id),
                    "text": w.text,
                    "word_category_id": str(w.word_category_id),
                    "sense_hint": w.sense_hint,
                }
                for w in self.candidates
            ],
            "as_form_matches": [
                {
                    "base_word_id": str(m["base_word"].id),
                    "base_word_text": m["base_word"].text,
                    "word_form_id": str(m["word_form"].id),
                    "form": m["word_form"].form,
                }
                for m in self.as_form_matches
            ],
            "accent_folded_candidates": [w.text for w in self.accent_folded_candidates],
            "state": self.state.to_dict() if self.state else None,
            "lemma_resolution": dict(self.lemma_resolution),
        }


def _category_slug(db: Session, category_id: uuid.UUID) -> str | None:
    row = db.get(WordCategory, category_id)
    return row.slug if row else None


def assess_word_state(db: Session, word: BaseWord) -> WordStateAssessment:
    """Derived completeness (plan §7.3): no open task + class coverage present.

    Missing pieces: translation, covering-rule assignment, and paradigm
    forms. A word with an open task stays unfinished even if pieces exist.
    """
    slug = _category_slug(db, word.word_category_id)
    has_translation = (
        db.query(WordTranslation.id).filter(WordTranslation.base_word_id == word.id).first()
        is not None
    )
    assignment_count = (
        db.query(WordRuleAssignment.id)
        .filter(WordRuleAssignment.base_word_id == word.id)
        .count()
    )
    form_count = (
        db.query(WordForm.id)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .filter(WordRuleAssignment.base_word_id == word.id)
        .count()
    )
    open_statuses = [
        status
        for (status,) in db.query(WordTask.status)
        .filter(
            WordTask.base_word_id == word.id,
            WordTask.status.in_(WORD_TASK_OPEN_STATUSES),
        )
        .distinct()
        .all()
    ]
    accepted_translation_only = has_translation and any(
        isinstance(task_details, dict) and task_details.get("accepted_translation_only")
        for (task_details,) in db.query(WordTask.details)
        .filter(
            WordTask.base_word_id == word.id,
            WordTask.status == "done",
        )
        .all()
    )
    if not accepted_translation_only and has_translation and slug and is_light_class_slug(slug):
        # Rule-less light categories (no grammar rules exist for them)
        # complete on translation alone — the simplified pipeline.
        has_covering_rule = db.query(GrammarRule.id).filter(
            GrammarRule.language_id == word.language_id,
            or_(
                GrammarRule.word_category_id == word.word_category_id,
                GrammarRule.secondary_word_category_id == word.word_category_id,
            ),
        ).first() is not None
        accepted_translation_only = not has_covering_rule
    missing: list[str] = []
    if not has_translation:
        missing.append("translation")
    if not accepted_translation_only:
        if assignment_count == 0:
            missing.append("assignment")
        elif form_count == 0:
            # Light-class words need at least their covering form(s); open-class
            # words need paradigm forms before they count complete (§11.7).
            missing.append("forms")
    return WordStateAssessment(
        base_word_id=word.id,
        category_slug=slug,
        has_translation=has_translation,
        assignment_count=assignment_count,
        form_count=form_count,
        open_task_statuses=open_statuses,
        missing=missing,
        accepted_translation_only=accepted_translation_only,
    )


def _outcome_for_word(db: Session, word: BaseWord) -> tuple[str, WordStateAssessment]:
    state = assess_word_state(db, word)
    return (EXISTS_COMPLETE if state.is_complete else EXISTS_STUB), state


def _lookup_index(db: Session, language_id: uuid.UUID) -> dict:
    """Per-session casefold/accent/form indexes for one language.

    The three lookup scans used to re-read every BaseWord/WordForm row
    of the language on each call (~2s per lookup at dev-DB scale,
    2026-12-30). The index is cached on the session (`db.info`) and
    rebuilt whenever the word/form counts change, so rows created or
    deleted between lookups on the same session stay visible. Known
    stale window: in-place text edits that keep both counts constant
    (rare; they surface at the next count-changing write or session).
    Python-side casefold throughout: SQLite lower() is ASCII-only,
    PG lower() is not; casefold behaves identically on both.
    """
    stamp = (
        db.query(func.count(BaseWord.id))
        .filter(BaseWord.language_id == language_id)
        .scalar(),
        db.query(func.count(WordForm.id)).scalar(),
    )
    cache = db.info.setdefault("word_lookup_index", {})
    hit = cache.get(language_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    words = db.query(BaseWord).filter(BaseWord.language_id == language_id).all()
    by_text: dict[str, list[BaseWord]] = {}
    by_accent: dict[str, list[BaseWord]] = {}
    for word in words:
        by_text.setdefault(word.text.casefold(), []).append(word)
        by_accent.setdefault(_accent_fold(word.text), []).append(word)
    by_form: dict[str, list[dict]] = {}
    for form, word, assignment in (
        db.query(WordForm, BaseWord, WordRuleAssignment)
        .join(WordRuleAssignment, WordForm.word_rule_assignment_id == WordRuleAssignment.id)
        .join(BaseWord, WordRuleAssignment.base_word_id == BaseWord.id)
        .filter(BaseWord.language_id == language_id)
        .all()
    ):
        by_form.setdefault(form.form.casefold(), []).append(
            {"word_form": form, "base_word": word, "assignment": assignment}
        )
    index = {"by_text": by_text, "by_form": by_form, "by_accent": by_accent}
    cache[language_id] = (stamp, index)
    return index


def _lemma_candidates(db: Session, language_id: uuid.UUID, key: str) -> list[BaseWord]:
    return list(_lookup_index(db, language_id)["by_text"].get(key, ()))


def _as_form_matches(db: Session, language_id: uuid.UUID, key: str) -> list[dict]:
    return list(_lookup_index(db, language_id)["by_form"].get(key, ()))


def _accent_folded_candidates(
    db: Session, language_id: uuid.UUID, key: str, exclude_ids: set[uuid.UUID]
) -> list[BaseWord]:
    folded_key = _accent_fold(key)
    return [
        w
        for w in _lookup_index(db, language_id)["by_accent"].get(folded_key, ())
        if w.id not in exclude_ids
    ]


def lookup_word(
    db: Session,
    text: str,
    *,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID | None = None,
    sense_hint: str = "",
) -> LookupResult:
    """Deterministic lookup only (no lemmatizer). See module docstring."""
    return _lookup(db, text, language_id, word_category_id, sense_hint)


def resolve_typed_word(
    db: Session,
    text: str,
    *,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID | None = None,
    sense_hint: str = "",
    lemmatize: Callable[[str], str | None] | None = None,
) -> LookupResult:
    """Lemma-first resolution (§11.4): exact/as-form lookup, then — only if
    nothing matched and a lemmatizer is wired — lemmatize and repeat the
    deterministic lookup by lemma. Classification must run on the lemma.
    """
    result = _lookup(db, text, language_id, word_category_id, sense_hint)
    if result.outcome != NOT_FOUND or lemmatize is None or result.is_multi_word:
        return result
    try:
        lemma = lemmatize(result.typed_text)
    except Exception:  # lemmatizer failure leaves the word NOT_FOUND, flagged
        result.lemma_resolution = {"status": "failed", "lemma": None}
        return result
    lemma_display = normalize_display(lemma or "")
    if not lemma_display:
        result.lemma_resolution = {"status": "unresolved", "lemma": None}
        return result
    if lemma_display.casefold() == result.lookup_key:
        result.lemma_resolution = {"status": "same", "lemma": lemma_display}
        return result
    lemma_result = _lookup(db, lemma_display, language_id, word_category_id, sense_hint)
    lemma_result.typed_text = result.typed_text
    lemma_result.lookup_key = result.lookup_key
    lemma_result.lemma_resolution = {"status": "resolved", "lemma": lemma_display}
    # Keep the lemmatized lookup's typed-form context in accent candidates.
    return lemma_result


def _lookup(
    db: Session,
    text: str,
    language_id: uuid.UUID,
    word_category_id: uuid.UUID | None,
    sense_hint: str,
) -> LookupResult:
    display = normalize_display(text)
    key = display.casefold()
    hint = normalize_sense_hint(sense_hint)
    result = LookupResult(
        outcome=NOT_FOUND,
        typed_text=display,
        lookup_key=key,
        language_id=language_id,
        requested_category_id=word_category_id,
        sense_hint=hint,
    )
    if not key:
        return result
    if " " in display:
        result.outcome = MULTI_WORD
        return result

    lemma_rows = _lemma_candidates(db, language_id, key)
    form_matches = _as_form_matches(db, language_id, key)
    result.as_form_matches = form_matches
    result.accent_folded_candidates = _accent_folded_candidates(
        db, language_id, key, {w.id for w in lemma_rows}
    )
    result.candidates = lemma_rows

    # 1. Exact lemma row (category+sense filtered when a hint was supplied;
    #    sense '' matches only the general-sense row).
    exact: list[BaseWord] = []
    if word_category_id is not None:
        exact = [
            w
            for w in lemma_rows
            if w.word_category_id == word_category_id and w.sense_hint == hint
        ]
    elif len(lemma_rows) == 1:
        exact = lemma_rows
    if exact:
        word = exact[0]
        result.base_word = word
        result.outcome, result.state = _outcome_for_word(db, word)
        return result

    # 2. Known inflected form -> its base word (lemma-first, §11.4).
    # With a category hint, only forms of the hinted category resolve: a
    # typed lemma that merely coincides with another category's stored
    # form (noun *parte* vs verb *partir*'s form) must fall through to
    # NOT_FOUND so classification judges the typed lemma, instead of
    # redirecting the run to the other category's word (2026-12-30 F1).
    # The unhinted path below is unchanged.
    if word_category_id is not None:
        in_category = {
            m["base_word"].id: m["base_word"]
            for m in form_matches
            if m["base_word"].word_category_id == word_category_id
        }
        if len(in_category) == 1:
            word = next(iter(in_category.values()))
            result.base_word = word
            result.outcome = EXISTS_AS_FORM
            result.state = assess_word_state(db, word)
            return result
        if len(in_category) > 1:
            result.candidates = list(in_category.values())
            result.outcome = AMBIGUOUS
            return result
        # No exact row and no in-category form: NOT_FOUND even when other
        # categories hold lemma/form rows — the hint already
        # disambiguated the request (incl. same-category sense misses,
        # which classify fresh rather than blocking as AMBIGUOUS).
        return result
    form_words = {m["base_word"].id: m["base_word"] for m in form_matches}
    if len(form_words) == 1:
        word = next(iter(form_words.values()))
        result.base_word = word
        result.outcome = EXISTS_AS_FORM
        result.state = assess_word_state(db, word)
        return result
    if len(form_words) > 1:
        result.candidates = list(form_words.values())
        result.outcome = AMBIGUOUS
        return result

    # 3. Homographs across categories/senses (or a wrong-category hint).
    if lemma_rows:
        result.outcome = AMBIGUOUS
        return result

    return result
