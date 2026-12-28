from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.grammar_rules import GrammarRule
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from services.exercise_templates import (
    accepted_template_context,
    convert_to_both_blanks_sentence_example,
    derive_combined_sentence_example,
    derive_grid_example,
    extract_step_excerpt,
    nest_grid_example,
    find_exercise_plan_overlap_warnings,
    get_rule_context,
    list_lessons_with_rules,
    list_rules,
    list_word_types,
    related_accepted_template_context,
)

_ES_REFLEXIVE_PRONOUNS = {"me", "te", "se", "nos", "os"}
_ES_REFLEXIVE_LEMMA_SUFFIXES = ("se",)


def test_list_word_types_exposes_word_category_slugs(db_session, grammar_rule):
    assert list_word_types(db_session) == [{"slug": "noun", "name": "Nouns"}]


def test_list_rules_includes_template_status_and_pair(db_session, grammar_rule):
    rows = list_rules(db_session)
    assert len(rows) == 1
    assert rows[0]["id"] == str(grammar_rule.id)
    assert rows[0]["native_language"] == "English"
    assert rows[0]["target_language"] == "Spanish"
    assert rows[0]["has_template"] is False

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=grammar_rule.id,
        version=2,
        template={"exercise_blueprints": [{"kind": "table", "priority": "high"}]},
    ))
    db_session.commit()
    saved = list_rules(db_session)[0]
    assert saved["has_template"] is True
    assert saved["version"] == 2
    assert saved["priorities"] == {"table": "high"}


def test_accepted_template_context_includes_approved_examples_and_image_prompts(db_session, grammar_rule):
    image_id = "123e4567-e89b-12d3-a456-426614174000"
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=grammar_rule.id,
        version=1,
        template={
            "schema_version": 1,
            "learning_objective": "Choose the correct article.",
            "exercise_blueprints": [{
                "kind": "table", "priority": "high", "word_types": ["noun"], "rationale": "Visualizes agreement.",
                "blueprint": "Use a gender/number grid.", "sources": [],
                "example": {"table": {"rows": [], "columns": [], "cells": []}},
                "annotations": [],
                "image_hints": [{
                    "target_pointer": "/table/rows/0", "prompt": "One apple and several apples",
                    "alt_text": "Singular and plural apples",
                }],
                "image_assets": [{
                    "id": image_id, "target_pointer": "/table/rows/0",
                    "content_type": "image/webp", "file_name": "apples.webp",
                }],
            }],
        },
    ))
    db_session.commit()

    accepted = accepted_template_context(db_session, grammar_rule.id)
    assert accepted[0]["kind"] == "table"
    assert accepted[0]["word_types"] == ["noun"]
    assert accepted[0]["example"]["table"] == {"rows": [], "columns": [], "cells": []}
    assert accepted[0]["image_hints"][0]["prompt"] == "One apple and several apples"
    assert accepted[0]["uploaded_image_references"] == [{
        "target_pointer": "/table/rows/0", "content_type": "image/webp", "file_name": "apples.webp",
    }]
    assert image_id not in str(accepted)


def test_plan_overlap_warning_flags_similar_designs_with_shared_sources():
    candidates = [
        {"kind": "translationChoice", "blueprint": "Read the lesson sentence and pick its English meaning.",
         "rationale": "This checks the sentence meaning.", "sources": ["Step 2: Example A", "Step 2: Example B"]},
        {"kind": "translationMatch", "blueprint": "Read each lesson sentence and pick its English meaning.",
         "rationale": "This checks the sentence meaning.", "sources": ["Step 2: Example A", "Step 2: Example B"]},
    ]
    warnings = find_exercise_plan_overlap_warnings(candidates)
    assert len(warnings) == 1
    assert "translationChoice" in warnings[0]
    assert "translationMatch" in warnings[0]
    assert "Review" in warnings[0]


def test_plan_overlap_warning_compares_related_accepted_templates():
    candidates = [{
        "kind": "sentenceGapChoice",
        "blueprint": "See a sentence with one blank and pick the right pronoun.",
        "rationale": "Pick the pronoun that fits the sentence.",
        "sources": ["Step 3: Yo me veo", "Step 3: Ella se lava"],
    }]
    related = [{
        "kind": "sentenceGapChoice",
        "rule": "Reflexive meaning",
        "blueprint": "See a sentence with one blank and pick the right pronoun.",
        "rationale": "Pick the pronoun that fits the sentence.",
        "sources": ["Step 3: Yo me veo", "Step 3: Ella se lava"],
    }]
    warnings = find_exercise_plan_overlap_warnings(candidates, related_templates=related)
    assert len(warnings) == 1
    assert "Reflexive meaning" in warnings[0]


def test_related_accepted_template_context_uses_only_rules_in_the_same_lesson(
    db_session, grammar_rule, language_en, language_es, word_category
):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    lesson = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Shared Lesson")
    other_lesson = VideoScenario(language_pair_id=pair.pair_id, lesson_order=2, name="Other Lesson")
    db_session.add_all([lesson, other_lesson])
    db_session.flush()
    step = VideoScenarioStep(scenario_id=lesson.id, word_category_id=word_category.id,
                             step_key="shared", step_number=1, title="Shared Step")
    related_step = VideoScenarioStep(scenario_id=lesson.id, word_category_id=word_category.id,
                                     step_key="related", step_number=2, title="Related Step")
    other_step = VideoScenarioStep(scenario_id=other_lesson.id, word_category_id=word_category.id,
                                   step_key="other", step_number=1, title="Other Step")
    db_session.add_all([step, related_step, other_step])
    db_session.flush()
    same_lesson_rule = GrammarRule(
        name="Related Rule", description="Related", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    other_lesson_rule = GrammarRule(
        name="Unrelated Rule", description="Unrelated", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add_all([same_lesson_rule, other_lesson_rule])
    db_session.flush()
    db_session.add_all([
        GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=step.id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=same_lesson_rule.id, step_id=related_step.id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=other_lesson_rule.id, step_id=other_step.id),
        GrammarRuleExerciseTemplate(
            grammar_rule_id=same_lesson_rule.id, version=1,
            template={"exercise_blueprints": [{
                "kind": "sentenceGapChoice", "priority": "high", "rationale": "Matches the subject.",
                "blueprint": "Pick the pronoun in a sentence.", "sources": ["Shared Step"],
                "example": {"items": [{"prompt": {"text": "Yo me veo"}}]},
            }]},
        ),
        GrammarRuleExerciseTemplate(
            grammar_rule_id=other_lesson_rule.id, version=1,
            template={"exercise_blueprints": [{
                "kind": "table", "priority": "high", "rationale": "Unrelated.",
                "blueprint": "Another design.", "sources": ["Other Step"],
                "example": {"table": {"cells": []}},
            }]},
        ),
    ])
    db_session.commit()

    related = related_accepted_template_context(db_session, grammar_rule.id)
    assert len(related) == 1
    assert related[0]["rule"] == "Related Rule"
    assert related[0]["lesson"] == "Shared Lesson"
    assert "Yo me veo" in related[0]["example_texts"]


def test_rule_context_includes_language_pair_rule_and_category(db_session, grammar_rule):
    context = get_rule_context(db_session, grammar_rule.id)["grammar_rule"]
    assert context["name"] == "Noun Gender"
    assert context["word_category"] == "Nouns"
    assert context["language_pair"]["native_language"] == "English"
    assert context["language_pair"]["target_language"] == "Spanish"


def test_lessons_are_ordered_and_rules_repeat_under_each_linked_lesson(
    db_session, grammar_rule, language_en, language_es, word_category
):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    later = VideoScenario(language_pair_id=pair.pair_id, lesson_order=2, name="Second Lesson")
    earlier = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="First Lesson")
    db_session.add_all([later, earlier])
    db_session.flush()
    alpha_rule = GrammarRule(
        name="Alpha Rule", description="Later in the lesson", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    beta_rule = GrammarRule(
        name="Beta Rule", description="Introduced in the second lesson", language_id=language_es.id,
        word_category_id=word_category.id, canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add_all([alpha_rule, beta_rule])
    db_session.flush()
    steps = [
        VideoScenarioStep(scenario_id=later.id, word_category_id=word_category.id,
                          step_key="later-step-1", step_number=1, title="Later lesson first rule"),
        VideoScenarioStep(scenario_id=later.id, word_category_id=word_category.id,
                          step_key="later-step-2", step_number=2, title="Later lesson shared rule"),
        VideoScenarioStep(scenario_id=earlier.id, word_category_id=word_category.id,
                          step_key="earlier-step-1", step_number=1, title="Rule introduction"),
        VideoScenarioStep(scenario_id=earlier.id, word_category_id=word_category.id,
                          step_key="earlier-step-2", step_number=2, title="Follow-up rule"),
    ]
    db_session.add_all(steps)
    db_session.flush()
    db_session.add_all([
        GrammarRuleVideoScenarioStep(grammar_rule_id=beta_rule.id, step_id=steps[0].id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=steps[1].id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=steps[2].id),
        GrammarRuleVideoScenarioStep(grammar_rule_id=alpha_rule.id, step_id=steps[3].id),
    ])
    db_session.commit()

    result = list_lessons_with_rules(db_session)
    lessons = result["language_pairs"][0]["lessons"]
    assert [lesson["name"] for lesson in lessons] == ["First Lesson", "Second Lesson"]
    assert [rule["name"] for rule in lessons[0]["rules"]] == ["Noun Gender", "Alpha Rule"]
    assert [rule["first_step_number"] for rule in lessons[0]["rules"]] == [1, 2]
    assert [rule["name"] for rule in lessons[1]["rules"]] == ["Noun Gender", "Beta Rule"]
    assert [rule["first_step_number"] for rule in lessons[1]["rules"]] == [2, 1]
    assert result["unassigned_rules"] == []


def test_extract_step_excerpt_stops_at_next_numbered_step():
    markdown = "# Lesson\n\n## Step 1 — Articles\nArticle section.\n\n## Step 2: Gender\nGender section."
    excerpt = extract_step_excerpt(markdown, 1)
    assert excerpt["status"] == "available"
    assert "Article section" in excerpt["text"]
    assert "Step 2" not in excerpt["text"]


def test_rule_context_contains_linked_step_markdown_excerpt(
    db_session, grammar_rule, language_en, language_es, word_category, monkeypatch
):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Articles")
    db_session.add(scenario)
    db_session.flush()
    step = VideoScenarioStep(
        scenario_id=scenario.id, word_category_id=word_category.id,
        step_key="articles-intro", step_number=1, title="Definite articles",
    )
    db_session.add(step)
    db_session.flush()
    db_session.add(GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=step.id))
    db_session.commit()
    monkeypatch.setattr(
        "services.exercise_templates._read_markdown",
        lambda _db, _scenario: "# Articles\n\n## Step 1 — Definite Articles\nUse el and la.\n\n## Step 2 — Plurals\nUse los and las.",
    )

    linked_step = get_rule_context(db_session, grammar_rule.id)["grammar_rule"]["linked_lesson_steps"][0]
    assert linked_step["scenario_excerpt_status"] == "available"
    assert "Use el and la." in linked_step["scenario_excerpt"]
    assert "Step 2" not in linked_step["scenario_excerpt"]


def _source_grid(values):
    rows = [{"id": f"r{i + 1}", "label": label, "translation": label}
            for i, label in enumerate(["yo", "nosotros"])]
    columns = [{"id": f"c{i + 1}", "label": label, "translation": label}
               for i, label in enumerate(["hablar", "comer"])]
    cells = []
    for row in rows:
        for column in columns:
            cells.append({
                "rowId": row["id"], "columnId": column["id"],
                "value": values[(row["id"], column["id"])],
                "baseWordIndex": int(column["id"][1]) - 1,
            })
    return {"table": {"rows": rows, "columns": columns, "cells": cells,
                      "baseWords": ["hablar", "comer"]}}


def test_derive_variant_selection_samples_options_from_other_cells():
    source = _source_grid({
        ("r1", "c1"): "hablo", ("r2", "c1"): "hablamos",
        ("r1", "c2"): "como", ("r2", "c2"): "comemos",
    })
    derived = derive_grid_example(source, "variantSelection")
    again = derive_grid_example(source, "variantSelection")
    assert derived == again  # deterministic
    cells = [cell for row in derived["table"]["cells"] for cell in row]
    assert len(cells) == 4
    assert derived["table"]["kinds"] == ["variantSelection"]
    for cell in cells:
        assert cell["value"] == [cell["slots"][0]["value"]]
        assert len(cell["slots"][0]["parts"]) == 1
        part = cell["slots"][0]["parts"][0]
        assert part["mode"] == "selection"
        assert part["value"] == cell["value"][0]
        assert part["options"].count(part["value"]) == 1
        assert len(set(part["options"])) >= 2
    hablo_cell = next(cell for cell in cells if cell["value"] == ["hablo"])
    # Options come from the same column (hablar forms), never from comer.
    assert set(hablo_cell["slots"][0]["parts"][0]["options"]) <= {"hablo", "hablamos"}


def test_derive_word_transformation_reflexive_hybrid_parts():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "me lavo", "baseWordIndex": 0},
            {"rowId": "r2", "columnId": "c1", "value": "nos lavamos", "baseWordIndex": 0},
        ],
        "baseWords": ["lavarse"],
    }}
    derived = derive_grid_example(source, "wordTransformation", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert derived["table"]["kinds"] == ["variantSelection", "wordTransformation"]
    cell = derived["table"]["cells"][1][0]
    assert cell["value"] == ["nos", "lavamos"]
    pronoun_slot, verb_slot = cell["slots"]
    assert [slot["kind"] for slot in cell["slots"]] == ["variantSelection", "wordTransformation"]
    pronoun_part = pronoun_slot["parts"][0]
    verb_part = verb_slot["parts"][0]
    assert pronoun_part["role"] == "pronoun"
    assert pronoun_part["mode"] == "selection"
    assert "nos" in pronoun_part["options"]
    assert verb_part["role"] == "verb"
    assert verb_part["mode"] == "transformation"
    assert verb_part["baseWordIndex"] == 0
    assert verb_part["baseWord"] == "lavar"

    derived_variant = derive_grid_example(source, "variantSelection", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert derived_variant["table"]["kinds"] == ["variantSelection", "variantSelection"]
    assert derived_variant["table"]["cells"][1][0]["value"] == ["nos", "lavamos"]


def test_derive_word_transformation_three_part_compound_mixed():
    """Pronoun + auxiliary + participle grids derive per-part slots with
    mixed modes (selection + transformation + transformation)."""
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "levantarse", "translation": "to get up"}],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "me habré levantado", "baseWordIndex": 0},
            {"rowId": "r2", "columnId": "c1", "value": "nos habremos levantado", "baseWordIndex": 0},
        ],
        "baseWords": ["levantarse"],
    }}
    derived = derive_grid_example(source, "wordTransformation", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert derived["table"]["kinds"] == [
        "variantSelection", "wordTransformation", "wordTransformation",
    ]
    cell = derived["table"]["cells"][1][0]
    assert cell["value"] == ["nos", "habremos", "levantado"]
    slots = cell["slots"]
    assert [slot["kind"] for slot in slots] == [
        "variantSelection", "wordTransformation", "wordTransformation",
    ]
    assert [slot["parts"][0]["mode"] for slot in slots] == [
        "selection", "transformation", "transformation",
    ]
    assert slots[0]["parts"][0]["role"] == "pronoun"
    assert "nos" in slots[0]["parts"][0]["options"]
    # variantSelection derivation needs distinct options per part sampled
    # from other rows; the participle token is invariant across rows, so
    # it correctly declines (None) instead of inventing options.


def test_derive_combined_sentence_from_nested_single_slot_source():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "baseWords": ["lavarse"],
        "kinds": ["sentenceTransformation"],
        "cells": [
            [{"value": ["me lavo"], "slots": [{
                "kind": "sentenceTransformation", "value": "me lavo", "baseWordIndex": 0,
                "parts": [
                    {"index": 0, "role": "pronoun", "value": "me", "mode": "selection", "options": ["me", "te"]},
                    {"index": 1, "role": "verb", "value": "lavo", "mode": "transformation", "baseWord": "lavar"},
                ],
                "sentence": [{"kind": "word", "text": "Yo"},
                             {"kind": "blank", "id": "b1", "partIndex": 0},
                             {"kind": "blank", "id": "b2", "partIndex": 1},
                             {"kind": "word", "text": "hoy."}],
            }]}],
            [{"value": ["nos lavamos"], "slots": [{
                "kind": "sentenceTransformation", "value": "nos lavamos", "baseWordIndex": 0,
                "parts": [
                    {"index": 0, "role": "pronoun", "value": "nos", "mode": "selection", "options": ["nos", "os"]},
                    {"index": 1, "role": "verb", "value": "lavamos", "mode": "transformation", "baseWord": "lavar"},
                ],
                "sentence": [{"kind": "word", "text": "Nosotros"},
                             {"kind": "blank", "id": "b3", "partIndex": 0},
                             {"kind": "blank", "id": "b4", "partIndex": 1},
                             {"kind": "word", "text": "hoy."}],
            }]}],
        ],
    }}
    derived = derive_combined_sentence_example(source, "sentenceTransformation", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert derived["table"]["kinds"] == ["variantSelection", "sentenceTransformation"]
    cell = derived["table"]["cells"][0][0]
    assert cell["value"] == ["me", "lavo"]
    select_slot, transform_slot = cell["slots"]
    assert [slot["kind"] for slot in cell["slots"]] == ["variantSelection", "sentenceTransformation"]
    assert select_slot["parts"][0]["role"] == "pronoun"
    assert select_slot["parts"][0]["mode"] == "selection"
    assert transform_slot["parts"][0]["role"] == "verb"
    assert transform_slot["parts"][0]["mode"] == "transformation"
    assert transform_slot["parts"][0]["baseWord"] == "lavar"
    # One common sentence at table level, referenced by both slots.
    assert len(derived["table"]["sentences"]) == 2
    assert [slot["sentenceIndex"] for slot in cell["slots"]] == [0, 0]
    assert all("sentence" not in slot for slot in cell["slots"])
    blanks = [s for s in derived["table"]["sentences"][0] if s["kind"] == "blank"]
    assert [b["partIndex"] for b in blanks] == [0, 1]
    blank_ids = [s["id"] for sentence in derived["table"]["sentences"] for s in sentence if s["kind"] == "blank"]
    assert len(blank_ids) == len(set(blank_ids)) == 4


def test_convert_to_both_blanks_sentence_example():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "baseWords": ["lavarse"],
        "kinds": ["variantSelection", "sentenceTransformation"],
        "cells": [[{
            "value": ["me", "lavo"],
            "slots": [
                {"kind": "variantSelection", "value": "me", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "pronoun", "value": "me", "mode": "selection", "options": ["me", "te"]}],
                 "sentence": [{"kind": "word", "text": "Yo"},
                              {"kind": "blank", "id": "b1", "partIndex": 0},
                              {"kind": "word", "text": "lavo"},
                              {"kind": "word", "text": "hoy."}]},
                {"kind": "sentenceTransformation", "value": "lavo", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "verb", "value": "lavo", "mode": "transformation", "baseWord": "lavar"}],
                 "sentence": [{"kind": "word", "text": "Yo"},
                              {"kind": "word", "text": "me"},
                              {"kind": "blank", "id": "b2", "partIndex": 0},
                              {"kind": "word", "text": "hoy."}]},
            ],
        }]],
    }}
    converted = convert_to_both_blanks_sentence_example(source)
    cell = converted["table"]["cells"][0][0]
    # Both slots now share one table-level sentence entry.
    assert len(converted["table"]["sentences"]) == 1
    assert [slot["sentenceIndex"] for slot in cell["slots"]] == [0, 0]
    assert all("sentence" not in slot for slot in cell["slots"])
    sentence = converted["table"]["sentences"][0]
    blanks = [s for s in sentence if s["kind"] == "blank"]
    assert [b["partIndex"] for b in blanks] == [0, 1]
    visible = [s.get("text") for s in sentence if s["kind"] == "word"]
    assert "lavo" not in visible and "me" not in visible


def test_list_rules_exposes_mixed_labels(db_session, grammar_rule):
    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=grammar_rule.id,
        version=3,
        template={"exercise_blueprints": [{
            "kind": "wordTransformation", "priority": "high",
            "example": {"table": {"kinds": ["variantSelection", "wordTransformation"]}},
        }]},
    ))
    db_session.commit()
    saved = list_rules(db_session)[0]
    assert saved["mixed_labels"] == {
        "wordTransformation": "mixed (variantSelection + wordTransformation)"
    }


def test_derive_from_per_part_source_rejoins_full_form():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "baseWords": ["lavarse"],
        "kinds": ["variantSelection", "wordTransformation"],
        "cells": [
            [{"value": ["me", "lavo"], "slots": [
                {"kind": "variantSelection", "value": "me", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "pronoun", "value": "me", "mode": "selection", "options": ["me", "te"]}]},
                {"kind": "wordTransformation", "value": "lavo", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "verb", "value": "lavo", "mode": "transformation", "baseWord": "lavar"}]},
            ]}],
            [{"value": ["nos", "lavamos"], "slots": [
                {"kind": "variantSelection", "value": "nos", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "pronoun", "value": "nos", "mode": "selection", "options": ["nos", "os"]}]},
                {"kind": "wordTransformation", "value": "lavamos", "baseWordIndex": 0,
                 "parts": [{"index": 0, "role": "verb", "value": "lavamos", "mode": "transformation", "baseWord": "lavar"}]},
            ]}],
        ],
    }}
    derived = derive_grid_example(source, "variantSelection", "wordTransformation", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert derived["table"]["kinds"] == ["variantSelection", "variantSelection"]
    assert derived["table"]["cells"][0][0]["value"] == ["me", "lavo"]
    assert derived["table"]["cells"][1][0]["value"] == ["nos", "lavamos"]


def test_derive_grid_example_preserves_row_coordinates():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I", "table_no": 2, "position": 0},
                 {"id": "r2", "label": "nosotros", "translation": "we", "table_no": 2, "position": 3}],
        "columns": [{"id": "c1", "label": "hablar", "translation": "to speak"}],
        "baseWords": ["hablar"],
        "kinds": ["wordTransformation"],
        "cells": [
            [{"value": ["hablo"], "slots": [{"kind": "wordTransformation", "value": "hablo", "baseWordIndex": 0}]}],
            [{"value": ["hablamos"], "slots": [{"kind": "wordTransformation", "value": "hablamos", "baseWordIndex": 0}]}],
        ],
    }}
    derived = derive_grid_example(source, "wordTransformation")
    assert derived["table"]["rows"][0]["table_no"] == 2
    assert derived["table"]["rows"][0]["position"] == 0
    assert derived["table"]["rows"][1]["position"] == 3


def test_derive_variant_selection_auxiliary_grid_is_not_reflexive_mixed():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "hablar", "translation": "to speak"}],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "estoy hablando", "baseWordIndex": 0},
            {"rowId": "r2", "columnId": "c1", "value": "estamos hablando", "baseWordIndex": 0},
        ],
        "baseWords": ["hablar"],
    }}
    derived = derive_grid_example(source, "variantSelection")
    # An auxiliary+gerundio grid is not a reflexive pronoun+verb grid: it must
    # never derive the per-part ["variantSelection", "variantSelection"] shape.
    assert derived is None or derived["table"]["kinds"] == ["variantSelection"]


def test_derive_grid_example_rejects_incomplete_source():
    source = _source_grid({
        ("r1", "c1"): "hablo", ("r2", "c1"): "hablamos",
        ("r1", "c2"): "como", ("r2", "c2"): "comemos",
    })
    source["table"]["cells"].pop()
    assert derive_grid_example(source, "variantSelection") is None


def test_nest_grid_example_reflexive_parts_modes_and_plain_base():
    source = {"table": {
        "rows": [{"id": "r1", "label": "yo", "translation": "I"},
                 {"id": "r2", "label": "nosotros", "translation": "we"}],
        "columns": [{"id": "c1", "label": "lavarse", "translation": "to wash oneself"}],
        "cells": [
            {"rowId": "r1", "columnId": "c1", "value": "me lavo", "baseWordIndex": 0},
            {"rowId": "r2", "columnId": "c1", "value": "nos lavamos", "baseWordIndex": 0},
        ],
        "baseWords": ["lavarse"],
    }}
    nested = nest_grid_example(source, "table", reflexive_pronouns=_ES_REFLEXIVE_PRONOUNS, reflexive_lemma_suffixes=_ES_REFLEXIVE_LEMMA_SUFFIXES)
    assert nested["table"]["kinds"] == ["table"]
    pronoun_part, verb_part = nested["table"]["cells"][1][0]["slots"][0]["parts"]
    assert pronoun_part["role"] == "pronoun"
    assert pronoun_part["mode"] == "selection"
    assert "nos" in pronoun_part["options"]
    assert verb_part["role"] == "verb"
    assert verb_part["mode"] == "transformation"
    assert verb_part["baseWord"] == "lavar"
