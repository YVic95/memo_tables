import os
from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from graphs.states import RuleCreationAgentState
from graphs.nodes.propose_rules_node import propose_rules_node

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

graph_builder = StateGraph(RuleCreationAgentState)

graph_builder.add_node("propose_rules", propose_rules_node)
graph_builder.add_edge(START, "propose_rules")
graph_builder.add_edge("propose_rules", END)

graph = graph_builder.compile()