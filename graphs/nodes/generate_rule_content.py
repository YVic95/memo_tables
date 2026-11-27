from graphs.llm import llm
from graphs.prompts import (
    adjective_rule_content_prompt,
    general_rule_content_prompt,
    noun_rule_content_prompt,
    verb_rule_content_prompt,
)
from graphs.states import InitialRuleState

CONTENT_PROMPTS = {
    "noun": noun_rule_content_prompt,
    "adjective": adjective_rule_content_prompt,
    "verb": verb_rule_content_prompt,
}

# Fixed-template dual-behavior sentence (native language) closing the learning
# content of every secondary-set adverb rule (e.g. mucho/mismo): the name
# stays unchanged, the description ends with this sentence.
ADVERB_DUAL_BEHAVIOR_SENTENCE = (
    "This word has a dual use: as an adverb it is invariable, "
    "as an adjective it agrees in gender and number with the noun it modifies."
)


def _is_dual_adverb_rule(state: InitialRuleState) -> bool:
    if state.get("word_category_slug") != "adverb":
        return False
    return bool(
        state.get("secondary_word_category_slug")
        or state.get("secondary_word_category_id")
    )


def generate_rule_content_node(state: InitialRuleState) -> InitialRuleState:
    prompt = CONTENT_PROMPTS.get(state.get("word_category_slug"), general_rule_content_prompt)
    pipe = prompt | llm
    result = pipe.invoke({
        "native_language": state["native_language"],
        "target_language": state["target_language"],
        "rule_title": state["rule_title"],
        "rule_explanation": state["rule_explanation"],
    })

    content = result.content
    if _is_dual_adverb_rule(state):
        stripped = (content or "").rstrip()
        if not stripped.endswith(ADVERB_DUAL_BEHAVIOR_SENTENCE):
            content = (
                f"{stripped}\n\n{ADVERB_DUAL_BEHAVIOR_SENTENCE}"
                if stripped
                else ADVERB_DUAL_BEHAVIOR_SENTENCE
            )

    return {
        **state,
        "full_content": content,
    }
