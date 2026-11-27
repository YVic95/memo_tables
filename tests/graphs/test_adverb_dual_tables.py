import uuid

import pytest

import graphs.nodes.generate_rule_content as content_module
from graphs.generate_table_graph import route_after_table
from graphs.models import AdverbDualTables, TableData, TableRow
from graphs.nodes.copy_canonical_category import copy_canonical_category_node
from graphs.nodes.fetch_rule_category_node import fetch_rule_category_node
from graphs.nodes.generate_category_table_node import (
    generate_category_table_node,
)
from graphs.nodes.generate_rule_content import (
    ADVERB_DUAL_BEHAVIOR_SENTENCE,
    generate_rule_content_node,
)
from graphs.prompts import generate_adverb_dual_table_prompt
from graphs.table_generator import (
    _apply_adverb_dual_titles,
    is_dual_adverb_rule,
)
from graphs.table_validators import validate_adverb_dual_tables
from langgraph.graph import END
from models.canonical_rules import CanonicalRule
from models.grammar_rules import GrammarRule
from models.word_categories import WordCategory
from tests.graphs.generation_helpers import PROMPT_VARIABLES, FakeStructuredLLM

MUCHO_ADVERB_TABLE = TableData(
    title="Mucho as adverb",
    headers=["Adverbio", "Explicación", "Ejemplo"],
    rows=[
        TableRow(
            cells=[
                "mucho",
                "a lot — invariable adverb of quantity",
                "Trabaja mucho.",
            ]
        ),
        TableRow(
            cells=[
                "muy",
                "very — invariable adverb of degree",
                "Es muy tarde.",
            ]
        ),
    ],
)

MUCHO_ADJECTIVE_TABLE = TableData(
    title="Mucho as adjective",
    headers=["Adjetivo", "Explicación", "Ejemplo"],
    rows=[
        TableRow(
            cells=[
                "mucho",
                "much (masculine singular) — agrees with a masculine singular noun",
                "Tengo mucho trabajo.",
            ]
        ),
        TableRow(
            cells=[
                "mucha",
                "much (feminine singular) — agrees with a feminine singular noun",
                "Tengo mucha prisa.",
            ]
        ),
        TableRow(
            cells=[
                "muchos",
                "many (masculine plural) — agrees with a masculine plural noun",
                "Hay muchos libros.",
            ]
        ),
        TableRow(
            cells=[
                "muchas",
                "many (feminine plural) — agrees with a feminine plural noun",
                "Hay muchas mesas.",
            ]
        ),
    ],
)


def _dual_state(**overrides) -> dict:
    state = {
        "db": None,
        "grammar_rule_id": uuid.uuid4(),
        "native_language": PROMPT_VARIABLES["native_language"],
        "target_language": PROMPT_VARIABLES["target_language"],
        "rule_name": "Mucho",
        "rule_description": "Quantity word used as adverb and adjective",
        "word_category_slug": "adverb",
        "secondary_word_category_slug": "adjective",
        "secondary_word_category_id": uuid.uuid4(),
    }
    state.update(overrides)
    return state


def _run_node(monkeypatch, state: dict, fake_llm):
    monkeypatch.setattr("graphs.table_generator.llm", fake_llm)
    result = generate_category_table_node(state)
    return result, fake_llm.prompts[0]


class TestDualPromptContent:
    def test_prompt_describes_an_ordered_pair_with_distinguished_titles(self):
        template = generate_adverb_dual_table_prompt.template

        assert "exactly two" in template.lower()
        assert '"<rule> as adverb"' in template
        assert '"<rule> as adjective"' in template

    def test_prompt_requires_one_row_per_inflected_form_in_the_adjective_table(
        self,
    ):
        template = generate_adverb_dual_table_prompt.template

        assert "one row per inflected" in template.lower()
        assert "mucho/mucha/muchos/muchas" in template

    def test_prompt_keeps_the_three_column_shape_and_translation_prefix(self):
        template = generate_adverb_dual_table_prompt.template

        assert "EXACTLY these three columns" in template
        assert '"<translation> — <grammar note>"' in template
        assert "invariable" in template.lower()


class TestDualValidator:
    def test_mucho_style_pair_passes(self):
        validate_adverb_dual_tables(
            (MUCHO_ADVERB_TABLE, MUCHO_ADJECTIVE_TABLE)
        )

    def test_single_table_is_rejected(self):
        with pytest.raises(ValueError, match="exactly two tables"):
            validate_adverb_dual_tables([MUCHO_ADVERB_TABLE])

    def test_three_tables_are_rejected(self):
        with pytest.raises(ValueError, match="exactly two tables"):
            validate_adverb_dual_tables(
                [
                    MUCHO_ADVERB_TABLE,
                    MUCHO_ADJECTIVE_TABLE,
                    MUCHO_ADVERB_TABLE,
                ]
            )

    def test_row_without_a_translation_prefix_is_rejected(self):
        bad = MUCHO_ADVERB_TABLE.model_copy(
            update={
                "rows": [
                    TableRow(cells=["mucho", "invariable adverb", "Trabaja."])
                ]
            }
        )

        with pytest.raises(ValueError, match="translation"):
            validate_adverb_dual_tables((bad, MUCHO_ADJECTIVE_TABLE))

    def test_identical_titles_are_rejected(self):
        bad = MUCHO_ADJECTIVE_TABLE.model_copy(
            update={"title": MUCHO_ADVERB_TABLE.title}
        )

        with pytest.raises(ValueError, match="[Dd]istinguished titles"):
            validate_adverb_dual_tables((MUCHO_ADVERB_TABLE, bad))

    def test_adverb_table_without_the_adverb_marker_is_rejected(self):
        bad = MUCHO_ADVERB_TABLE.model_copy(update={"title": "Mucho"})

        with pytest.raises(ValueError, match="adverb"):
            validate_adverb_dual_tables((bad, MUCHO_ADJECTIVE_TABLE))

    def test_adjective_table_without_the_adjective_marker_is_rejected(self):
        bad = MUCHO_ADJECTIVE_TABLE.model_copy(update={"title": "Mucho"})

        with pytest.raises(ValueError, match="adjective"):
            validate_adverb_dual_tables((MUCHO_ADVERB_TABLE, bad))

    def test_single_row_adjective_table_is_rejected(self):
        bad = MUCHO_ADJECTIVE_TABLE.model_copy(
            update={"rows": MUCHO_ADJECTIVE_TABLE.rows[:1]}
        )

        with pytest.raises(ValueError, match="inflected form"):
            validate_adverb_dual_tables((MUCHO_ADVERB_TABLE, bad))

    def test_empty_adverb_table_is_rejected(self):
        bad = MUCHO_ADVERB_TABLE.model_copy(update={"rows": []})

        with pytest.raises(ValueError, match="adverb-use table"):
            validate_adverb_dual_tables((bad, MUCHO_ADJECTIVE_TABLE))

    def test_oversized_tables_are_rejected(self):
        bad = MUCHO_ADJECTIVE_TABLE.model_copy(
            update={"rows": MUCHO_ADJECTIVE_TABLE.rows * 3}
        )

        with pytest.raises(ValueError, match="rows"):
            validate_adverb_dual_tables((MUCHO_ADVERB_TABLE, bad))


class TestDualTrigger:
    def test_secondary_slug_opts_an_adverb_rule_into_the_dual_branch(self):
        assert is_dual_adverb_rule(_dual_state()) is True

    def test_secondary_id_alone_opts_in(self):
        assert (
            is_dual_adverb_rule(
                _dual_state(secondary_word_category_slug=None)
            )
            is True
        )

    def test_pure_adverb_rule_stays_on_the_single_table_path(self):
        state = _dual_state(
            secondary_word_category_slug=None,
            secondary_word_category_id=None,
        )

        assert is_dual_adverb_rule(state) is False

    def test_non_adverb_rule_with_a_secondary_stays_out(self):
        assert (
            is_dual_adverb_rule(
                _dual_state(word_category_slug="adjective")
            )
            is False
        )


class TestDualTitleDerivation:
    def test_titles_derive_from_the_rule_name(self):
        adverb_table, adjective_table = _apply_adverb_dual_titles(
            (MUCHO_ADVERB_TABLE, MUCHO_ADJECTIVE_TABLE), "Mucho"
        )

        assert adverb_table.title == "Mucho as adverb"
        assert adjective_table.title == "Mucho as adjective"

    def test_missing_rule_name_keeps_the_model_titles(self):
        tables = _apply_adverb_dual_titles(
            (MUCHO_ADVERB_TABLE, MUCHO_ADJECTIVE_TABLE), None
        )

        assert tables[0].title == MUCHO_ADVERB_TABLE.title
        assert tables[1].title == MUCHO_ADJECTIVE_TABLE.title


class TestDualGenerationBranch:
    def test_secondary_set_yields_exactly_two_titled_tables_from_one_call(
        self, monkeypatch
    ):
        dual = AdverbDualTables(
            adverb_table=MUCHO_ADVERB_TABLE,
            adjective_table=MUCHO_ADJECTIVE_TABLE,
        )

        result, prompt = _run_node(
            monkeypatch, _dual_state(), FakeStructuredLLM(dual)
        )

        assert prompt == generate_adverb_dual_table_prompt.format(
            **{
                "native_language": PROMPT_VARIABLES["native_language"],
                "target_language": PROMPT_VARIABLES["target_language"],
                "rule_name": "Mucho",
                "rule_description": (
                    "Quantity word used as adverb and adjective"
                ),
            }
        )
        assert len(result["general_tables"]) == 2
        adverb_use, adjective_use = result["general_tables"]
        assert adverb_use["title"] == "Mucho as adverb"
        assert adjective_use["title"] == "Mucho as adjective"
        for table in (adverb_use, adjective_use):
            assert len(table["headers"]) == 3
            assert all(len(row["cells"]) == 3 for row in table["rows"])
        assert len(adjective_use["rows"]) == 4

    def test_dual_tables_carry_no_fragmentation_markers(self, monkeypatch):
        dual = AdverbDualTables(
            adverb_table=MUCHO_ADVERB_TABLE,
            adjective_table=MUCHO_ADJECTIVE_TABLE,
        )

        result, _ = _run_node(
            monkeypatch, _dual_state(), FakeStructuredLLM(dual)
        )

        for table in result["general_tables"]:
            assert table["fragmented_table_id"] is None
            assert table["noun_table_layout"] is None
            assert table["adjective_table_layout"] is None

    def test_invalid_dual_pair_is_rejected(self, monkeypatch):
        bad = MUCHO_ADJECTIVE_TABLE.model_copy(update={"title": "Mucho"})
        dual = AdverbDualTables(
            adverb_table=MUCHO_ADVERB_TABLE, adjective_table=bad
        )

        # Titles are derived in code, so force the code path off by clearing
        # the rule name and letting the unmarked model title fail validation.
        with pytest.raises(ValueError, match="adjective"):
            _run_node(
                monkeypatch,
                _dual_state(rule_name=""),
                FakeStructuredLLM(dual),
            )

    def test_pure_adverb_rule_keeps_the_single_table_prompt(self, monkeypatch):
        from graphs.prompts import generate_adverb_table_prompt

        single = MUCHO_ADVERB_TABLE
        result, prompt = _run_node(
            monkeypatch,
            _dual_state(
                secondary_word_category_slug=None,
                secondary_word_category_id=None,
            ),
            FakeStructuredLLM(single),
        )

        assert prompt == generate_adverb_table_prompt.format(
            **{
                "native_language": PROMPT_VARIABLES["native_language"],
                "target_language": PROMPT_VARIABLES["target_language"],
                "rule_name": "Mucho",
                "rule_description": (
                    "Quantity word used as adverb and adjective"
                ),
            }
        )
        assert result["general_tables"] == [single.model_dump()]


class TestDualRouting:
    def test_dual_pair_never_fragments(self):
        state = {
            "word_category_slug": "adverb",
            "general_tables": [
                MUCHO_ADVERB_TABLE.model_dump(),
                MUCHO_ADJECTIVE_TABLE.model_dump(),
            ],
        }

        assert route_after_table(state) == END


class FakeContentLLM:
    def __init__(self, content: str = "## generated"):
        self.content = content

    def __call__(self, prompt_value):
        from langchain_core.messages import AIMessage

        return AIMessage(content=self.content)


def _content_state(**overrides) -> dict:
    state = {
        "native_language": "English",
        "target_language": "Spanish",
        "rule_title": "Mucho",
        "rule_explanation": "Quantity word.",
        "word_category_slug": "adverb",
        "secondary_word_category_slug": "adjective",
        "secondary_word_category_id": uuid.uuid4(),
    }
    state.update(overrides)
    return state


class TestDualRuleContentSentence:
    def test_secondary_set_appends_the_dual_sentence(self, monkeypatch):
        monkeypatch.setattr(content_module, "llm", FakeContentLLM("Body text."))

        result = generate_rule_content_node(_content_state())

        assert result["full_content"].endswith(ADVERB_DUAL_BEHAVIOR_SENTENCE)
        assert "Body text." in result["full_content"]

    def test_pure_adverb_rule_content_is_untouched(self, monkeypatch):
        monkeypatch.setattr(content_module, "llm", FakeContentLLM("Body text."))

        result = generate_rule_content_node(
            _content_state(
                secondary_word_category_slug=None,
                secondary_word_category_id=None,
            )
        )

        assert result["full_content"] == "Body text."

    def test_non_adverb_secondary_rule_content_is_untouched(self, monkeypatch):
        monkeypatch.setattr(content_module, "llm", FakeContentLLM("Body text."))

        result = generate_rule_content_node(
            _content_state(word_category_slug="noun")
        )

        assert result["full_content"] == "Body text."

    def test_sentence_is_not_duplicated_when_already_present(self, monkeypatch):
        monkeypatch.setattr(
            content_module,
            "llm",
            FakeContentLLM(f"Body text.\n\n{ADVERB_DUAL_BEHAVIOR_SENTENCE}"),
        )

        result = generate_rule_content_node(_content_state())

        assert result["full_content"].count(ADVERB_DUAL_BEHAVIOR_SENTENCE) == 1

    def test_rule_name_is_unchanged_for_dual_rules(self, monkeypatch):
        monkeypatch.setattr(content_module, "llm", FakeContentLLM("Body text."))

        result = generate_rule_content_node(_content_state())

        assert result["rule_title"] == "Mucho"


class TestSecondaryStatePlumbing:
    def test_copy_node_reports_no_secondary_before_the_column_exists(
        self, db_session, canonical_rule
    ):
        result = copy_canonical_category_node(
            {
                "db": db_session,
                "canonical_rule_id": canonical_rule.id,
            }
        )

        assert result["secondary_word_category_id"] is None
        assert result["secondary_word_category_slug"] is None

    def test_fetch_node_reports_no_secondary_before_the_column_exists(
        self, db_session, language_es, language_en
    ):
        adverb = WordCategory(name="Adverbs", slug="adverb")
        db_session.add(adverb)
        db_session.commit()
        db_session.refresh(adverb)
        canonical = CanonicalRule(
            native_language_id=language_en.id,
            target_language_id=language_es.id,
            word_category_id=adverb.id,
            level="A1",
            name="Mucho",
            description="Quantity word.",
            position=1,
            slug="mucho-dual",
            is_active=True,
        )
        db_session.add(canonical)
        db_session.commit()
        db_session.refresh(canonical)
        rule = GrammarRule(
            name="Mucho",
            description="Quantity word.",
            language_id=language_es.id,
            word_category_id=adverb.id,
            canonical_rule_id=canonical.id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)

        result = fetch_rule_category_node(
            {"db": db_session, "grammar_rule_id": rule.id}
        )

        assert result["word_category_slug"] == "adverb"
        assert result["secondary_word_category_id"] is None
        assert result["secondary_word_category_slug"] is None
