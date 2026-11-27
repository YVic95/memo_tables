from graphs.states import InitialRuleState
from crud.rules import create_grammar_rule

def persist_rule_node(state: InitialRuleState) -> InitialRuleState:
    rule = create_grammar_rule(
        db=state["db"],
        title=state["rule_title"],
        description=state["rule_explanation"],
        language_id=state["target_language_id"],
        word_category_id=state["word_category_id"],
        secondary_word_category_id=state.get("secondary_word_category_id"),
        canonical_rule_id=state["canonical_rule_id"],
    )

    return {
        **state,
        "grammar_rule_id": rule.id,
    }