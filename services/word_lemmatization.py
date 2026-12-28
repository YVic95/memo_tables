"""Generative lemmatization for typed word forms (plan §6 Step 1, §11.4).

Wired into services.word_lookup.resolve_typed_word as the injectable
`lemmatize` callable: exact/as-form lookup runs first, and only a NOT_FOUND
typed form reaches the generative model. Returns the dictionary-form lemma;
a form that already is a lemma comes back unchanged.
"""

from pydantic import BaseModel, Field

from graphs.llm import llm


class LemmaResult(BaseModel):
    lemma: str = Field(description="Dictionary-form lemma of the typed form, in the target language.")
    already_lemma: bool = Field(description="True if the typed form already is the lemma.")


def make_generative_lemmatizer(
    *,
    target_language_name: str,
    target_language_code: str | None = None,
    context_sentence: str | None = None,
    lemma_form_note: str | None = None,
    model=None,
):
    """Build the `lemmatize(text) -> lemma|None` callable for resolve_typed_word.

    `model` defaults to the saved generative LLM singleton; tests inject a
    fake with with_structured_output().
    """
    chain = (model or llm).with_structured_output(LemmaResult)
    language_label = target_language_name or target_language_code or "the target language"

    def lemmatize(text: str) -> str | None:
        context_line = f"\nContext sentence: {context_sentence}" if context_sentence else ""
        note = f" Language-specific dictionary convention: {lemma_form_note}" if lemma_form_note else ""
        prompt = (
            f"A learner typed the {language_label} word form below into a vocabulary form. "
            f"Return its dictionary-form lemma (the form dictionaries list). "
            f"For inflected forms, follow the standard dictionary convention for {language_label}.{note} "
            f"If the typed form already is the lemma, return it unchanged and set "
            f"already_lemma=true.{context_line}\n\nTyped form: {text}"
        )
        try:
            result = chain.invoke(prompt)
        except Exception:
            return None
        parsed = result if isinstance(result, LemmaResult) else LemmaResult(**result)
        lemma = (parsed.lemma or "").strip()
        return lemma or None

    return lemmatize
