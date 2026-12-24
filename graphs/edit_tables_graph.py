"""
    Edits an existing grammar table based on user instructions, in memory.
"""
import os
from dotenv import load_dotenv
from langgraph.graph import StateGraph, START, END
from graphs.states import EditTableState
from graphs.nodes.edit_tables import edit_tables_node
from core.checkpointer import saver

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

builder = StateGraph(EditTableState)

builder.add_node("edit_tables", edit_tables_node)

builder.add_edge(START, "edit_tables")
builder.add_edge("edit_tables", END)

graph = builder.compile(checkpointer=saver)
