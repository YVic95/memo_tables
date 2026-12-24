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
        prompt = (
            f"Give the {target_language_name} forms of the word '{word_text}' for each "
            f"paradigm row below. Each form must be a single token (no spaces). "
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
        return {
            (entry.table_no, entry.position): entry.form
            for entry in parsed.forms
            if entry.form is not None and " " not in entry.form
        }

    return generate_forms
