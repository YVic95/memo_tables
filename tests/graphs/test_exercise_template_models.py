import json

import pytest
from pydantic import ValidationError

from graphs.exercise_template_models import (
    ExerciseBlueprint,
    ExercisePlanProposal,
    ExerciseTemplateDocument,
    GeneratedBlueprintProposal,
    mixed_kind_label,
    mixed_parts_label,
)


def _candidate(kind="variantSelection", priority="high"):
    return {
        "kind": kind,
        "priority": priority,
        "rationale": "Practices the distinction in context.",
        "blueprint": "Make a concise, unambiguous prompt.",
        "sources": ["rule", "linked lesson section"],
    }


def _nest_flat_example(example, kind):
    """Convert a legacy flat-cells example to the nested slot shape (single slot)."""
    if not isinstance(example, dict) or not isinstance(example.get("table"), dict):
        return example
    table = example["table"]
    cells = table.get("cells") or []
    if not cells or not isinstance(cells[0], dict):
        return example
    rows = table.get("rows") or []
    columns = table.get("columns") or []
    by_pair = {(cell.get("rowId"), cell.get("columnId")): cell for cell in cells if isinstance(cell, dict)}
    nested_rows = []
    for row in rows:
        nested_row = []
        for column in columns:
            cell = by_pair.get((row.get("id"), column.get("id")))
            if cell is None:
                continue
            slot = {"kind": kind, "value": cell.get("value")}
            for key in ("baseWordIndex", "sentence", "parts", "options"):
                if key in cell:
                    slot[key] = cell[key]
            nested_cell = {"value": [cell.get("value")], "slots": [slot]}
            if isinstance(cell.get("translation"), str):
                nested_cell["translation"] = cell["translation"]
            nested_row.append(nested_cell)
        nested_rows.append(nested_row)
    nested_table = {**table, "kinds": [kind], "cells": nested_rows}
    return {**example, "table": nested_table}


def _generated(kind="variantSelection", priority="high", example=None):
    if example is None:
        example = {"table": {
            "baseWords": ["manzana"],
            "rows": [{"id": "f", "label": "Feminine", "translation": "feminine"}],
            "columns": [
                {"id": "c1", "label": "manzana", "translation": "apple"},
            ],
            "cells": [
                {"rowId": "f", "columnId": "c1", "value": "la", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "article", "value": "la", "mode": "selection", "options": ["la", "el"]}],
                 "sentence": [{"kind": "blank", "id": "blank-1", "partIndex": 0}, {"kind": "word", "text": "manzana"}]},
            ],
        }}
    example = _nest_flat_example(example, kind)
    # Generated rows carry their GrammarRuleRow coordinates (plan §11.8).
    table = example.get("table") if isinstance(example, dict) else None
    if isinstance(table, dict):
        for index, row in enumerate(table.get("rows") or []):
            if isinstance(row, dict):
                row.setdefault("table_no", 1)
                row.setdefault("position", index)
    return {
        "can_generate": True,
        "unavailable_reason": "",
        "assistant_message": "One blueprint is ready.",
        "blueprint": {
            **_candidate(kind, priority),
            "example_json": json.dumps(example),
            "annotations": [],
            "image_hints": [],
        },
    }


def test_plan_lists_candidate_types_without_examples_and_rejects_duplicates():
    plan = ExercisePlanProposal.model_validate({
        "assistant_message": "Plan ready.",
        "learning_objective": "Choose the correct article.",
        "candidates": [_candidate()],
        "excluded": [],
    })
    assert plan.candidates[0].kind == "variantSelection"
    with pytest.raises(ValidationError, match="at most once"):
        ExercisePlanProposal.model_validate({
            "assistant_message": "Plan ready.",
            "learning_objective": "Choose the correct article.",
            "candidates": [_candidate(), _candidate()],
            "excluded": [],
        })


def _generated_payload_without_row_coordinates():
    payload = _generated()
    example = json.loads(payload["blueprint"]["example_json"])
    for row in example["table"]["rows"]:
        row.pop("table_no", None)
        row.pop("position", None)
    payload["blueprint"]["example_json"] = json.dumps(example)
    return payload


def test_generated_rows_require_table_coordinates():
    proposal = GeneratedBlueprintProposal.model_validate(_generated_payload_without_row_coordinates())
    with pytest.raises(ValueError, match="table_no and position"):
        proposal.blueprint.to_blueprint()


def test_legacy_rows_without_coordinates_still_validate_as_stored_blueprint():
    blueprint = GeneratedBlueprintProposal.model_validate(_generated()).blueprint.to_blueprint()
    data = blueprint.model_dump(mode="json")
    for row in data["example"]["table"]["rows"]:
        row.pop("table_no", None)
        row.pop("position", None)
    # Older saved templates remain readable; coordinates are a fallback-free
    # enhancement for generated output only.
    assert ExerciseBlueprint.model_validate(data).kind == blueprint.kind


def test_axis_coordinates_must_be_paired_valid_and_unique():
    blueprint = GeneratedBlueprintProposal.model_validate(_generated()).blueprint.to_blueprint()
    for mutate in (
        lambda rows: rows[0].pop("position"),
        lambda rows: rows[0].update(table_no=0),
        lambda rows: rows[0].update(position=-1),
        lambda rows: rows.append(dict(rows[0])),
    ):
        data = blueprint.model_dump(mode="json")
        mutate(data["example"]["table"]["rows"])
        with pytest.raises(ValidationError):
            ExerciseBlueprint.model_validate(data)


def test_generated_blueprint_decodes_to_stored_template():
    proposal = GeneratedBlueprintProposal.model_validate(_generated())
    blueprint = proposal.blueprint.to_blueprint()
    document = ExerciseTemplateDocument(
        schema_version=1,
        learning_objective="Choose the correct form.",
        exercise_blueprints=[blueprint],
    )
    assert document.exercise_blueprints[0].example["table"]["cells"][0][0]["value"] == ["la"]


def test_generated_variant_selection_requires_multiple_distinct_choices_per_item():
    example = _generated()["blueprint"]["example_json"]
    data = json.loads(example)
    data["table"]["cells"][0][0]["slots"][0]["parts"][0]["options"] = ["la"]
    with pytest.raises(ValueError, match="at least two distinct one-word options"):
        GeneratedBlueprintProposal.model_validate(
            _generated(example=data)
        ).blueprint.to_blueprint()

    data = json.loads(example)
    data["table"]["cells"][0][0]["slots"][0]["parts"][0]["options"] = ["la", "la"]
    with pytest.raises(ValueError, match="at least two distinct one-word options"):
        GeneratedBlueprintProposal.model_validate(
            _generated(example=data)
        ).blueprint.to_blueprint()


def test_generated_variant_selection_sentence_blanks_match_parts():
    example = json.loads(_generated()["blueprint"]["example_json"])
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["table"]["cells"][0][0]["slots"][0]["parts"][0]["options"] == ["la", "el"]

    example["table"]["cells"][0][0]["slots"][0]["sentence"][0] = {"kind": "blank", "id": "blank-1"}
    with pytest.raises(ValueError, match="blank per"):
        GeneratedBlueprintProposal.model_validate(
            _generated(example=example)
        ).blueprint.to_blueprint()


def test_legacy_variant_selection_still_loads():
    legacy = {"table": {
        "baseWords": ["manzana"],
        "rows": [{"id": "f", "label": "Feminine", "translation": "feminine"}],
        "columns": [
            {"id": "s1", "label": "Choice 1", "translation": "first choice"},
            {"id": "s2", "label": "Choice 2", "translation": "second choice"},
        ],
        "cells": [
            {"rowId": "f", "columnId": "s1", "value": "la",
             "baseWordIndex": 0, "sentence": [{"kind": "blank", "id": "blank-1"}, {"kind": "word", "text": "manzana"}]},
            {"rowId": "f", "columnId": "s2", "value": "el",
             "baseWordIndex": 0, "sentence": [{"kind": "blank", "id": "blank-2"}, {"kind": "word", "text": "manzana"}]},
        ],
    }}
    blueprint = ExerciseBlueprint.model_validate({
        **_candidate(), "example": legacy, "annotations": [], "image_hints": [], "image_assets": [],
    })
    assert [cell["value"] for cell in blueprint.example["table"]["cells"]] == ["la", "el"]


def test_generated_table_requires_a_cell_for_every_row_column_intersection():
    example = {"table": {
        "rows": [
            {"id": "r1", "label": "One", "translation": "one"},
            {"id": "r2", "label": "Many", "translation": "many"},
        ],
        "columns": [{"id": "c1", "label": "Form", "translation": "form"}],
        "cells": [{"rowId": "r1", "columnId": "c1", "value": "one"}],
    }}
    with pytest.raises(ValueError, match="rectangular"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="table", example=example)
        ).blueprint.to_blueprint()


def test_generated_table_cells_are_short_word_forms_not_sentences():
    def table_example(values):
        return {"table": {
            "rows": [
                {"id": f"r{i + 1}", "label": f"Row {i + 1}", "translation": "row"}
                for i in range(len(values))
            ],
            "columns": [{"id": "c1", "label": "Form", "translation": "form"}],
            "cells": [
                {"rowId": f"r{i + 1}", "columnId": "c1", "value": value}
                for i, value in enumerate(values)
            ],
        }}

    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="table", example=table_example(["hola", "dos palabras"]))
    ).blueprint.to_blueprint()
    assert [cell["value"] for row in blueprint.example["table"]["cells"] for cell in row] == [["hola"], ["dos palabras"]]

    with pytest.raises(ValueError, match="at most two short words"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="table", example=table_example(["uno dos tres"]))
        ).blueprint.to_blueprint()

    with pytest.raises(ValueError, match="must not be sentences"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="table", example=table_example(["Alguna viene."]))
        ).blueprint.to_blueprint()


def test_generated_table_labels_and_translations_are_short_phrases():
    example = {
        "table": {
            "baseWords": ["alguno"],
            "rows": [{"id": "r1", "label": "one feminine", "translation": "some (feminine)"}],
            "columns": [{"id": "c1", "label": "Changed word", "translation": "word you make"}],
            "cells": [{
                "rowId": "r1", "columnId": "c1", "value": "alguna",
                "translation": "some (feminine)", "baseWordIndex": 0,
            }],
        }
    }
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()

    long_label = json.loads(json.dumps(example))
    long_label["table"]["rows"][0]["label"] = "some before a masculine singular noun"
    with pytest.raises(ValueError, match="at most four short words"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=long_label)
        ).blueprint.to_blueprint()

    long_translation = json.loads(json.dumps(example))
    long_translation["table"]["cells"][0]["translation"] = "some before a masculine singular noun"
    with pytest.raises(ValueError, match="at most four short words"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=long_translation)
        ).blueprint.to_blueprint()


@pytest.mark.parametrize("kind", ["translationSpelling", "sentenceGapLetters"])
def test_generated_letter_tiles_must_match_answer_exactly(kind):
    example = {"items": [{
        "id": "item-1",
        "prompt": {"kind": "translation", "text": "house"},
        "response": {"kind": "letterTiles", "letters": list("casa"), "answer": "casa"},
    }]}
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind=kind, example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["items"][0]["response"]["letters"] == list("casa")

    example["items"][0]["response"]["letters"] = ["c", "a", "s", "o"]
    with pytest.raises(ValueError, match="exactly match the answer"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind=kind, example=example)
        ).blueprint.to_blueprint()


def test_translation_choice_discards_answer_revealing_option_translations():
    example = {"items": [{
        "id": "item-1",
        "prompt": {"kind": "translation", "text": "I speak"},
        "response": {"kind": "singleChoice", "options": [
            {"id": "a", "text": "Hablo", "translation": "I speak"},
            {"id": "b", "text": "Habla", "translation": "He speaks"},
        ], "correctOptionId": "a"},
    }]}
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="translationChoice", example=example)
    ).blueprint.to_blueprint()
    assert all("translation" not in option for option in blueprint.example["items"][0]["response"]["options"])


def test_word_transformations_are_single_word_to_single_word():
    example = {
        "table": {
            "baseWords": ["hablar"],
            "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
            "columns": [{"id": "c1", "label": "present", "translation": "present"}],
            "cells": [{"rowId": "r1", "columnId": "c1", "value": "hablo", "translation": "I speak", "baseWordIndex": 0}],
        }
    }
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["table"]["cells"][0][0]["value"] == ["hablo"]

    phrase_example = json.loads(json.dumps(example))
    phrase_example["table"]["cells"][0]["value"] = "yo hablo mucho"
    with pytest.raises(ValidationError, match="at most two short words"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=phrase_example)
        ).blueprint.to_blueprint()

    two_word_example = json.loads(json.dumps(example))
    two_word_example["table"]["cells"][0]["value"] = "yo hablo"
    with pytest.raises(ValueError, match="decomposed"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=two_word_example)
        ).blueprint.to_blueprint()


def test_sentence_transformation_requires_one_context_blank():
    example = {
        "table": {
            "baseWords": ["hablar"],
            "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
            "columns": [{"id": "c1", "label": "present", "translation": "present"}],
            "cells": [{
                "rowId": "r1", "columnId": "c1", "value": "hablo", "translation": "I speak",
                "baseWordIndex": 0,
                "sentence": [{"kind": "word", "text": "Yo", "translation": "I"}, {"kind": "blank"}],
            }],
        }
    }
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceTransformation", example=example)
    ).blueprint.to_blueprint()
    assert blueprint.kind == "sentenceTransformation"


def test_images_only_target_table_rows_or_columns():
    example = {"table": {
        "rows": [{"id": "r1", "label": "Feminine", "translation": "feminine"}],
        "columns": [{"id": "c1", "label": "Example", "translation": "example"}],
        "cells": [{"rowId": "r1", "columnId": "c1", "value": "la"}],
    }}
    output = _generated(kind="table", example=example)
    output["blueprint"]["image_hints"] = [{
        "target_pointer": "/table/rows/0", "prompt": "A simple visual hint", "alt_text": "A visual hint"
    }]
    blueprint = GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint()
    assert blueprint.image_hints[0].target_pointer == "/table/rows/0"
    assert blueprint.image_assets == []

    output["blueprint"]["image_assets"] = [{
        "id": "123e4567-e89b-12d3-a456-426614174000",
        "target_pointer": "/table/rows/0", "content_type": "image/webp", "file_name": "hint.webp",
    }]
    output["blueprint"].pop("image_assets")
    blueprint = ExerciseBlueprint.model_validate({
        **GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint().model_dump(mode="json"),
        "image_assets": [{
            "id": "123e4567-e89b-12d3-a456-426614174000",
            "target_pointer": "/table/rows/0", "content_type": "image/webp", "file_name": "hint.webp",
        }],
    })
    assert blueprint.image_assets[0].target_pointer == "/table/rows/0"


def test_image_hint_requires_a_text_label_fallback():
    example = {"table": {
        "rows": [{"id": "r1", "label": "", "translation": "feminine"}],
        "columns": [{"id": "c1", "label": "Example", "translation": "example"}],
        "cells": [{"rowId": "r1", "columnId": "c1", "value": "la"}],
    }}
    output = _generated(kind="table", example=example)
    output["blueprint"]["image_hints"] = [{
        "target_pointer": "/table/rows/0", "prompt": "A simple visual hint", "alt_text": "A visual hint"
    }]
    with pytest.raises(ValidationError, match="text label fallback"):
        GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint()

    example["table"]["rows"][0]["label"] = "Feminine"
    output = _generated(kind="table", example=example)
    output["blueprint"]["image_hints"] = [{
        "target_pointer": "/table/rows/0", "prompt": "A simple visual hint", "alt_text": "A visual hint"
    }]
    blueprint = GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint()
    assert blueprint.image_hints[0].target_pointer == "/table/rows/0"
    assert blueprint.example["table"]["rows"][0]["label"] == "Feminine"


def test_word_types_validate_supported_categories_and_uniqueness():
    blueprint = ExerciseBlueprint.model_validate({
        "kind": "table",
        "priority": "high",
        "word_types": ["noun", "verb"],
        "rationale": "Shows the contrast simply.",
        "blueprint": "Learner fills a small grid.",
        "sources": [],
        "example": {"table": {"rows": [], "columns": [], "cells": []}},
        "annotations": [],
        "image_hints": [],
        "image_assets": [],
    })
    assert blueprint.word_types == ["noun", "verb"]

    light_category_blueprint = ExerciseBlueprint.model_validate({
        **blueprint.model_dump(mode="json"),
        "word_types": ["composite", "proper_noun", "particle"],
    })
    assert light_category_blueprint.word_types == ["composite", "proper_noun", "particle"]

    with pytest.raises(ValidationError):
        ExerciseBlueprint.model_validate({**blueprint.model_dump(mode="json"), "word_types": ["not-a-category"]})
    with pytest.raises(ValidationError, match="unique"):
        ExerciseBlueprint.model_validate({**blueprint.model_dump(mode="json"), "word_types": ["noun", "noun"]})

    subtype_blueprint = ExerciseBlueprint.model_validate({
        **blueprint.model_dump(mode="json"),
        "word_subtypes": ["stem_o_ue", "irregular_yo"],
    })
    assert subtype_blueprint.word_subtypes == ["stem_o_ue", "irregular_yo"]
    with pytest.raises(ValidationError):
        ExerciseBlueprint.model_validate({**blueprint.model_dump(mode="json"), "word_subtypes": ["not-a-subtype"]})
    with pytest.raises(ValidationError, match="unique"):
        ExerciseBlueprint.model_validate({**blueprint.model_dump(mode="json"), "word_subtypes": ["regular", "regular"]})


def _generated_with_annotations(kind, example, annotations):
    output = _generated(kind=kind, example=example)
    output["blueprint"]["annotations"] = annotations
    return output


def _sentence_gap_example(frame_words, correct_text="él.", wrong_text="ella."):
    return {"items": [{
        "id": "item-1",
        "prompt": {"kind": "sentence", "translation": "It is hers.",
                   "segments": [{"kind": "word", "text": word} for word in frame_words] + [{"kind": "blank", "id": "blank-1"}]},
        "response": {"kind": "singleChoice", "options": [
            {"id": "a", "text": correct_text}, {"id": "b", "text": wrong_text},
        ], "correctOptionId": "a"},
    }]}


def test_generated_annotations_must_resolve_and_not_point_at_hidden_translation():
    example = _sentence_gap_example(["Es", "el", "libro", "de"])
    output = _generated_with_annotations("sentenceGapChoice", example, [
        {"json_pointer": "/items/3/prompt/segments/0", "rationale": "Missing item."},
    ])
    with pytest.raises(ValueError, match="does not resolve"):
        GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint()

    output = _generated_with_annotations("sentenceGapChoice", example, [
        {"json_pointer": "/items/0/prompt/translation", "rationale": "Hidden help."},
    ])
    with pytest.raises(ValueError, match="does not show it"):
        GeneratedBlueprintProposal.model_validate(output).blueprint.to_blueprint()


def test_generated_correct_answers_must_vary_in_position():
    example = {"items": [{
        "id": f"item-{number}", "prompt": {"kind": "translation", "text": word},
        "response": {"kind": "singleChoice", "options": [
            {"id": "a", "text": word}, {"id": "b", "text": "otra"},
        ], "correctOptionId": "a"},
    } for number, word in enumerate(["casa", "libro", "coche"], start=1)]}
    with pytest.raises(ValueError, match="vary in option position"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="translationChoice", example=example)
        ).blueprint.to_blueprint()


def test_generated_sentence_gap_must_not_copy_the_answer_into_the_cue():
    example = _sentence_gap_example(["(Él)", "Es", "el", "libro", "de"])
    with pytest.raises(ValueError, match="complete word segment"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="sentenceGapChoice", example=example)
        ).blueprint.to_blueprint()

    example = _sentence_gap_example(["María", "tiene", "un", "libro.", "Es", "el", "libro", "de"])
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceGapChoice", example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["items"][0]["response"]["correctOptionId"] == "a"


def test_generated_table_cell_language_is_not_guessed_without_language_context():
    example = {"table": {
        "rows": [{"id": "r1", "label": "Row", "translation": "row"}],
        "columns": [{"id": "c1", "label": "Form", "translation": "form"}],
        "cells": [{"rowId": "r1", "columnId": "c1", "value": "to speak"}],
    }}
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="table", example=example)
    ).blueprint.to_blueprint()


def test_generated_grid_axis_labels_are_not_interpreted_as_spanish_persons():
    example = {"table": {
        "baseWords": ["hablar", "comer"],
        "rows": [
            {"id": "r1", "label": "hablar", "translation": "to speak"},
            {"id": "r2", "label": "comer", "translation": "to eat"},
        ],
        "columns": [
            {"id": "c1", "label": "yo", "translation": "I"},
            {"id": "c2", "label": "tú", "translation": "you"},
        ],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "hablo", "baseWordIndex": 0},
            {"rowId": "r1", "columnId": "c2", "value": "hablas", "baseWordIndex": 0},
            {"rowId": "r2", "columnId": "c1", "value": "como", "baseWordIndex": 1},
            {"rowId": "r2", "columnId": "c2", "value": "comes", "baseWordIndex": 1},
        ],
    }}
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()


def test_generated_table_rejects_stem_chunk_filler_columns():
    def verb_table(second_column_values):
        rows = [
            {"id": f"r{i + 1}", "label": label, "translation": label}
            for i, label in enumerate(["yo", "tú"])
        ]
        columns = [
            {"id": "c1", "label": "pedir", "translation": "to ask for"},
            {"id": "c2", "label": "second column", "translation": "second column"},
        ]
        cells = []
        for i, row in enumerate(rows):
            cells.append({"rowId": row["id"], "columnId": "c1", "value": ["pido", "pides"][i]})
            cells.append({"rowId": row["id"], "columnId": "c2", "value": second_column_values[i]})
        return {"table": {"rows": rows, "columns": columns, "cells": cells}}

    for filler in (["pid-", "pid-"], ["teng + o", "tien + es"]):
        with pytest.raises(ValueError, match="complete word forms|two short words"):
            GeneratedBlueprintProposal.model_validate(
                _generated(kind="table", example=verb_table(filler))
            ).blueprint.to_blueprint()


def test_generated_table_rejects_duplicate_value_within_a_row():
    example = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
        "columns": [
            {"id": "c1", "label": "pedir", "translation": "to ask for"},
            {"id": "c2", "label": "servir", "translation": "to serve"},
        ],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "pido"},
            {"rowId": "r1", "columnId": "c2", "value": "pido"},
        ],
    }}
    with pytest.raises(ValueError, match="padded filler dimension"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="table", example=example)
        ).blueprint.to_blueprint()


def test_generated_table_with_real_verb_columns_passes():
    example = {"table": {
        "baseWords": ["pedir", "servir"],
        "rows": [
            {"id": "r1", "label": "yo", "translation": "I"},
            {"id": "r2", "label": "nosotros", "translation": "we"},
        ],
        "columns": [
            {"id": "c1", "label": "pedir", "translation": "to ask for"},
            {"id": "c2", "label": "servir", "translation": "to serve"},
        ],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "pido"},
            {"rowId": "r1", "columnId": "c2", "value": "sirvo"},
            {"rowId": "r2", "columnId": "c1", "value": "pedimos"},
            {"rowId": "r2", "columnId": "c2", "value": "servimos"},
        ],
    }}
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="table", example=example)
    ).blueprint.to_blueprint()
    assert [cell["value"] for row in blueprint.example["table"]["cells"] for cell in row] == [
        ["pido"], ["sirvo"], ["pedimos"], ["servimos"],
    ]


def _reflexive_word_example(values_by_row):
    rows = [
        {"id": f"r{i + 1}", "label": label, "translation": label}
        for i, label in enumerate(["yo", "nosotros"])
    ]
    return {"table": {
        "baseWords": ["lavarse"],
        "rows": rows,
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "cells": [
            {
                "rowId": row["id"], "columnId": "c1", "value": value,
                "baseWordIndex": 0,
                "parts": [
                    {"index": 0, "role": "pronoun", "value": value.split()[0],
                     "mode": "selection", "options": ["me", "te", "nos", "os"]},
                    {"index": 1, "role": "verb", "value": value.split()[1],
                     "mode": "transformation", "baseWord": "lavar"},
                ],
            }
            for row, value in zip(rows, values_by_row)
        ],
    }}


def test_generated_multiword_transformation_requires_explicit_parts():
    example = _reflexive_word_example(["me lavo", "nos lavamos"])
    for cell in example["table"]["cells"]:
        cell.pop("parts")
    with pytest.raises(ValueError, match="decomposed"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=example)
        ).blueprint.to_blueprint()


def test_person_pronoun_agreement_is_not_a_pydantic_language_rule():
    # Pydantic has no language/profile context; this remains a service-level concern.
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=_reflexive_word_example(["nos lavamos", "me lavo"]))
    ).blueprint.to_blueprint()


def test_multiword_validation_does_not_infer_reflexivity_from_infinitive():
    example = _reflexive_word_example(["me lavo", "nos lavamos"])
    example["table"]["baseWords"] = ["lavar"]
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()


def test_generated_reflexive_sentence_transformation_phrase_fills_one_blank():
    example = _reflexive_word_example(["me lavo", "nos lavamos"])
    for cell in example["table"]["cells"]:
        subject = "Yo" if cell["rowId"] == "r1" else "Nosotros"
        cell["sentence"] = [
            {"kind": "word", "text": subject},
            {"kind": "blank", "id": f"blank-{cell['rowId']}-0", "partIndex": 0},
            {"kind": "blank", "id": f"blank-{cell['rowId']}-1", "partIndex": 1},
        ]
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceTransformation", example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["table"]["cells"][1][0]["value"] == ["nos lavamos"]


def test_generated_reflexive_variant_selection_phrase_choices_pass():
    example = {"table": {
        "baseWords": ["lavarse"],
        "rows": [
            {"id": "r1", "label": "yo", "translation": "I"},
            {"id": "r2", "label": "nosotros", "translation": "we"},
        ],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "me lavo", "baseWordIndex": 0,
             "parts": [
                 {"index": 0, "role": "pronoun", "value": "me", "mode": "selection", "options": ["me", "te", "nos"]},
                 {"index": 1, "role": "verb", "value": "lavo", "mode": "selection", "options": ["lavo", "lavamos"]},
             ]},
            {"rowId": "r2", "columnId": "c1", "value": "nos lavamos", "baseWordIndex": 0,
             "parts": [
                 {"index": 0, "role": "pronoun", "value": "nos", "mode": "selection", "options": ["me", "nos", "os"]},
                 {"index": 1, "role": "verb", "value": "lavamos", "mode": "selection", "options": ["lavo", "lavamos"]},
             ]},
        ],
    }}
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="variantSelection", example=example)
    ).blueprint.to_blueprint()
    assert blueprint.example["table"]["cells"][0][0]["value"] == ["me lavo"]


def _combined_sentence_example():
    return {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
        "columns": [{"id": "c1", "label": "hablar", "translation": "to speak"}],
        "baseWords": ["hablar"],
        "kinds": ["sentenceTransformation", "variantSelection"],
        "cells": [[{
            "value": ["hablo", "hablo"],
            "translation": "I speak",
            "slots": [
                {"kind": "sentenceTransformation", "value": "hablo", "baseWordIndex": 0,
                 "sentence": [{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-t1"}]},
                {"kind": "variantSelection", "value": "hablo", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "verb", "value": "hablo", "mode": "selection",
                            "options": ["hablo", "hablas"]}],
                 "sentence": [{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-v1", "partIndex": 0}]},
            ],
        }]],
    }}


def test_generated_combined_sentence_slots_pass():
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceTransformation", example=_combined_sentence_example())
    ).blueprint.to_blueprint()
    cell = blueprint.example["table"]["cells"][0][0]
    assert cell["value"] == ["hablo", "hablo"]
    assert cell["translation"] == "I speak"
    assert [slot["kind"] for slot in cell["slots"]] == ["sentenceTransformation", "variantSelection"]


def test_generated_shared_table_sentence_passes():
    # One common sentence at table level, referenced by both slots via
    # sentenceIndex (like baseWords); its blank IDs count once.
    example = _combined_sentence_example()
    table = example["table"]
    table["sentences"] = [[{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-1", "partIndex": 0}]]
    for slot in table["cells"][0][0]["slots"]:
        slot.pop("sentence")
        slot["sentenceIndex"] = 0
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceTransformation", example=example)
    ).blueprint.to_blueprint()
    cell = blueprint.example["table"]["cells"][0][0]
    assert [slot["sentenceIndex"] for slot in cell["slots"]] == [0, 0]
    assert all("sentence" not in slot for slot in cell["slots"])
    # The same shared shape also validates as variantSelection generated output.
    example2 = _combined_sentence_example()
    example2["table"]["kinds"] = ["sentenceTransformation", "variantSelection"]
    table2 = example2["table"]
    table2["sentences"] = [[{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-1", "partIndex": 0}]]
    for slot in table2["cells"][0][0]["slots"]:
        slot.pop("sentence")
        slot["sentenceIndex"] = 0
    table2["cells"][0][0]["slots"][0]["parts"] = [
        {"index": 0, "role": "verb", "value": "hablo", "mode": "transformation", "baseWord": "hablar"}]
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="variantSelection", example=example2)
    ).blueprint.to_blueprint()
    # A dangling sentenceIndex is rejected.
    example3 = _combined_sentence_example()
    for slot in example3["table"]["cells"][0][0]["slots"]:
        slot.pop("sentence")
        slot["sentenceIndex"] = 7
    with pytest.raises(ValueError, match="sentenceIndex"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="sentenceTransformation", example=example3)
        ).blueprint.to_blueprint()
    # Duplicate blank IDs across different table.sentences entries are rejected.
    example4 = _combined_sentence_example()
    table4 = example4["table"]
    table4["sentences"] = [
        [{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-1", "partIndex": 0}],
        [{"kind": "word", "text": "Yo"}, {"kind": "blank", "id": "blank-1", "partIndex": 0}],
    ]
    for slot in table4["cells"][0][0]["slots"]:
        slot.pop("sentence")
    table4["cells"][0][0]["slots"][0]["sentenceIndex"] = 0
    table4["cells"][0][0]["slots"][1]["sentenceIndex"] = 1
    with pytest.raises(ValueError, match="unique ID"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="sentenceTransformation", example=example4)
        ).blueprint.to_blueprint()


def test_generated_repeated_variant_slots_pass():
    example = _combined_sentence_example()
    example["table"]["kinds"] = ["variantSelection", "variantSelection"]
    example["table"]["cells"][0][0]["slots"][0] = {
        "kind": "variantSelection", "value": "hablo", "baseWordIndex": 0,
        "parts": [{"index": 0, "role": "verb", "value": "hablo", "mode": "selection",
                   "options": ["hablo", "habla"]}],
    }
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="variantSelection", example=example)
    ).blueprint.to_blueprint()
    assert [slot["kind"] for slot in blueprint.example["table"]["cells"][0][0]["slots"]] == [
        "variantSelection", "variantSelection",
    ]


def test_nested_cell_value_must_align_with_kinds():
    example = _combined_sentence_example()
    example["table"]["cells"][0][0]["value"] = ["hablo"]
    with pytest.raises(ValidationError, match="aligned with"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="sentenceTransformation", example=example)
        ).blueprint.to_blueprint()


def test_generated_reflexive_pronoun_part_must_be_selection():
    example = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "baseWords": ["lavarse"],
        "kinds": ["wordTransformation"],
        "cells": [[{
            "value": ["me lavo"],
            "slots": [{
                "kind": "wordTransformation", "value": "me lavo", "baseWordIndex": 0,
                "parts": [
                    {"index": 0, "role": "pronoun", "value": "me", "mode": "transformation", "baseWordIndex": 0},
                    {"index": 1, "role": "verb", "value": "lavo", "mode": "transformation",
                     "baseWordIndex": 0, "baseWord": "lavar"},
                ],
            }],
        }]],
    }}
    with pytest.raises(ValueError, match="pronoun part must be selection"):
        GeneratedBlueprintProposal.model_validate(
            _generated(kind="wordTransformation", example=example)
        ).blueprint.to_blueprint()


def _compound_reflexive_example(values_by_row):
    """Nested wordTransformation grid: pronoun + auxiliary + participle."""
    rows = [
        {"id": f"r{i + 1}", "label": label, "translation": label}
        for i, label in enumerate(["yo", "nosotros"])
    ]
    cells = []
    for row, tokens in zip(rows, values_by_row):
        pronoun, aux, participle = tokens.split()
        cells.append([{
            "value": [" ".join(tokens.split())],
            "slots": [{
                "kind": "wordTransformation", "value": " ".join(tokens.split()),
                "baseWordIndex": 0,
                "parts": [
                    {"index": 0, "role": "pronoun", "value": pronoun, "mode": "selection",
                     "options": ["me", "te", "se", "nos", "os"]},
                    {"index": 1, "role": "verb", "value": aux, "mode": "transformation",
                     "baseWordIndex": 0, "baseWord": "haber"},
                    {"index": 2, "role": "participle", "value": participle, "mode": "transformation",
                     "baseWordIndex": 0, "baseWord": "levantar"},
                ],
            }],
        }])
    return {"table": {
        "baseWords": ["levantarse"],
        "rows": rows,
        "columns": [{"id": "c1", "label": "levantarse", "translation": "to get up"}],
        "kinds": ["wordTransformation"],
        "cells": cells,
    }}


def test_generated_compound_three_part_mixed_transformation_passes():
    example = _compound_reflexive_example(["me habré levantado", "nos habremos levantado"])
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()
    cell = blueprint.example["table"]["cells"][0][0]
    assert cell["value"] == ["me habré levantado"]
    assert [p["mode"] for p in cell["slots"][0]["parts"]] == [
        "selection", "transformation", "transformation",
    ]
    assert mixed_parts_label(blueprint.example["table"]) == (
        "mixed (selection + transformation + transformation)"
    )


def test_generated_compound_three_part_person_agreement_is_not_pydantic_language_rule():
    example = _compound_reflexive_example(["nos habremos levantado", "me habré levantado"])
    GeneratedBlueprintProposal.model_validate(
        _generated(kind="wordTransformation", example=example)
    ).blueprint.to_blueprint()


def test_mixed_parts_label_none_for_uniform_modes():
    example = _compound_reflexive_example(["me habré levantado", "nos habremos levantado"])
    for row in example["table"]["cells"]:
        for part in row[0]["slots"][0]["parts"]:
            part["mode"] = "transformation"
            part.pop("options", None)
    assert mixed_parts_label(example["table"]) is None
    assert mixed_parts_label(None) is None
    assert mixed_parts_label({}) is None


def test_mixed_kind_label_names_per_part_kinds():
    assert mixed_kind_label(["variantSelection", "wordTransformation"]) == "mixed (variantSelection + wordTransformation)"
    assert mixed_kind_label(["variantSelection", "sentenceTransformation"]) == "mixed (variantSelection + sentenceTransformation)"
    assert mixed_kind_label(["table"]) is None
    assert mixed_kind_label([]) is None
    assert mixed_kind_label(None) is None


def test_mixed_kind_label_same_kind_repeats_need_per_part_evidence():
    packed_cells = [
        [{"value": ["pidiendo", "diciendo"]}],
        [{"value": ["durmiendo", "muriendo"]}],
        [{"value": ["leyendo", "trayendo"]}],
    ]
    # Packing independent items into one cell is not a mixed design.
    assert mixed_kind_label(["wordTransformation", "wordTransformation"], packed_cells) is None
    assert mixed_kind_label(["wordTransformation", "wordTransformation"], packed_cells, "plain text") is None
    # Explicitly named mixed designs keep their label.
    assert mixed_kind_label(
        ["wordTransformation", "wordTransformation"], packed_cells,
        "This is mixed (wordTransformation + wordTransformation).",
    ) == "mixed (wordTransformation + wordTransformation)"
    # Per-part grids repeat the auxiliary/pronoun part across columns.
    per_part_cells = [
        [{"value": ["estoy", "hablando"]}, {"value": ["estoy", "comiendo"]}],
        [{"value": ["estás", "hablando"]}, {"value": ["estás", "comiendo"]}],
    ]
    assert mixed_kind_label(
        ["wordTransformation", "wordTransformation"], per_part_cells
    ) == "mixed (wordTransformation + wordTransformation)"
    assert mixed_kind_label(["variantSelection", "variantSelection"]) is None


def test_generated_per_part_sentence_both_blanks_pass():
    example = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "baseWords": ["lavarse"],
        "kinds": ["variantSelection", "sentenceTransformation"],
        "cells": [[{
            "value": ["me", "lavo"],
            "translation": "I wash myself",
            "slots": [
                {"kind": "variantSelection", "value": "me", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "pronoun", "value": "me", "mode": "selection", "options": ["me", "te", "se"]}],
                 "sentence": [{"kind": "word", "text": "Yo"},
                              {"kind": "blank", "id": "s0p0", "partIndex": 0},
                              {"kind": "blank", "id": "s0p1", "partIndex": 1},
                              {"kind": "word", "text": "hoy."}]},
                {"kind": "sentenceTransformation", "value": "lavo", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "verb", "value": "lavo", "mode": "transformation", "baseWord": "lavar"}],
                 "sentence": [{"kind": "word", "text": "Yo"},
                              {"kind": "blank", "id": "s1p0", "partIndex": 0},
                              {"kind": "blank", "id": "s1p1", "partIndex": 1},
                              {"kind": "word", "text": "hoy."}]},
            ],
        }]],
    }}
    blueprint = GeneratedBlueprintProposal.model_validate(
        _generated(kind="sentenceTransformation", example=example)
    ).blueprint.to_blueprint()
    cell = blueprint.example["table"]["cells"][0][0]
    assert cell["value"] == ["me", "lavo"]
    for slot in cell["slots"]:
        blanks = [s for s in slot["sentence"] if s["kind"] == "blank"]
        assert [b["partIndex"] for b in blanks] == [0, 1]


def test_provider_schemas_are_closed_for_strict_structured_output():
    for model in (ExercisePlanProposal, GeneratedBlueprintProposal):
        schema = model.model_json_schema()
        objects = [schema, *schema.get("$defs", {}).values()]
        assert all(node.get("additionalProperties") is False for node in objects if node.get("type") == "object")
    generated_schema = GeneratedBlueprintProposal.model_json_schema()
    assert "example_json" in generated_schema["$defs"]["GeneratedExerciseBlueprint"]["properties"]
