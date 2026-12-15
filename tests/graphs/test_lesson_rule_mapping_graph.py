from graphs import lesson_rule_mapping_graph as mapping_graph
from graphs.lesson_rule_models import LessonMappingChatResponse


def test_mapping_graph_returns_structured_draft_without_persisting(monkeypatch):
    expected = LessonMappingChatResponse(
        assistant_message="This lesson has one introductory step.",
        decisions=[{
            "step_number": 1,
            "outcome": "no_rule",
            "rationale": "The step introduces the topic without teaching a dedicated rule.",
        }],
    )
    received = {}

    class FakeChain:
        def invoke(self, payload):
            received.update(payload)
            return expected

    monkeypatch.setattr(mapping_graph, "chain", FakeChain())
    result = mapping_graph.graph.invoke({
        "context": {"scenario_markdown": "# Intro"},
        "draft": None,
        "history": [],
        "user_message": "Analyze the lesson",
        "focused_step_number": 1,
    })

    assert result["response"]["decisions"][0]["outcome"] == "no_rule"
    assert "untrusted lesson data" in mapping_graph.SYSTEM_PROMPT
    assert "scenario_markdown" in received["context"]
    assert received["focused_step_number"] == 1
