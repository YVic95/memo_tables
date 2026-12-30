"""Variation-first generative sentence/item content (plan §7.4, Phase 4).

One structured call per exercise instance returns segments (surface text +
lemma + category guess per token), gap options, or wrong-sentence variants
depending on kind. The only hard constraint is the target word/form
(§7.4): variation is supplied as explicit per-request parameters rotated
by the caller (`context["variation"]`), never as existing-vocabulary
conditioning. Language knowledge lives in the agent; the writer validates
the hard constraints deterministically before persisting.

Return contract per kind (the writer rejects non-conforming returns):
- sentenceGapChoice: `segments` PLUS `options` — at least two distinct
  one-token texts including the target exactly once.
- correctError: `segments` PLUS non-empty `wrong_sentences`.
- table/sentenceTransformation cells: `segments` only; include
  `row_label` in any per-cell frame seed so rounds dispatch per cell.
"""

from pydantic import BaseModel, Field

from graphs.llm import llm


class GeneratedSegment(BaseModel):
    text: str = Field(description="Surface token as it appears in the sentence (single token; keep punctuation attached).")
    base_word: str = Field(description="Dictionary lemma of this token.")
    category_slug: str = Field(default="", description="Best-guess word-category slug for this token.")
    is_target: bool = Field(default=False, description="True for the segment(s) carrying the target word/form.")
    part_index: int = Field(default=-1, description="For multi-part targets: which part of the target form this segment is (0-based). -1 when not applicable.")


class GeneratedContentResult(BaseModel):
    segments: list[GeneratedSegment] = Field(default_factory=list)
    options: list[str] = Field(
        default_factory=list,
        description="sentenceGapChoice only: answer options including the target text exactly once.",
    )
    wrong_sentences: list[str] = Field(
        default_factory=list,
        description="correctError only: complete incorrect variants of the sentence.",
    )


def make_generative_sentence_generator(*, target_language_name: str, category_slugs: list[str] | None = None, model=None):
    """Structured-call factory matching the generator callable the writer
    accepts: fn(context) -> {segments, options, wrong_sentences} (dicts).
    Context keys: kind, word_text, rule_name, target_text, targets
    ([{part_index, text, base_word}]), variation (dict of strings),
    blueprint_text (optional design hint), avoid_skeletons (optional
    [{skeleton, count}] most-used frames for this word to vary away
    from), skeleton_attempt (optional int retry counter)."""
    chain = (model or llm).with_structured_output(GeneratedContentResult)
    slugs = ", ".join(category_slugs or []) or "(best guess)"

    def generate(context: dict) -> dict:
        kind = context.get("kind", "")
        targets = context.get("targets") or [
            {"part_index": 0, "text": context.get("target_text", ""), "base_word": context.get("word_text", "")}
        ]
        target_lines = "\n".join(
            f"- part {t.get('part_index', i)}: text={t.get('text')!r} lemma={t.get('base_word')!r}"
            for i, t in enumerate(targets)
        )
        variation = context.get("variation") or {}
        variation_text = "; ".join(f"{k}: {v}" for k, v in variation.items()) or "a natural everyday sentence"
        kind_instructions = {
            "sentenceGapChoice": (
                "Return ONE sentence containing the target segment(s), plus options: "
                "2-4 distinct one-token options including each target text exactly once "
                "(for a single-part target, the correct option is that target text)."
            ),
            "sentenceGapLetters": (
                "Return ONE sentence containing the target segment(s). Options are not needed."
            ),
            "correctError": (
                "Return ONE correct sentence containing the target segment(s), plus "
                "wrong_sentences: 1-3 complete incorrect variants of that sentence, each "
                "differing from the correct sentence ONLY in the target segment(s) "
                "(a plausible wrong form of the same word)."
            ),
        }.get(kind, "Return ONE natural sentence containing the target segment(s).")
        prompt = (
            f"Write exercise content in {target_language_name} for the word "
            f"'{context.get('word_text', '')}' (grammar rule: {context.get('rule_name', '')}).\n"
            f"Target segment(s) that MUST appear verbatim, marked is_target=true:\n{target_lines}\n"
            f"Variation parameters for this request: {variation_text}. "
            "Invent a natural, simple sentence following them; do not reuse a memorized "
            "textbook sentence.\n"
            f"{kind_instructions}\n"
            "Return the sentence as segments: one segment per token (keep attached "
            "punctuation on its token), each with its dictionary lemma as base_word and a "
            "best-guess category_slug from: "
            f"{slugs}. Mark exactly the target segment(s) is_target=true and give their "
            "part_index. Segments joined by single spaces must read as the complete sentence."
        )
        if context.get("blueprint_text"):
            prompt += f"\nExercise design hint: {context['blueprint_text']}"
        avoid = context.get("avoid_skeletons") or []
        avoid_texts = [
            str(entry.get("skeleton") or "").strip()
            for entry in avoid
            if isinstance(entry, dict) and str(entry.get("skeleton") or "").strip()
        ]
        if avoid_texts:
            prompt += (
                "\nThese sentence frames are already overused for this word — "
                "write a structurally different sentence (vary wording, verb, "
                "timeframe, or details), do not reuse any of them:\n"
                + "\n".join(f"- {text}" for text in avoid_texts)
            )
        result = chain.invoke(prompt)
        parsed = (
            result
            if isinstance(result, GeneratedContentResult)
            else GeneratedContentResult(**result)
        )
        return {
            "segments": [seg.model_dump() for seg in parsed.segments],
            "options": list(parsed.options or []),
            "wrong_sentences": list(parsed.wrong_sentences or []),
        }

    return generate
