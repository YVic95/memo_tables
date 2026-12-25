"""Word-pattern property derivation for suitability (pattern experiment).

The decider judges (word x blueprint x step) far better when the state
states the word's morphological pattern explicitly ("regular -ar verb,
no stem change") than when it must infer it from the lemma alone
(experiment 2026-12-24: pattern property moved hablar x o->ue from
0.95 accept to 0.42 skip at pipeline batch scale).

Derivation order: a pattern stored on the word's task details at confirm
time wins (no repeat cost on reruns); otherwise one generative
structured-output call extracts {pattern, facts}. Fail-open: any failure
returns None and suitability simply runs without the property.
"""

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from graphs.llm import llm
from models.language import Language
from models.word_tasks import WordTask


class WordPatternResult(BaseModel):
    pattern: str = Field(
        description="Short morphological class label, e.g. regular_ar, stem_eie, "
        "o_to_ue, irregular_yo, suppletive, defective, gendered_irregular, "
        "plural_es, invariable, mente_derived, irregular_adverb."
    )
    facts: str = Field(
        description="One factual sentence describing the word's relevant "
        "morphological pattern for exercise suitability, explicitly noting "
        "absent traits (e.g. 'no stem change', 'no irregular yo form')."
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Subtype tags from the allowed list given in the prompt "
        "(e.g. ['stem_o_ue'], ['regular'], ['gender_exception', 'plural_es']). "
        "Include every applicable tag.",
    )


_CATEGORY_GUIDANCE = {
    "verb": (
        "State the present-tense conjugation pattern: regular -ar/-er/-ir, "
        "stem change type (e->ie, o->ue, e->i) if any, irregular yo form "
        "(e.g. -go, -zco) if any, suppletive/fully irregular if applicable, "
        "or defective (no full paradigm, e.g. weather verbs). Also state "
        "whether the future stem and the preterite stem are regular "
        "(e.g. regular future poderé) or irregular (e.g. syncopated future "
        "tendré/saldré, -uv- preterite tuve). Tags: pick from regular, "
        "stem_e_ie, stem_o_ue, stem_e_i, irregular_yo, double_irregular, "
        "irregular_future, irregular_preterite, irregular_participle, "
        "suppletive, defective."
    ),
    "noun": (
        "State grammatical gender (masculine/feminine, noting exceptions to "
        "the usual -o/-a endings) and plural formation (-s, -es, invariable, "
        "or other irregularity). Tags: pick from regular, gender_exception, "
        "meaning_by_gender, plural_es, plural_invariable, uncountable, compound."
    ),
    "adjective": (
        "State whether it inflects for gender/number, is invariable, has an "
        "apocopated short form, or is an irregular comparative/superlative. "
        "Tags: pick from regular, invariable_gender, apocopated, "
        "irregular_comparative."
    ),
    "adverb": (
        "State whether it is derived with -mente (say from which feminine "
        "adjective), an invariable time/place/manner adverb, or an irregular "
        "adverb (e.g. bien, mal, mejor). Tags: pick from mente_derived, "
        "irregular_suppletive, time, place, frequency, manner, degree."
    ),
}


def make_generative_pattern_extractor(
    *,
    target_language_name: str,
    target_language_code: str | None = None,
    gloss: str | None = None,
    context_sentence: str | None = None,
    model=None,
):
    """Build the `extract(word, category_slug) -> dict|None` callable.

    `model` defaults to the saved generative LLM singleton; tests inject a
    fake with with_structured_output().
    """
    chain = (model or llm).with_structured_output(WordPatternResult)
    language_label = target_language_name or target_language_code or "the target language"

    def extract(word: str, category_slug: str) -> dict | None:
        guidance = _CATEGORY_GUIDANCE.get(
            category_slug,
            "State the word's morphological pattern relevant to exercise suitability.",
        )
        extra = ""
        if gloss:
            extra += f"\nGloss: {gloss}"
        if context_sentence:
            extra += f"\nContext sentence: {context_sentence}"
        prompt = (
            f"A learner's {language_label} vocabulary item is the {category_slug} '{word}'.{extra}\n"
            f"{guidance}\n"
            f"Return the morphological pattern label and one factual sentence pattern summary. "
            f"Be accurate for standard {language_label}; if the word is regular, say so explicitly."
        )
        try:
            result = chain.invoke(prompt)
        except Exception:
            return None
        parsed = result if isinstance(result, WordPatternResult) else WordPatternResult(**result)
        facts = (parsed.facts or "").strip()
        pattern = (parsed.pattern or "").strip()
        if not facts:
            return None
        tags = [str(t).strip() for t in (parsed.tags or []) if str(t).strip()]
        return {"pattern": pattern, "facts": facts, "tags": tags}

    return extract


def stored_word_pattern(db: Session, base_word_id) -> dict | None:
    """Latest stored word_pattern from the word's task details, if any."""
    if base_word_id is None:
        return None
    tasks = (
        db.query(WordTask)
        .filter(WordTask.base_word_id == base_word_id)
        .order_by(WordTask.created_at.desc())
        .all()
    )
    for task in tasks:
        details = task.details or {}
        pattern = details.get("word_pattern") if isinstance(details, dict) else None
        if isinstance(pattern, dict) and pattern.get("facts"):
            return {
                "pattern": pattern.get("pattern", ""),
                "facts": pattern["facts"],
                "tags": list(pattern.get("tags") or []),
                "source": "stored",
            }
    return None


def derive_word_pattern(
    db: Session,
    word_text: str,
    *,
    category_slug: str,
    language_id,
    base_word=None,
    extractor=None,
    gloss: str | None = None,
    context_sentence: str | None = None,
) -> dict | None:
    """Pattern facts for the suitability state, or None (fail-open)."""
    if base_word is not None:
        stored = stored_word_pattern(db, base_word.id)
        if stored is not None:
            return stored
    if extractor is None:
        language = db.get(Language, language_id)
        extractor = make_generative_pattern_extractor(
            target_language_name=(language.name if language else "") or "the target language",
            target_language_code=language.code if language else None,
            gloss=gloss,
            context_sentence=context_sentence,
        )
    try:
        extracted = extractor(word_text, category_slug)
    except Exception:
        return None
    if not extracted or not extracted.get("facts"):
        return None
    return {
        "pattern": extracted.get("pattern", ""),
        "facts": extracted["facts"],
        "tags": list(extracted.get("tags") or []),
        "source": "generative",
    }
