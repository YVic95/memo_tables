import os
from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from graphs.category_table_config import CATEGORY_CONFIG
from graphs.models import AdjectiveTableLayout
from graphs.states import GenerateTableState
from graphs.nodes.fetch_rule_category_node import fetch_rule_category_node
from graphs.nodes.generate_category_table_node import generate_category_table_node
from graphs.nodes.generate_general_table_node import generate_general_table_node
from graphs.nodes.generate_fragmented_tables_node import generate_fragmented_tables_node

load_dotenv()
# LangSmith tracing is opt-in only (monthly trace quota): enable solely
# when LANGSMITH_TRACING=true is set explicitly in env/.env. Never force it.
if os.getenv("LANGSMITH_TRACING", "").lower() in ("true", "1"):
    os.environ["LANGSMITH_API_KEY"] = os.getenv("LANGSMITH_API_KEY") or ""
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_PROJECT"] = os.getenv("LANGCHAIN_PROJECT_NAME") or ""
else:
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"

FRAGMENT_THRESHOLD = 3

CATEGORY_ROUTES = {
    "verb": "generate_category_table",
    "noun": "generate_category_table",
    "pronoun": "generate_category_table",
    "adjective": "generate_category_table",
    "adverb": "generate_category_table",
}

def route_by_category(state: GenerateTableState) -> str:
    slug = state.get("word_category_slug", "")
    return CATEGORY_ROUTES.get(slug, "generate_general_table")


def route_after_table(state: GenerateTableState) -> str:
    tables = state.get("general_tables") or []
    if not tables:
        return END
    
    config = CATEGORY_CONFIG.get(state.get("word_category_slug") or "")
    if config is not None and config.never_fragments:
        return END
    table = tables[0]
    if state.get("word_category_slug") == "adjective":
        if table.get("adjective_table_layout") == AdjectiveTableLayout.adj_other:
            return END
        return "fragment"
    if state.get("word_category_slug") == "noun":
        return "fragment"
    if len(table.get("rows", [])) > FRAGMENT_THRESHOLD:
        return "fragment"
    return END

builder = StateGraph(GenerateTableState)

builder.add_node("fetch_rule_category", fetch_rule_category_node)
builder.add_node("generate_category_table", generate_category_table_node)
builder.add_node("generate_general_table", generate_general_table_node)
builder.add_node("generate_fragmented_tables", generate_fragmented_tables_node)

builder.add_edge(START, "fetch_rule_category")
builder.add_conditional_edges(
    "fetch_rule_category",
    route_by_category,
    {
        "generate_category_table": "generate_category_table",
        "generate_general_table": "generate_general_table",
    },
)
builder.add_conditional_edges(
    "generate_category_table",
    route_after_table,
    {"fragment": "generate_fragmented_tables", END: END},
)
builder.add_conditional_edges(
    "generate_general_table",
    route_after_table,
    {"fragment": "generate_fragmented_tables", END: END},
)
builder.add_edge("generate_fragmented_tables", END)

graph = builder.compile()
