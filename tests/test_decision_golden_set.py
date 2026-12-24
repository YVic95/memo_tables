import json
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent.parent / "data" / "decision_golden_set.json"


def _cases():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"]


def test_golden_set_has_a_few_hundred_cases_with_ambiguous_coverage():
    cases = _cases()
    assert len(cases) >= 250
    assert len({c["id"] for c in cases}) == len(cases)  # unique ids
    ambiguous = [c for c in cases if c["source"] == "ambiguous"]
    assert len(ambiguous) >= 25
    families = {c["family"] for c in cases}
    assert families == {"classification", "suitability"}
    bands = {c["expected_band"] for c in cases}
    assert bands == {"accept", "skip", "review"}
    for case in cases:
        assert case["label_reason"]
        if case["family"] == "classification":
            assert case["candidates"] and case["acceptable_categories"]
        else:
            assert case["blueprint"]["kind"]
