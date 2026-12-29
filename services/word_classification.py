"""Decision-model word classification (plan §6 Step 2, §11.11, §11.16).

One batched decide_with_escalation() call: a binary noul question per
candidate word category plus a language-pair check ("is this word in the
target language?"). Multi-label by design — probabilities rank all
categories; a close second or low top probability means `review`, never a
silent guess. Every answer is persisted via crud.word_ingestion_decisions.
"""

import copy
import uuid

from sqlalchemy.orm import Session

from crud.word_ingestion_decisions import log_decision_result
from models.language import Language
from models.word_categories import WordCategory

# Mirrors scripts/decision_golden_eval.py classification scoring.
CONFIDENT_AT = 0.9
MIN_MARGIN = 0.2

LANGUAGE_QUESTION_KEY = "in_target_language"


def _category_question(category: WordCategory, target_name: str, guided_by_context: bool = False) -> dict:
    name = category.name or category.slug
    instructions = (
        f"Is the word, used as in the given context, a {name} "
        f"({category.slug}) in {target_name}?"
    )
    if guided_by_context:
        # A gloss/context was supplied for a polysemous lemma: judge the
        # word in that specific sense, not its most frequent sense.
        instructions += (
            " A gloss or context sentence is provided in the state; "
            "judge the word as used in that specific sense and context."
        )
    return {
        "type": "noul",
        "instructions": instructions,
        "criteria": {
            "true": (
                f"In this use the word functions as a {name} in {target_name} "
                f"(its part of speech there is {category.slug})."
            ),
            "false": (
                f"In this use the word does not function as a {name} — it is a "
                f"different part of speech, or not a {target_name} word at all."
            ),
        },
    }


def _language_question(
    target_name: str, native_name: str, guided_by_context: bool = False
) -> dict:
    instructions = (
        f"Is the word a {target_name} word (as opposed to a {native_name} word)?"
    )
    if guided_by_context:
        # A gloss/context was supplied for a lemma that may be spelled
        # identically in both languages: judge the word in that specific
        # sense/context, not by its spelling or most frequent sense.
        instructions += (
            " A gloss or context sentence is provided in the state; "
            "judge the word as used in that specific sense and context"
            " — a word spelled like a native-language word still belongs"
            f" to {target_name} if that is its use in the given context."
        )
    return {
        "type": "noul",
        "instructions": instructions,
        "criteria": {
            "true": f"The word belongs to {target_name} vocabulary.",
            "false": f"The word belongs to {native_name} vocabulary, or to neither language.",
        },
    }


def _language_status(probability: float | None) -> str:
    if probability is None:
        return "unknown"
    if probability < 0.5:
        return "native_suspected"
    if probability < CONFIDENT_AT:
        return "uncertain"
    return "target"


def classify_word(
    db: Session,
    word_text: str,
    *,
    language_id: uuid.UUID,
    native_language_id: uuid.UUID | None = None,
    context_sentence: str | None = None,
    gloss: str | None = None,
    candidate_categories: list[WordCategory] | None = None,
    base_word_id: uuid.UUID | None = None,
    decider=None,
    log_decisions: bool = True,
) -> dict:
    """Classify a lemma into word categories via the decision-model chain.

    Returns a JSON-serializable report: ranked candidates, primary slug,
    status ("confident"|"review"), and the language-check verdict. The word
    is NOT persisted here — creation happens at admin confirm (later slice).
    """
    if decider is None:
        from graphs.llm import decide_with_escalation as decider

    target = db.get(Language, language_id)
    native = db.get(Language, native_language_id) if native_language_id else None
    target_name = (target.name if target else None) or (target.code if target else None) or "the target language"
    native_name = (native.name if native else None) or (native.code if native else None) or "the native language"

    categories = candidate_categories or (
        db.query(WordCategory).order_by(WordCategory.name).all()
    )
    if not categories:
        raise ValueError("No word categories seeded; cannot classify")

    state = {
        "word": word_text,
        "target_language": target_name,
        "native_language": native_name,
        "context_sentence": context_sentence,
        "gloss": gloss,
        "sense_hint": None,
    }
    guided_by_context = bool(gloss or context_sentence)
    questions = {
        f"is_{category.slug}": _category_question(category, target_name, guided_by_context)
        for category in categories
    }
    questions[LANGUAGE_QUESTION_KEY] = _language_question(
        target_name, native_name, guided_by_context
    )

    result = decider(state, questions)
    answers = result.get("answers") or {}

    candidates = []
    for category in categories:
        answer = answers.get(f"is_{category.slug}") or {}
        candidates.append(
            {
                "slug": category.slug,
                "name": category.name,
                "id": str(category.id),
                "probability": answer.get("probability"),
                "label": answer.get("label"),
                "confident": answer.get("confident"),
                "source_model": answer.get("source_model"),
                "tier": answer.get("tier"),
            }
        )
    ranked = sorted(
        candidates,
        key=lambda c: c["probability"] if c["probability"] is not None else -1.0,
        reverse=True,
    )
    top = ranked[0] if ranked else None
    second_probability = (
        ranked[1]["probability"] if len(ranked) > 1 and ranked[1]["probability"] is not None else 0.0
    )
    top_probability = top["probability"] if top else None
    margin = (
        top_probability - second_probability
        if top_probability is not None
        else 0.0
    )
    status = (
        "confident"
        if top_probability is not None and top_probability >= CONFIDENT_AT and margin >= MIN_MARGIN
        else "review"
    )

    language_answer = answers.get(LANGUAGE_QUESTION_KEY) or {}
    language_probability = language_answer.get("probability")
    language_check = {
        "key": LANGUAGE_QUESTION_KEY,
        "probability": language_probability,
        "label": language_answer.get("label"),
        "confident": language_answer.get("confident"),
        "source_model": language_answer.get("source_model"),
        "tier": language_answer.get("tier"),
        "status": _language_status(language_probability),
    }

    if log_decisions:
        for category in categories:
            key = f"is_{category.slug}"
            if key not in answers:
                continue
            log_decision_result(
                db,
                {"answers": {key: answers[key]}, "escalation_trail": result.get("escalation_trail"),
                 "raw": result.get("raw"), "primary_model": result.get("primary_model")},
                family="classification",
                word_text=word_text,
                language_id=language_id,
                base_word_id=base_word_id,
                word_category_id=category.id,
                state=state,
                commit=False,
            )
        if LANGUAGE_QUESTION_KEY in answers:
            log_decision_result(
                db,
                {"answers": {LANGUAGE_QUESTION_KEY: answers[LANGUAGE_QUESTION_KEY]},
                 "escalation_trail": result.get("escalation_trail"),
                 "raw": result.get("raw"), "primary_model": result.get("primary_model")},
                family="language_check",
                word_text=word_text,
                language_id=language_id,
                base_word_id=base_word_id,
                state=state,
                commit=False,
            )
        db.commit()

    return {
        "word": word_text,
        "candidates": ranked,
        "primary": top,
        "primary_slug": top["slug"] if top else None,
        "status": status,
        "top_probability": top_probability,
        "margin": margin,
        "language_check": language_check,
        "escalation_trail": result.get("escalation_trail"),
    }


def make_stub_classifier(db: Session, language_id: uuid.UUID, native_language_id: uuid.UUID | None = None):
    """Classifier hook for sentence-stub creation (plan §7.2 option A).

    Runs the Step-2 classification (decision model) for an unknown sentence
    token, with the caller's suggestion (generator guess / profile rules)
    passed as context. Returns the full classify report; sentence
    persistence stores it on the stub task so the later full pipeline run
    reuses it and skips re-classifying. Decisions are not logged to the
    decision table here (log_decisions=False): stub creation runs inside
    the exercise-writer transaction, which must not commit mid-flight.

    Verdicts are cached per (lemma, context) for the lifetime of this
    classifier instance (one writer operation): exercise generation asks
    about the same unknown tokens across many sentences, and re-deciding
    an identical (lemma, reason, suggestion) question only re-pays the
    decider call. The context is part of the key, so a token asked about
    in a different sense/suggestion is re-decided; failures are not
    cached. Callers get deep copies so mutating a returned report cannot
    poison the cached verdict. (Session 16 finding 3, applied.)
    """

    cache: dict[tuple[str, str | None], dict] = {}

    def _classify(lemma: str, reason: str | None = None, suggestion: str | None = None):
        context = reason or ""
        if suggestion:
            context = f"{context} (profile/generator suggestion: {suggestion})".strip()
        key = (lemma, context or None)
        if key in cache:
            return copy.deepcopy(cache[key])
        report = classify_word(
            db,
            lemma,
            language_id=language_id,
            native_language_id=native_language_id,
            context_sentence=context or None,
            log_decisions=False,
        )
        cache[key] = copy.deepcopy(report)
        return report

    return _classify
