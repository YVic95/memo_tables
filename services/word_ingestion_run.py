"""Staged word-ingestion run orchestration (Phase 2, report only).

Generator yielding (event, data) stage events for the SSE router:
lookup (incl. lemma-first resolution) -> classify (only when needed) ->
route light/full -> suitability report. No word rows are created and no
content is generated in this slice — persistence of a confirmed word and
the light pipeline land with the UI slices. Decider and lemmatizer are
injectable for tests; production defaults use the saved models.
"""

import uuid
from typing import Callable, Iterator

from sqlalchemy.orm import Session

from graphs.category_table_config import pipeline_mode_for_slug
from graphs.llm import DecisionError
from models.word_categories import WordCategory
from models.word_tasks import WordTask
from services.word_classification import classify_word
from services.word_lemmatization import make_generative_lemmatizer
from services.word_lookup import (
    AMBIGUOUS,
    EXISTS_COMPLETE,
    MULTI_WORD,
    resolve_typed_word,
)
from services.word_suitability import iter_suitability_batches
from services.word_pattern import derive_word_pattern


def _category_slug(db: Session, category_id: uuid.UUID | None) -> str | None:
    if category_id is None:
        return None
    row = db.get(WordCategory, category_id)
    return row.slug if row else None


def _stored_stub_classification(db: Session, base_word_id: uuid.UUID) -> tuple[dict | None, bool]:
    """(stored Step-2 classification report, has_sentence_stub_task) for a word.

    Stub creation runs classification once and stores the report in the
    sentence_stub task details; the full run reuses it and skips the
    decider. Legacy stubs (created before that wiring) have the task but
    no stored report — their filed category is an untrusted guess.
    """
    tasks = (
        db.query(WordTask)
        .filter_by(base_word_id=base_word_id, trigger="sentence_stub")
        .order_by(WordTask.updated_at.desc())
        .all()
    )
    for task in tasks:
        report = (task.details or {}).get("classification")
        if isinstance(report, dict) and report.get("primary_slug"):
            return report, True
    return None, bool(tasks)


def _default_lemmatizer(db: Session, request: dict) -> Callable[[str], str | None]:
    from models.language import Language

    target = db.get(Language, request["language_id"])
    from services.language_profiles import get_profile

    profile = get_profile(db, request["language_id"])
    return make_generative_lemmatizer(
        target_language_name=(target.name if target else "") or (target.code if target else ""),
        target_language_code=target.code if target else None,
        context_sentence=request.get("context_sentence"),
        lemma_form_note=profile.lemma_form_note,
    )


def run_word_ingestion_events(
    db: Session,
    request: dict,
    *,
    lemmatize: Callable[[str], str | None] | None = None,
    decider=None,
    log_decisions: bool = True,
    pattern_extractor=None,
) -> Iterator[tuple[str, dict]]:
    """Yield (event_name, data) stages. Terminal events: `done` or `error`.

    request keys: text, language_id, native_language_id (optional),
    word_category_id (optional hint), sense_hint, context_sentence, gloss,
    translation_present (optional bool, suitability property hint).
    """
    stage = "lookup"
    try:
        yield "stage_start", {"stage": stage}
        resolve_lemmatize = lemmatize
        if resolve_lemmatize is None and request.get("use_generative_lemmatizer", True):
            resolve_lemmatize = _default_lemmatizer(db, request)
        lookup = resolve_typed_word(
            db,
            request["text"],
            language_id=request["language_id"],
            word_category_id=request.get("word_category_id"),
            sense_hint=request.get("sense_hint", ""),
            lemmatize=resolve_lemmatize,
        )
        lookup_data = lookup.to_dict()
        yield "stage_complete", {"stage": stage, "lookup": lookup_data}

        if lookup.outcome == MULTI_WORD:
            yield "done", {
                "route": "multi_word",
                "lookup": lookup_data,
                "message": "Multi-word input cannot be ingested as a single word.",
            }
            return
        if lookup.outcome == AMBIGUOUS:
            yield "done", {
                "route": "ambiguous",
                "lookup": lookup_data,
                "message": "Multiple candidate rows — admin must pick category/sense.",
            }
            return
        if lookup.outcome == EXISTS_COMPLETE:
            yield "done", {
                "route": "exists_complete",
                "lookup": lookup_data,
                "message": "Word already covered; nothing to do.",
            }
            return

        # Category + lemma text resolution.
        lemma_text = (
            lookup.base_word.text
            if lookup.base_word
            else (lookup.lemma_resolution.get("lemma") or lookup.typed_text)
        )
        slug = _category_slug(db, lookup.base_word.word_category_id) if lookup.base_word else None
        slug = slug or _category_slug(db, request.get("word_category_id"))
        classification = None

        # Sentence stubs: classification already ran at stub creation and
        # its report is stored on the stub task — reuse it and skip the
        # decider. Legacy stubs without a stored report have an untrusted
        # filed category: force the classify stage even though a slug
        # exists (the hint/filed category must not short-circuit it).
        # Exception (2026-12-30 batch 2): a stored NON-confident report
        # is re-classified fresh when the caller retries with gloss or
        # context — otherwise the retry reproduces the stored
        # probabilities verbatim and the word can never be unparked.
        # Without gloss/context the stored verdict (made in sentence
        # context at stub creation) stays authoritative.
        if lookup.base_word is not None:
            stored, has_stub_task = _stored_stub_classification(db, lookup.base_word.id)
            if (
                stored is not None
                and stored.get("status") != "confident"
                and (request.get("gloss") or request.get("context_sentence"))
            ):
                stored = None
                has_stub_task = True
            if stored is not None:
                classification = stored
                slug = stored["primary_slug"]
                yield "stage_start", {"stage": "classify"}
                yield "stage_complete", {
                    "stage": "classify",
                    "classification": classification,
                    "reused": True,
                }
                if (classification.get("language_check") or {}).get("status") == "native_suspected":
                    yield "done", {
                        "route": "stopped_language",
                        "lookup": lookup_data,
                        "classification": classification,
                        "message": (
                            "Decision model believes this is a native-language word; "
                            "ingestion stopped for admin feedback."
                        ),
                    }
                    return
            elif has_stub_task:
                slug = None

        if slug is None:
            stage = "classify"
            yield "stage_start", {"stage": stage}
            classification = classify_word(
                db,
                lemma_text,
                language_id=request["language_id"],
                native_language_id=request.get("native_language_id"),
                context_sentence=request.get("context_sentence"),
                gloss=request.get("gloss"),
                base_word_id=lookup.base_word.id if lookup.base_word else None,
                decider=decider,
                log_decisions=log_decisions,
            )
            yield "stage_complete", {"stage": stage, "classification": classification}
            if classification["language_check"]["status"] == "native_suspected":
                yield "done", {
                    "route": "stopped_language",
                    "lookup": lookup_data,
                    "classification": classification,
                    "message": (
                        "Decision model believes this is a native-language word; "
                        "ingestion stopped for admin feedback."
                    ),
                }
                return
            slug = classification["primary_slug"]

        try:
            mode = pipeline_mode_for_slug(slug)
        except ValueError:
            yield "done", {
                "route": "unknown_category",
                "lookup": lookup_data,
                "classification": classification,
                "category_slug": slug,
                "message": f"Category slug {slug!r} has no pipeline mode.",
            }
            return

        if mode == "stub":
            yield "done", {
                "route": "stub",
                "mode": mode,
                "category_slug": slug,
                "lookup": lookup_data,
                "classification": classification,
                "message": (
                    "Proper-noun (stub-class) word — names form an open set: "
                    "no inventory, suitability, or generation. A BaseWord row "
                    "is created on demand when a sentence/manual entry needs it."
                ),
            }
            return

        if mode == "light":
            yield "done", {
                "route": "light",
                "mode": mode,
                "category_slug": slug,
                "lookup": lookup_data,
                "classification": classification,
                "message": "Light-class word — no suitability or generation in Phase 2 report.",
            }
            return

        # Word-pattern property (experiment-validated): explicit morphology
        # in the suitability state. Stored patterns on existing words are
        # reused; new words get one generative extraction. Fail-open.
        word_pattern = derive_word_pattern(
            db,
            lemma_text,
            category_slug=slug,
            language_id=request["language_id"],
            base_word=lookup.base_word,
            extractor=pattern_extractor,
            gloss=request.get("gloss"),
            context_sentence=request.get("context_sentence"),
        )
        if word_pattern:
            yield "word_pattern", {"stage": "pattern", "word_pattern": word_pattern}

        stage = "suitability"
        yield "stage_start", {"stage": stage}
        properties: dict = {}
        if request.get("context_sentence"):
            properties["context_sentence"] = request["context_sentence"]
        if request.get("gloss"):
            properties["gloss"] = request["gloss"]
        if request.get("translation_present") is not None:
            properties["has_translation"] = bool(request["translation_present"])
        elif request.get("native_language_id"):
            # Translatable: a missing stored translation is generated at
            # confirm time, so tell the decider the truth — a translation
            # exists or can be produced (the false criterion's wording).
            # Saying false here misguides it into hard-skipping every
            # translation kind for brand-new words (comer regression).
            properties["has_translation"] = True
        if word_pattern:
            properties["word_pattern"] = word_pattern["facts"]
        suitability = None
        for batch_event, batch_payload in iter_suitability_batches(
            db,
            lemma_text,
            word_category_slug=slug,
            language_id=request["language_id"],
            properties=properties,
            base_word=lookup.base_word,
            decider=decider,
            log_decisions=log_decisions,
            # Empty tags (legacy stored pattern) => None => fail-open:
            # unknown subtypes must never exclude tagged blueprints.
            word_tags=(
                (list(word_pattern.get("tags") or []) or None) if word_pattern else None
            ),
        ):
            if batch_event == "batch":
                # Per-rule chunk resolved — stream it so the UI renders
                # rules appearing one by one instead of a silent wait.
                yield "suitability_batch", {
                    "stage": stage,
                    "batch": batch_payload,
                }
            else:
                suitability = batch_payload
        yield "stage_complete", {"stage": stage, "suitability": suitability}
        yield "done", {
            "route": "full",
            "mode": mode,
            "category_slug": slug,
            "lookup": lookup_data,
            "classification": classification,
            "word_pattern": word_pattern,
            "suitability": suitability,
            "message": "Suitability report complete (no generation in Phase 2).",
        }
    except DecisionError as exc:
        yield "error", {"stage": stage, "message": f"Decision model unavailable: {exc}"}
    except Exception as exc:  # keep SSE stream terminal-clean; detail logged by caller framework
        db.rollback()
        yield "error", {"stage": stage, "message": f"Word ingestion run failed at {stage}: {type(exc).__name__}"}
