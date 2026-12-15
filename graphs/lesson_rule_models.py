from typing import Literal

from pydantic import BaseModel, Field


class ProposedNewCanonicalRule(BaseModel):
    name: str = Field(description="Canonical rule name in the learner's native language")
    description: str = Field(description="Canonical rule description in the learner's native language")
    level: Literal["A1", "A2", "B1", "B2", "C1", "C2"] = Field(
        description="Estimated CEFR level for this canonical rule"
    )


class ProposedNewGrammarRule(BaseModel):
    name: str = Field(description="Specific grammar-rule name in the learner's native language")
    description: str = Field(description="Concise explanation in the learner's native language")
    category_key: str = Field(description="One supplied CATEGORY key matching the lesson step's category")
    canonical_rule_key: str | None = Field(
        default=None,
        description="A supplied CANONICAL key matching the category, if an existing canonical entry fits",
    )
    new_canonical_rule: ProposedNewCanonicalRule | None = Field(
        default=None,
        description="Draft a canonical entry when no suitable supplied CANONICAL entry exists",
    )


class LessonStepRuleDecision(BaseModel):
    step_number: int
    outcome: Literal["existing_rule", "new_rule", "no_rule"]
    rationale: str = Field(description="Decision rationale written in the learner's native language")
    existing_rule_key: str | None = None
    new_rule: ProposedNewGrammarRule | None = None


class LessonMappingChatResponse(BaseModel):
    assistant_message: str = Field(
        max_length=4000,
        description="Brief, helpful response to the admin, written in the learner's native language",
    )
    decisions: list[LessonStepRuleDecision] = Field(
        description="A complete recommendation for every ordered lesson step"
    )
