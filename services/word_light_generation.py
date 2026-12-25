"""Generative helpers for the light pipeline (plan §4.2 steps 2 and 4).

Tiny structured calls only: one translation, and paradigm forms for one
rule's rows. Both factories accept an injected model for tests; production
defaults use the saved generative LLM singleton.
"""

from pydantic import BaseModel, Field

from graphs.llm import llm


class LightTranslationResult(BaseModel):
    translation: str = Field(description="Native-language translation of the word.")


class LightFormEntry(BaseModel):
    table_no: int
    position: int
    form: str


class LightFormsResult(BaseModel):
    forms: list[LightFormEntry] = Field(default_factory=list)


class CliticByLabelEntry(BaseModel):
    label: str
    clitic: str = Field(
        description="Separate clitic token (single token, no spaces) used with finite stem forms for this paradigm row label."
    )


class LexemeDecompositionResult(BaseModel):
    stem_word: str = Field(
        description="Dictionary lemma of the main lexeme with any fused clitic/particle removed (the word itself when not composite)."
    )
    is_composite: bool = Field(
        description="True when the word fuses several words (e.g. a reflexive verb lemma = stem verb + pronoun clitic)."
    )
    # List of entries, not a free-form dict: some providers reject schemas
    # whose object properties lack additionalProperties=false.
    clitic_entries: list[CliticByLabelEntry] = Field(
        default_factory=list,
        description="For composite words: one entry per given paradigm row label with its clitic token. Empty when not composite.",
    )


def make_generative_decomposition_fn(*, target_language_name: str, model=None):
    """One structured call asking the agent to decompose a lemma into its
    component words. Language knowledge lives in the agent, not in code:
    callers only consume stem_word / per-label clitic tokens."""
    chain = (model or llm).with_structured_output(LexemeDecompositionResult)

    def decompose(word_text: str, row_labels: list[str]) -> dict | None:
        labels_text = ", ".join(row_labels) if row_labels else "(none given)"
        prompt = (
            f"Analyze the {target_language_name} dictionary word '{word_text}'. "
            "Some lemmas fuse several words into one written form (for example a "
            "reflexive verb lemma may contain a pronoun clitic fused to the stem "
            "verb's infinitive). If '{word_text}' is such a composite, return: "
            "stem_word = the main lexeme's dictionary lemma without the fused "
            "part, is_composite = true, and clitic_by_label mapping each of these "
            f"paradigm row labels to the separate clitic token used with finite "
            f"forms of the stem for that label: {labels_text}. Each clitic value "
            "must be a single token (no spaces). If the word is a single lexeme, "
            "return stem_word = the word itself, is_composite = false, clitic_by_label empty."
        )
        try:
            result = chain.invoke(prompt)
        except Exception:
            return None
        parsed = result if isinstance(result, LexemeDecompositionResult) else LexemeDecompositionResult(**result)
        return {
            "stem_word": parsed.stem_word,
            "is_composite": parsed.is_composite,
            "clitic_by_label": {
                entry.label: entry.clitic for entry in parsed.clitic_entries
            },
        }

    return decompose


def make_generative_translator(*, target_language_name: str, native_language_name: str, model=None):
    chain = (model or llm).with_structured_output(LightTranslationResult)

    def translate(word_text: str, category_slug: str) -> str | None:
        prompt = (
            f"Translate the {target_language_name} word '{word_text}' "
            f"(word type: {category_slug}) into {native_language_name}. "
            f"Return only the translation of this word in this use."
        )
        try:
            result = chain.invoke(prompt)
        except Exception:
            return None
        parsed = result if isinstance(result, LightTranslationResult) else LightTranslationResult(**result)
        return (parsed.translation or "").strip() or None

    return translate


def make_generative_forms_generator(*, target_language_name: str, model=None):
    chain = (model or llm).with_structured_output(LightFormsResult)

    def generate_forms(word_text: str, rows: list[dict]) -> dict[tuple[int, int], str]:
        row_lines = "\n".join(
            f"- table_no={r['table_no']} position={r['position']} label={r['label']}"
            for r in rows
        )
        # Row labels alone can be tense-ambiguous (Yo/Tú/... fits present AND
        # future): when callers tag rows with their grammar rule, spell out
        # that the forms must be the ones that rule teaches.
        rule_contexts = sorted({r["rule"] for r in rows if r.get("rule")})
        context_text = ""
        if rule_contexts:
            context_text = (
                "These rows belong to the grammar rule(s): "
                + "; ".join(rule_contexts)
                + ". Give the forms WITHIN that rule's paradigm (its tense/mood/aspect), "
                "not forms from another tense or mood.\n"
            )
        prompt = (
            f"Give the {target_language_name} forms of the word '{word_text}' for each "
            f"paradigm row below. Each form must be a single token (no spaces). "
            f"{context_text}"
            f"Return one entry per row. If the word has NO form for a row's cell "
            f"(e.g. gender/number mismatch, the word is itself a cell value of "
            f"the paradigm), return an empty form \"\" for that row — never "
            f"invent another word's form.\n\n{row_lines}"
        )
        try:
            result = chain.invoke(prompt)
        except Exception:
            return {}
        parsed = result if isinstance(result, LightFormsResult) else LightFormsResult(**result)
        # Keep empty-form entries: "" means "no form in this cell" (see
        # run_light_pipeline), distinct from a row never answered for.
        # Single-token only: multiword cells ("he corrido") are decomposed
        # into ordered parts at the exercise level (plan §8), never stored
        # as one WordForm.
        return {
            (entry.table_no, entry.position): entry.form
            for entry in parsed.forms
            if entry.form is not None and " " not in entry.form
        }

    return generate_forms
