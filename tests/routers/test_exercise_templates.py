import asyncio
import json
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image
from starlette.datastructures import Headers

from graphs.exercise_template_models import ExerciseBlueprint
from graphs.exercise_template_models import ExerciseTypeCandidate, SUPPORTED_EXERCISE_KINDS
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from routers.exercise_templates import (
    HINT_IMAGE_MAX_DIMENSION,
    GeneratePlanRequest,
    GenerateBlueprintRequest,
    SaveBlueprintRequest,
    _first_shape_issue,
    _optimize_hint_image,
    delete_blueprint,
    generate_blueprint,
    save_blueprint,
    plan_rule_exercises,
    upload_template_image,
)


def test_first_shape_issue_points_at_bad_slot():
    bad = {"table": {"kinds": ["sentenceTransformation"], "cells": [[{
        "value": ["x"],
        "slots": [{"kind": "sentenceTransformation",
                   "sentence": [{"kind": "word", "text": "Yo"}]}],
    }]]}}
    assert _first_shape_issue(bad) == (
        "/table/cells/0/0/slots/0/sentence (needs exactly one blank without parts)"
    )
    good = {"table": {"kinds": ["sentenceTransformation"], "cells": [[{
        "value": ["hablo"],
        "slots": [{"kind": "sentenceTransformation",
                   "sentence": [{"kind": "word", "text": "Yo"},
                                {"kind": "blank", "id": "b1"}]}],
    }]]}}
    assert _first_shape_issue(good) is None
    tiles = {"items": [{"response": {"kind": "letterTiles", "letters": ["a"], "answer": "ab"}}]}
    assert _first_shape_issue(tiles) == (
        "/items/0/response/letters (tiles must reproduce the answer exactly)"
    )


def test_blueprints_are_saved_and_deleted_individually(db_session, grammar_rule):
    blueprint = ExerciseBlueprint.model_validate({
        "kind": "table",
        "priority": "high",
        "word_types": ["noun"],
        "word_subtypes": ["gender_exception"],
        "rationale": "Makes the rule's contrast visible.",
        "blueprint": "Display the two-by-two form table.",
        "sources": ["grammar rule"],
        "example": {"table": {"rows": [], "columns": [], "cells": []}},
        "annotations": [],
        "image_hints": [],
        "image_assets": [],
    })
    first = save_blueprint(
        grammar_rule.id,
        "table",
        SaveBlueprintRequest(
            expected_version=None,
            learning_objective="Choose the form that agrees.",
            blueprint=blueprint,
        ),
        {},
        db_session,
    )
    assert first["saved"]["version"] == 1
    assert [item["kind"] for item in first["saved"]["template"]["exercise_blueprints"]] == ["table"]
    assert first["saved"]["template"]["exercise_blueprints"][0]["word_types"] == ["noun"]
    assert first["saved"]["template"]["exercise_blueprints"][0]["word_subtypes"] == ["gender_exception"]

    deleted = delete_blueprint(grammar_rule.id, "table", 1, {}, db_session)
    assert deleted["saved"]["version"] == 2
    assert deleted["saved"]["template"]["exercise_blueprints"] == []
    assert db_session.query(GrammarRuleExerciseTemplate).filter_by(
        grammar_rule_id=grammar_rule.id
    ).one().version == 2


def test_unambiguous_example_failure_omits_candidate_without_blueprint_save(
    db_session, grammar_rule, monkeypatch
):
    class NoExampleGraph:
        def invoke(self, _state):
            return {"response": {
                "can_generate": False,
                "unavailable_reason": "The lesson does not show enough number cues.",
                "assistant_message": "This type would be ambiguous.",
                "blueprint": {
                    "kind": "variantSelection",
                    "priority": "high",
                    "rationale": "Candidate rationale.",
                    "blueprint": "Candidate design.",
                    "sources": [],
                    "example_json": "{}",
                    "annotations": [],
                    "image_hints": [],
                },
            }}

    monkeypatch.setattr("routers.exercise_templates.blueprint_graph", NoExampleGraph())
    candidate = ExerciseTypeCandidate(
        kind="variantSelection", priority="high", rationale="Candidate rationale.",
        blueprint="Candidate design.", sources=[],
    )
    result = generate_blueprint(
        grammar_rule.id,
        "variantSelection",
        GenerateBlueprintRequest(candidate=candidate),
        {},
        db_session,
    )
    assert result["can_generate"] is False
    assert "number cues" in result["unavailable_reason"]
    assert db_session.query(GrammarRuleExerciseTemplate).count() == 0


def test_plan_returns_every_unapproved_kind_as_candidate_or_excluded(db_session, grammar_rule, monkeypatch):
    class PartialPlanGraph:
        def invoke(self, _state):
            return {"response": {
                "assistant_message": "One type is clearly supported.",
                "learning_objective": "Practice noun gender.",
                "candidates": [{
                    "kind": "table", "priority": "high", "rationale": "Shows agreement.",
                    "blueprint": "Make a concise grid.", "sources": [],
                }],
                "excluded": [],
            }}

    monkeypatch.setattr("routers.exercise_templates.plan_graph", PartialPlanGraph())
    result = plan_rule_exercises(grammar_rule.id, GeneratePlanRequest(), {}, db_session)
    kinds = {item["kind"] for item in result["candidates"] + result["excluded"]}
    assert kinds == set(SUPPORTED_EXERCISE_KINDS)
    assert len(result["excluded"]) == len(SUPPORTED_EXERCISE_KINDS) - 1


def test_plan_surfaces_possible_duplicate_warning_without_blocking_candidates(
    db_session, grammar_rule, monkeypatch
):
    class SimilarPlanGraph:
        def invoke(self, _state):
            shared = {
                "priority": "high",
                "rationale": "Practice the example meaning.",
                "blueprint": "Read the lesson sentence and pick its English meaning.",
                "sources": ["Step 1: Example A"],
            }
            return {"response": {
                "assistant_message": "Two useful formats.",
                "learning_objective": "Understand the example.",
                "candidates": [
                    {"kind": "translationChoice", **shared},
                    {"kind": "translationMatch", **shared},
                ],
                "excluded": [],
            }}

    monkeypatch.setattr("routers.exercise_templates.plan_graph", SimilarPlanGraph())
    result = plan_rule_exercises(grammar_rule.id, GeneratePlanRequest(), {}, db_session)
    assert len(result["candidates"]) == 2
    assert len(result["overlap_warnings"]) == 1
    assert "Review" in result["overlap_warnings"][0]


def test_force_generation_requires_admin_explanation(db_session, grammar_rule):
    candidate = ExerciseTypeCandidate(
        kind="translationSpelling", priority="medium", rationale="Not recommended.",
        blueprint="Plan says spelling is a weak fit.", sources=[],
    )
    with pytest.raises(HTTPException, match="Explain why"):
        generate_blueprint(
            grammar_rule.id,
            "translationSpelling",
            GenerateBlueprintRequest(candidate=candidate, force_generate=True, override_reason=" "),
            {},
            db_session,
        )


def test_blueprint_with_image_hint_saves_before_image_upload(db_session, grammar_rule):
    blueprint = ExerciseBlueprint.model_validate({
        "kind": "table",
        "priority": "high",
        "rationale": "Makes the rule's contrast visible.",
        "blueprint": "Display the two-by-two form table.",
        "sources": ["grammar rule"],
        "example": {"table": {
            "rows": [{"id": "r1", "label": "Feminine", "translation": "feminine"}],
            "columns": [{"id": "c1", "label": "Singular", "translation": "singular"}],
            "cells": [],
        }},
        "annotations": [],
        "image_hints": [{
            "target_pointer": "/table/rows/0",
            "prompt": "A simple icon for feminine nouns",
            "alt_text": "Feminine noun symbol",
        }],
        "image_assets": [],
    })
    result = save_blueprint(
        grammar_rule.id,
        "table",
        SaveBlueprintRequest(
            expected_version=None,
            learning_objective="Choose the form that agrees.",
            blueprint=blueprint,
        ),
        {},
        db_session,
    )
    saved = result["saved"]["template"]["exercise_blueprints"][0]
    assert saved["image_hints"][0]["target_pointer"] == "/table/rows/0"
    assert saved["image_assets"] == []
    assert saved["example"]["table"]["rows"][0]["label"] == "Feminine"


def _png_bytes(size=(1200, 900), mode="RGBA") -> bytes:
    buffer = BytesIO()
    if mode == "RGBA":
        image = Image.new("RGBA", size, (90, 140, 200, 255))
        image.putpixel((0, 0), (0, 0, 0, 0))
    else:
        image = Image.new(mode, size, (90, 140, 200))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_generate_blueprint_keeps_admin_selected_word_types(db_session, grammar_rule, monkeypatch):
    class BlueprintGraph:
        def invoke(self, _state):
            return {"response": {
                "can_generate": True,
                "unavailable_reason": "",
                "assistant_message": "Ready.",
                "blueprint": {
                    "kind": "table",
                    "priority": "low",
                    "rationale": "Simple reason.",
                    "blueprint": "Simple design.",
                    "sources": [],
                    "example_json": json.dumps({"table": {
                        "rows": [{"id": "r1", "label": "Form", "translation": "form", "table_no": 1, "position": 0}],
                        "columns": [{"id": "c1", "label": "Example", "translation": "example"}],
                        "kinds": ["table"],
                        "cells": [[{"value": ["la"], "slots": [{"kind": "table", "value": "la"}]}]],
                    }}),
                    "annotations": [],
                    "image_hints": [],
                },
            }}

    monkeypatch.setattr("routers.exercise_templates.blueprint_graph", BlueprintGraph())
    candidate = ExerciseTypeCandidate(
        kind="table",
        priority="high",
        word_types=["noun", "verb"],
        rationale="Simple reason.",
        blueprint="Simple design.",
        sources=[],
    )
    result = generate_blueprint(
        grammar_rule.id,
        "table",
        GenerateBlueprintRequest(candidate=candidate),
        {},
        db_session,
    )
    assert result["blueprint"]["priority"] == "high"
    assert result["blueprint"]["word_types"] == ["noun", "verb"]


def test_optimize_hint_image_downscales_and_converts_to_webp():
    original = _png_bytes((1200, 900))
    optimized = _optimize_hint_image(original)

    with Image.open(BytesIO(optimized)) as image:
        assert image.format == "WEBP"
        assert image.size == (HINT_IMAGE_MAX_DIMENSION, HINT_IMAGE_MAX_DIMENSION * 3 // 4)
    assert len(optimized) < len(original)


def test_optimize_hint_image_keeps_small_images_and_transparency():
    original = _png_bytes((64, 48))
    optimized = _optimize_hint_image(original)

    with Image.open(BytesIO(optimized)) as image:
        assert image.format == "WEBP"
        assert image.size == (64, 48)
        assert image.mode == "RGBA"


def test_optimize_hint_image_rejects_undecodable_upload():
    with pytest.raises(HTTPException, match="valid image"):
        _optimize_hint_image(b"\x89PNG\r\n\x1a\nnot-really-a-png")


def test_upload_template_image_stores_optimized_webp(db_session, grammar_rule, monkeypatch):
    stored = {}

    class FakeStorage:
        def put_object(self, **kwargs):
            stored.update(kwargs)

    monkeypatch.setattr("routers.exercise_templates._storage_client", lambda: FakeStorage())
    upload = UploadFile(
        file=BytesIO(_png_bytes((1200, 900))),
        filename="apples.png",
        headers=Headers({"content-type": "image/png"}),
    )

    result = asyncio.run(upload_template_image(
        grammar_rule.id, "table", {}, db_session, file=upload, target_pointer="/table/rows/0"
    ))

    assert stored["Key"].endswith(".webp")
    assert stored["ContentType"] == "image/webp"
    assert stored["Body"] == _optimize_hint_image(_png_bytes((1200, 900)))
    with Image.open(BytesIO(stored["Body"])) as image:
        assert image.format == "WEBP"
        assert max(image.size) <= HINT_IMAGE_MAX_DIMENSION
    assert result["image"]["content_type"] == "image/webp"
    assert result["image"]["file_name"] == "apples.webp"
    assert result["image"]["target_pointer"] == "/table/rows/0"
