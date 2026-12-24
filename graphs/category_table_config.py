from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from langchain_core.prompts import BasePromptTemplate

from graphs.models import TableData
from graphs.prompts import (
    choose_adjective_table_prompt,
    generate_adjective_agreement_gender_table_prompt,
    generate_adjective_agreement_number_table_prompt,
    generate_adjective_gender_table_prompt,
    generate_adjective_number_table_prompt,
    generate_adjective_other_table_prompt,
    generate_adverb_table_prompt,
    generate_noun_table_prompt,
    generate_verb_table_prompt,
)
from graphs.states import GenerateTableState
from graphs.table_validators import (
    validate_adjective_other_table,
    validate_adjective_pair_table,
    validate_adverb_table,
    validate_noun_table,
)

TableValidator = Callable[[TableData], None]
CompanionContext = Callable[[TableData], dict[str, str]]
ClassifierInput = Callable[[GenerateTableState], dict[str, str]]


@dataclass(frozen=True)
class LayoutPolicy:
    """Generation and validation policy for one declared table layout."""

    prompt_role: str | None = None
    validator: TableValidator | None = None
    companion_prompt_role: str | None = None
    companion_context: CompanionContext | None = None
    companion_validator: TableValidator | None = None
    companion_layout: str | None = None
    # Layout the entry table must carry. Defaults to the route key; set when
    # one classifier choice fans out to tables with different layouts
    # (agreement: choice "adj_agreement", entry "adj_agreement_number").
    entry_layout: str | None = None


@dataclass(frozen=True)
class CategoryConfig:
    """Prompt and table-generation policy for one word category."""

    prompt: BasePromptTemplate | None = None
    validator: TableValidator | None = None
    prompt_roles: Mapping[str, BasePromptTemplate] = field(default_factory=dict)
    classifier_prompt: BasePromptTemplate | None = None
    classifier_input: ClassifierInput | None = None
    entry_prompt_role: str | None = None
    layout_field: str | None = None
    layout_validator: TableValidator | None = None
    layout_routes: Mapping[str, LayoutPolicy] = field(default_factory=dict)
    never_fragments: bool = False


def adjective_rule_text(state: GenerateTableState) -> dict[str, str]:
    return {
        "rule_name": state.get("rule_name") or "",
        "rule_description": state.get("rule_description") or "",
    }


def adjective_avoid_phrases(entry_table: TableData) -> dict[str, str]:
    """Form-cell phrases of the entry table, to keep the companion fresh.

    The agreement by-gender prompt receives these as {avoid_phrases}
    and must choose different adjectives and carrier nouns.
    """
    phrases: list[str] = []
    for row in entry_table.rows:
        for index in (0, 4):
            if index < len(row.cells):
                phrase = (row.cells[index] or "").replace("*", "").strip()
                if phrase:
                    phrases.append(phrase)
    seen: set[str] = set()
    unique: list[str] = []
    for phrase in phrases:
        key = phrase.lower()
        if key not in seen:
            seen.add(key)
            unique.append(phrase)
    return {"avoid_phrases": ", ".join(unique)}


# Word-ingestion pipeline routing (plan §4): closed-class (light) word types
# have a finite inventory covered by existing rules and go through the light
# path; open-class (full) types go through the full pipeline per word. This
# is fixed data decided once by the admin — never asked of the decision
# model per word (§4.4). A future word_categories.pipeline_mode column can
# replace this dict if admin editing is wanted (Phase 5, optional).
#
# proper_noun is NEITHER: names are an open, unbounded set (new people,
# places, brands forever), so they can never form a closable inventory —
# and they have no paradigm, translation, or exercises to generate, so the
# full pipeline fits no better. They are stub-only: a BaseWord row is
# created on demand when a sentence segment or manual entry needs one
# (plan §7), with no inventory, suitability, or generation. (Reclassified
# from light, A.13 follow-up — the old "light" filing was wrong.)
FULL_CLASS_SLUGS = frozenset({"noun", "verb", "adjective", "adverb"})
LIGHT_CLASS_SLUGS = frozenset(
    {
        "article",
        "preposition",
        "conjunction",
        "pronoun",
        "determiner",
        "interjection",
        "numeral",
        "composite",
        "particle",
    }
)
STUB_CLASS_SLUGS = frozenset({"proper_noun"})
PIPELINE_MODES: dict[str, str] = {
    **{slug: "full" for slug in sorted(FULL_CLASS_SLUGS)},
    **{slug: "light" for slug in sorted(LIGHT_CLASS_SLUGS)},
    **{slug: "stub" for slug in sorted(STUB_CLASS_SLUGS)},
}


def pipeline_mode_for_slug(slug: str) -> str:
    """Return 'full' or 'light' for a word-category slug; raise if unknown."""
    try:
        return PIPELINE_MODES[slug]
    except KeyError:
        raise ValueError(f"Unknown word category slug: {slug!r}") from None


def is_light_class_slug(slug: str) -> bool:
    return slug in LIGHT_CLASS_SLUGS


def is_full_class_slug(slug: str) -> bool:
    return slug in FULL_CLASS_SLUGS


def is_stub_class_slug(slug: str) -> bool:
    return slug in STUB_CLASS_SLUGS


CATEGORY_CONFIG: dict[str, CategoryConfig] = {
    "verb": CategoryConfig(prompt=generate_verb_table_prompt),
    "adverb": CategoryConfig(
        prompt=generate_adverb_table_prompt,
        validator=validate_adverb_table,
        never_fragments=True,
    ),
    "noun": CategoryConfig(
        prompt=generate_noun_table_prompt,
        validator=validate_noun_table,
    ),
    "adjective": CategoryConfig(
        prompt_roles={
            "number": generate_adjective_number_table_prompt,
            "gender": generate_adjective_gender_table_prompt,
            "agreement_number": generate_adjective_agreement_number_table_prompt,
            "agreement_gender": generate_adjective_agreement_gender_table_prompt,
            "other": generate_adjective_other_table_prompt,
        },
        classifier_prompt=choose_adjective_table_prompt,
        classifier_input=adjective_rule_text,
        layout_field="adjective_table_layout",
        layout_routes={
            "adj_number": LayoutPolicy(
                prompt_role="number",
                validator=validate_adjective_pair_table,
            ),
            "adj_gender": LayoutPolicy(
                prompt_role="gender",
                validator=validate_adjective_pair_table,
            ),
            "adj_agreement": LayoutPolicy(
                prompt_role="agreement_number",
                validator=validate_adjective_pair_table,
                companion_prompt_role="agreement_gender",
                companion_context=adjective_avoid_phrases,
                companion_validator=validate_adjective_pair_table,
                companion_layout="adj_agreement_gender",
                entry_layout="adj_agreement_number",
            ),
            "adj_other": LayoutPolicy(
                prompt_role="other",
                validator=validate_adjective_other_table,
            ),
        },
    ),
}
