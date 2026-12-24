import copy
import uuid

from services.exercise_content_hash import compute_content_hash


def _content(**overrides):
    content = {
        "grammar_rule_id": "rule-1",
        "scenario_step_id": "step-1",
        "kind": "table",
        "cells": [{"value": "la mesa", "parts": [{"role": "noun", "value": "mesa"}]}],
    }
    content.update(overrides)
    return content


def test_hash_is_stable_across_key_order_and_generated_ids():
    first = _content(id=str(uuid.uuid4()))
    second = {
        "cells": [{"parts": [{"value": "mesa", "role": "noun", "id": "part-9"}], "value": "la mesa", "id": "cell-3"}],
        "kind": "table",
        "scenario_step_id": "step-1",
        "grammar_rule_id": "rule-1",
        "content_hash": "previous-hash",
    }
    assert compute_content_hash(first) == compute_content_hash(second)


def test_hash_differs_for_different_step_value_or_kind():
    base = compute_content_hash(_content())
    assert compute_content_hash(_content(scenario_step_id="step-2")) != base
    assert compute_content_hash(_content(kind="translationMatch")) != base
    changed = _content()
    changed["cells"][0]["value"] = "el mesa"
    assert compute_content_hash(changed) != base


def test_hash_preserves_unicode_and_list_order_without_mutating_input():
    content = _content(cells=[{"value": "el árbol"}, {"value": "la casa"}])
    snapshot = copy.deepcopy(content)

    digest = compute_content_hash(content)
    assert content == snapshot
    assert len(digest) == 64
    reordered = _content(cells=list(reversed(content["cells"])))
    assert compute_content_hash(reordered) != digest
