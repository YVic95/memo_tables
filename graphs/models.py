import uuid
from enum import StrEnum
from pydantic import BaseModel, Field, field_validator
from typing import Any, Literal

MAX_SIMILAR_RULES_SHOWN = 3
MAX_RULE_CARDS_SUGGESTIONS = 15

class MessageRole(StrEnum):
    user = "user"
    assistant = "assistant"

class MessageType(StrEnum):
    text = "text"
    proposed_rules = "proposed_rules"
    full_rule = "full_rule"
    table = "table"
    save_confirmation = "save_confirmation"
    skeleton_table_replacement = "skeleton_table_replacement"
    table_deleted = "table_deleted"
    duplicate_warning = "duplicate_warning"
    info = "info"

class NounTableLayout(StrEnum):
    noun_number = "noun_number"
    noun_gender = "noun_gender"

class AdjectiveTableLayout(StrEnum):
    adj_number = "adj_number"
    adj_gender = "adj_gender"
    adj_agreement_number = "adj_agreement_number"
    adj_agreement_gender = "adj_agreement_gender"
    adj_other = "adj_other"
    adj_agreement = "adj_agreement"


class AdjectiveTableLayoutClassification(BaseModel):
    adjective_table_layout: AdjectiveTableLayout = Field(
        description=(
            "Layout of an adjective rule: 'adj_number' for the "
            "singular/plural number-only table, 'adj_gender' for the "
            "masculine/feminine gender-only table, 'adj_agreement' for "
            "agreement (the system generates both the 'adj_agreement_number' "
            "and 'adj_agreement_gender' generals), 'adj_other' for other "
            "adjective rules."
        ),
    )


class CatalogRule(BaseModel):
    title: str = Field(description="Short name of the grammar/language rule")
    explanation: str = Field(
        description=
        """
            Clear explanation of the rule, written in the user's native language.
            Keep it short and explain why the learner should know this rule.
        """
    )
    canonical_rule_id: uuid.UUID = Field(
        description="The id of the catalog entry this rule was chosen from"
    )

class ProposedCatalogRules(BaseModel):
    rules: list[CatalogRule] = Field(
        description=(
            f"Up to {MAX_RULE_CARDS_SUGGESTIONS} rules chosen from the injected catalog candidates"
        )
    )

class ProposeMissingRulesRequest(BaseModel):
    type: Literal["propose_missing_rules"]
    language_pair_id: uuid.UUID

class InitialRuleRequest(BaseModel):
    type: Literal["initial_rule"]
    language_pair_id: uuid.UUID
    title: str
    explanation: str
    canonical_rule_id: uuid.UUID

class CheckSimilarRequest(BaseModel):
    type: Literal["check_similar"]
    language_pair_id: uuid.UUID
    title: str
    explanation: str

class DuplicateJudgeResult(BaseModel):
    similar: bool = Field(
        description="Whether any existing rule teaches the same grammar rule as the proposed one"
    )
    matched_ids: list[uuid.UUID] = Field(
        default_factory=list,
        description=(
            f"Ids of the existing rules that teach the same grammar rule, best match "
            f"first and no more than {MAX_SIMILAR_RULES_SHOWN}. Fewer than "
            f"{MAX_SIMILAR_RULES_SHOWN} when only fewer are genuine duplicates; never "
            f"pad the list to fill it."
        ),
    )

class ExistingRule(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None

class DuplicateCheckResult(BaseModel):
    similar: bool = Field(
        description="Whether any existing rule teaches the same grammar rule as the proposed one"
    )
    existing_rules: list[ExistingRule] = Field(
        default_factory=list,
        description=(
            "The matching rules the card names, best-fitting first and capped at "
            f"{MAX_SIMILAR_RULES_SHOWN}. Fewer than {MAX_SIMILAR_RULES_SHOWN} when "
            "only fewer rules genuinely match; never padded."
        ),
    )

class RuleTranslation(BaseModel):
    name: str = Field(description="Name translated to the target language of user")
    description: str = Field(description="Description translated to the target language of user")

class TableRow(BaseModel):
    cells: list[str] = Field(description="Cell values for this row, one per column")
    row_position: int | None = Field(
        default=None,
        description="Position of this row within its table, as provided by the caller",
    )

class TableData(BaseModel):
    title: str = Field(description="Heading for this table")
    headers: list[str] = Field(description="Column headers")
    rows: list[TableRow] = Field(description="Table rows")
    fragmented_table_id: int | None = Field(
        default=None,
        description="1-based id for fragmented sub-tables; None for a regular table",
    )
    noun_table_layout: NounTableLayout | None = Field(
        default=None,
        description=(
            "Layout of a generated noun table: 'noun_number' for the "
            "singular/plural layout or 'noun_gender' for the masculine/feminine "
            "layout. None for non-noun tables."
        ),
    )
    adjective_table_layout: AdjectiveTableLayout | None = Field(
        default=None,
        description=(
            "Layout of a generated adjective table: 'adj_number' for the "
            "singular/plural number table, 'adj_gender' for the "
            "masculine/feminine gender table, 'adj_agreement_number' and "
            "'adj_agreement_gender' for the two agreement tables, "
            "'adj_other' for other adjective rules. "
            "None for non-adjective tables."
        ),
    )

class FragmentationOutput(BaseModel):
    should_fragment: bool = Field(description="Whether the table can be split into sub-tables")
    fragmentation_rationale: str = Field(description="Explanation of the fragmentation decision")
    tables: list[TableData] = Field(description="Sub-tables if fragmented, empty otherwise")

class AdverbDualTables(BaseModel):
    """Ordered pair of tables for a dual-nature adverb/adjective rule.

    Returned by a single LLM call: the adverb-use table (invariable use)
    followed by the adjective-use table (one row per inflected form).
    """

    adverb_table: TableData = Field(
        description="Adverb-use table: the rule's word used invariably as an adverb"
    )
    adjective_table: TableData = Field(
        description=(
            "Adjective-use table: the same word inflected as an adjective, "
            "one row per inflected form"
        )
    )

class GenerateTableRequest(BaseModel):
    grammar_rule_id: uuid.UUID
    language_pair_id: uuid.UUID

class DeducedBaseWord(BaseModel):
    word: str = Field(description="Base/dictionary form of the word in the target language")
    word_category_id: uuid.UUID = Field(description="The id of the word category assigned to this base word")
    surface_forms: list[str] = Field(description="The source surface forms (conjugated verb forms, noun forms, or example-sentence words) that map to this base word")

    @field_validator("surface_forms")
    @classmethod
    def dedupe_forms(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for form in v:
            key = form.lower()
            if key not in seen:
                seen.add(key)
                result.append(form)
        return result

class DeducedBaseWords(BaseModel):
    base_words: list[DeducedBaseWord] = Field(description="List of deduced base/dictionary word forms with their category ids and surface forms")

class TranslationPair(BaseModel):
    text: str = Field(description="An exact input item from the items list")
    translation: str = Field(description="Its translation into the learner's native language")

class Translations(BaseModel):
    translations: list[TranslationPair] = Field(description="One entry per input item")

class SaveTablesRequest(BaseModel):
    language_pair_id: uuid.UUID
    session_id: uuid.UUID
    grammar_rule_id: uuid.UUID
    tables: list[TableData]

class ChatMessageRequest(BaseModel):
    session_id: uuid.UUID
    role: MessageRole
    message_type: MessageType
    content: dict[str, Any]

class ChatSessionUpdate(BaseModel):
    workflow_step: str | None = Field(
        default=None,
        description="Marker of how far the chat workflow advanced: rule_saved, table_generated, editing_tables, saved_tables",
    )
    language_pair_id: uuid.UUID | None = Field(
        default=None,
        description="The language pair the session is about, used to build the session title",
    )
    rule_title: str | None = Field(
        default=None,
        description="Title of the rule picked for this session, used to build the session title",
    )