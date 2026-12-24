import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "audit_blueprint_word_types.py"
_spec = importlib.util.spec_from_file_location("audit_blueprint_word_types", _SCRIPT)
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)

VALID = {"noun", "verb", "article", "adjective"}


def test_noun_only_on_verb_rule_is_suspect_backfill():
    status, proposed = audit.classify_word_types(["noun"], "verb", None, VALID)
    assert status == "suspect_backfill"
    assert proposed == ["noun", "verb"]


def test_noun_only_on_noun_rule_is_ok():
    status, proposed = audit.classify_word_types(["noun"], "noun", None, VALID)
    assert status == "ok"
    assert proposed is None


def test_empty_and_unknown_slugs_are_report_only():
    assert audit.classify_word_types([], "verb", None, VALID) == ("unclassified", None)
    assert audit.classify_word_types(["klingon"], "verb", None, VALID) == ("unknown_slug", None)


def test_missing_rule_category_proposes_union():
    status, proposed = audit.classify_word_types(["noun"], "article", "noun", VALID)
    assert status == "ok"  # secondary category present in word_types
    status, proposed = audit.classify_word_types(["adjective"], "article", None, VALID)
    assert status == "missing_rule_category"
    assert proposed == ["adjective", "article"]


def test_apply_fixes_unions_without_dropping_existing_slugs():
    template = {"exercise_blueprints": [
        {"kind": "table", "word_types": ["noun"]},
        {"kind": "translationMatch", "word_types": ["article"]},
        {"kind": "correctError", "word_types": []},
    ]}
    updated, changed = audit.apply_fixes(template, "article", None, VALID)
    assert changed == 1
    assert updated["exercise_blueprints"][0]["word_types"] == ["noun", "article"]
    assert updated["exercise_blueprints"][2]["word_types"] == []
    assert template["exercise_blueprints"][0]["word_types"] == ["noun"]  # input untouched
