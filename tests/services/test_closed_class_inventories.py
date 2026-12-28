import pytest

from crud.closed_class_inventories import list_items, set_item_status
from crud.table_data import create_grammar_rule_row, create_word_rule_assignment
from models.base_words import BaseWord
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rules import GrammarRule
from models.language_pairs import LanguagePair
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from models.word_tasks import WordTask
from services.closed_class_inventories import collect_candidates, run_light_pipeline


def _blueprint(kind, example):
    return {
        "kind": kind, "priority": "high", "word_types": ["article"],
        "rationale": "r", "blueprint": "b", "sources": [], "example": example,
        "annotations": [], "image_hints": [], "image_assets": [],
    }


@pytest.fixture()
def article_rule(db_session, language_es, canonical_rule):
    article = WordCategory(name="Articles", slug="article")
    db_session.add(article)
    db_session.commit()
    db_session.refresh(article)
    rule = GrammarRule(
        name="Spanish definite articles",
        language_id=language_es.id,
        word_category_id=article.id,
        canonical_rule_id=canonical_rule.id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=rule.id,
            template={
                "schema_version": 1,
                "learning_objective": "articles",
                "exercise_blueprints": [
                    _blueprint("table", {
                        "table": {
                            "rows": [{"id": "r1", "label": "Masculino", "table_no": 1, "position": 0}],
                            "columns": [],
                            "cells": [[["el"]], [["la"]]],
                        }
                    }),
                ],
            },
        )
    )
    db_session.commit()
    return rule


@pytest.fixture()
def article_category(db_session, article_rule):
    return db_session.query(WordCategory).filter_by(slug="article").one()


class TestCollectCandidates:
    def test_blueprint_and_existing_sources(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        from crud.table_data import get_or_create_base_word
        from crud.closed_class_inventories import get_or_create_inventory

        get_or_create_base_word(db_session, "los", language_es.id, article_category.id)
        pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
        db_session.add(pair)
        db_session.commit()

        result = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="article",
        )
        words = {i["word_text"]: i for i in result["items"]}
        assert "el" in words
        assert "la" in words
        assert "los" in words
        assert any(s["type"] == "blueprint" for s in words["el"]["sources"])
        assert any(s["type"] == "existing_word" for s in words["los"]["sources"])

        # Re-collect refreshes but does not duplicate or reset approvals.
        item_el = next(i for i in result["items"] if i["word_text"] == "el")
        import uuid

        from models.closed_class_inventories import ClosedClassInventoryItem

        set_item_status(db_session, db_session.get(ClosedClassInventoryItem, uuid.UUID(item_el["id"])), "approved")
        again = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="article",
        )
        assert again["items_created"] == 0
        el_again = next(i for i in again["items"] if i["word_text"] == "el")
        assert el_again["status"] == "approved"

    def test_non_light_category_rejected(self, db_session, language_es, language_en):
        db_session.add(WordCategory(name="Nouns", slug="noun"))
        db_session.commit()
        with pytest.raises(ValueError):
            collect_candidates(
                db_session,
                language_id=language_es.id,
                native_language_id=language_en.id,
                category_slug="noun",
            )


class TestLessonSourceScoping:
    def test_lesson_tokens_gated_by_seed_inventory(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        from collections import Counter

        fake_lessons = (
            Counter({"las": 12, "xyzabc": 30, "mesa": 10, "un": 2}),
            {"las": ["Lesson X"]},
        )
        result = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="article",
            _lesson_counts=fake_lessons,
        )
        words = {i["word_text"]: i for i in result["items"]}
        # Seed word frequent in lessons: included, with lesson provenance.
        assert "las" in words
        assert any(s["type"] == "lesson_markdown" for s in words["las"]["sources"])
        assert any(s["type"] == "seed_inventory" for s in words["las"]["sources"])
        # Frequent but unseeded lesson tokens never enter this category.
        assert "xyzabc" not in words
        assert "mesa" not in words
        # Seed words appear even when lessons/blueprints never mention them.
        assert "unas" in words

    def test_stale_candidates_pruned_approved_kept(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        from crud.closed_class_inventories import (
            get_or_create_inventory,
            set_item_status,
            upsert_item,
        )

        inventory = get_or_create_inventory(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            word_category_id=article_category.id,
        )
        bogus, _ = upsert_item(db_session, inventory.id, "bogusword")
        keep, _ = upsert_item(db_session, inventory.id, "keepword")
        set_item_status(db_session, keep, "approved")

        result = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="article",
            _lesson_counts=(__import__("collections").Counter(), {}),
        )
        words = {i["word_text"] for i in result["items"]}
        assert "bogusword" not in words
        assert "keepword" in words
        assert result["items_removed"] >= 1


class TestLessonCountsCache:
    def test_second_call_uses_cache(self, db_session, language_es, language_en, monkeypatch):
        import services.closed_class_inventories as svc

        calls = {"n": 0}

        def fake_compute(db, language_id, native_language_id):
            calls["n"] += 1
            return (svc.Counter({"el": 5}), {})

        monkeypatch.setattr(svc, "_compute_lesson_token_counts", fake_compute)
        svc._LESSON_COUNTS_CACHE.clear()
        first = svc._lesson_token_counts(db_session, language_es.id, language_en.id)
        second = svc._lesson_token_counts(db_session, language_es.id, language_en.id)
        assert calls["n"] == 1
        assert first is second


class TestBlueprintTokenExtraction:
    """Regression: metadata strings (kind/mode/role/id/translation) must
    never become inventory candidates; value forms gated to the seed."""

    def _rule_with_blueprint(self, db_session, language_es, canonical_rule, slug, cells, base_words=None):
        category = WordCategory(name=slug.title(), slug=slug)
        db_session.add(category)
        db_session.commit()
        db_session.refresh(category)
        rule = GrammarRule(
            name=f"Test {slug} rule",
            language_id=language_es.id,
            word_category_id=category.id,
            canonical_rule_id=canonical_rule.id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        db_session.add(
            GrammarRuleExerciseTemplate(
                grammar_rule_id=rule.id,
                template={
                    "schema_version": 1,
                    "learning_objective": "test",
                    "exercise_blueprints": [
                        _blueprint("wordTransformation", {
                            "table": {"rows": [], "columns": [], "cells": cells,
                                      "baseWords": base_words or []}
                        }),
                    ],
                },
            )
        )
        db_session.commit()
        return category, rule

    def test_metadata_strings_never_harvested(self, db_session, language_es, canonical_rule):
        from services.closed_class_inventories import _blueprint_tokens

        _, rule = self._rule_with_blueprint(
            db_session, language_es, canonical_rule, "pronoun",
            cells=[[{"rowId": "r1", "value": "mí", "translation": "me",
                     "slots": [{"kind": "wordTransformation",
                                "parts": [{"mode": "transformation", "role": "form",
                                           "value": "mí", "baseWord": "yo"}],
                                "baseWordIndex": 0}]}]],
        )
        base_tokens, value_tokens = _blueprint_tokens(db_session, rule.id)
        assert set(base_tokens) == {"yo"}
        assert set(value_tokens) == {"mí"}
        junk = {"table", "wordtransformation", "transformation", "form",
                "you", "me", "r", "c", "r1", "c1", "blank"}
        assert not (set(base_tokens) | set(value_tokens)) & junk

    def test_value_forms_outside_seed_excluded_but_baseword_passes(
        self, db_session, language_es, language_en, canonical_rule
    ):
        # numeral: blueprint example has cien (value+baseWord) and ciento
        # (value only — a form of cien, not in the seed). Only cien collects.
        self._rule_with_blueprint(
            db_session, language_es, canonical_rule, "numeral",
            cells=[{"rowId": "r1", "value": "cien"},
                   {"rowId": "r2", "value": "ciento"}],
            base_words=["cien"],
        )
        result = collect_candidates(
            db_session, language_id=language_es.id,
            native_language_id=language_en.id, category_slug="numeral",
            _lesson_counts=(__import__("collections").Counter(), {}),
        )
        words = {i["word_text"] for i in result["items"]}
        assert "cien" in words
        assert "ciento" not in words


class TestProperNounNotInventory:
    def test_proper_noun_rejected_from_inventories(
        self, db_session, language_es, language_en
    ):
        # Names are an open set (stub-class): no closable inventory exists
        # for them, so collection refuses like any non-light category.
        db_session.add(WordCategory(name="Proper Nouns", slug="proper_noun"))
        db_session.commit()
        with pytest.raises(ValueError):
            collect_candidates(
                db_session, language_id=language_es.id,
                native_language_id=language_en.id, category_slug="proper_noun",
            )


class TestSeedDedupe:
    def test_seed_inventories_are_disjoint(self, db_session, language_es):
        from collections import defaultdict
        from services.language_profiles import get_profile

        where = defaultdict(list)
        for category, words in get_profile(db_session, language_es.id).seed_inventories.items():
            for word in words:
                where[word].append(category)
        overlaps = {w: c for w, c in where.items() if len(c) > 1}
        assert overlaps == {}


class TestRunLightPipeline:
    def _approved_item(self, db_session, language_es, language_en, article_category, article_rule, word="el"):
        import uuid

        result = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="article",
        )
        inventory_id = uuid.UUID(result["inventory_id"])
        matches = [i for i in list_items(db_session, inventory_id) if i.word_text == word]
        assert matches, f"{word} not collected: {[i.word_text for i in list_items(db_session, inventory_id)]}"
        set_item_status(db_session, matches[0], "approved")
        return inventory_id

    def test_complete_light_run(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        create_grammar_rule_row(db_session, article_rule.id, "Masculino", None, 1, 0)
        inventory_id = self._approved_item(
            db_session, language_es, language_en, article_category, article_rule
        )
        summary = run_light_pipeline(
            db_session,
            inventory_id,
            translator=lambda w, c: "the",
            forms_generator=lambda w, rows: {(1, 0): "el"},
            decider=lambda s, q: (_ for _ in ()).throw(AssertionError("single rule: no decider")),
        )
        assert summary["processed"] == 1
        assert summary["complete_for_class"] == 1
        word = db_session.query(BaseWord).filter_by(text="el").one()
        assert word.word_category_id == article_category.id
        assert db_session.query(WordTask).filter_by(base_word_id=word.id).count() == 0

    def test_empty_form_means_no_cell_not_missing(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        # el exists only in the Masculino row (position 0); the generator
        # answers "" for Femenino (position 1) instead of inventing a form.
        create_grammar_rule_row(db_session, article_rule.id, "Masculino", None, 1, 0)
        create_grammar_rule_row(db_session, article_rule.id, "Femenino", None, 1, 1)
        inventory_id = self._approved_item(
            db_session, language_es, language_en, article_category, article_rule
        )
        summary = run_light_pipeline(
            db_session,
            inventory_id,
            translator=lambda w, c: "the",
            forms_generator=lambda w, rows: {(1, 0): "el", (1, 1): ""},
            decider=lambda s, q: (_ for _ in ()).throw(AssertionError("single rule: no decider")),
        )
        assert summary["complete_for_class"] == 1
        result = summary["results"][0]
        assert result["forms_created"] == 1
        assert result["forms_no_cell"] == 1
        assert "forms" not in result["missing"]

    def test_rule_less_category_completes_on_translation_only(
        self, db_session, language_es, language_en
    ):
        """Conjunction has no grammar rules: the simplified light pipeline
        is translation alone (accepted_translation_only), no covering rule
        or forms demanded."""
        import uuid

        from models.word_categories import WordCategory

        conj = WordCategory(name="Conjunctions", slug="conjunction")
        db_session.add(conj)
        db_session.commit()
        db_session.refresh(conj)
        result = collect_candidates(
            db_session,
            language_id=language_es.id,
            native_language_id=language_en.id,
            category_slug="conjunction",
        )
        inventory_id = uuid.UUID(result["inventory_id"])
        item = [i for i in list_items(db_session, inventory_id) if i.word_text == "pero"][0]
        set_item_status(db_session, item, "approved")
        summary = run_light_pipeline(
            db_session,
            inventory_id,
            translator=lambda w, c: "but",
            decider=lambda s, q: (_ for _ in ()).throw(AssertionError("no rules: no decider")),
        )
        assert summary["complete_for_class"] == 1
        result0 = summary["results"][0]
        assert "covering_rule" not in result0["missing"]
        assert result0["accepted_translation_only"] is True
        assert result0["no_covering_rules"] is True

    def test_per_item_commit_survives_later_failure_and_reports_progress(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        # el (alphabetically first) completes and commits; la's translator
        # blows up — el must stay saved, la stays approved for a rerun.
        create_grammar_rule_row(db_session, article_rule.id, "Masculino", None, 1, 0)
        inventory_id = self._approved_item(
            db_session, language_es, language_en, article_category, article_rule, word="el"
        )
        self._approved_item(
            db_session, language_es, language_en, article_category, article_rule, word="la"
        )
        progress = []

        def flaky_translator(word_text, category_slug):
            if word_text == "la":
                raise RuntimeError("boom")
            return "the"

        with pytest.raises(RuntimeError):
            run_light_pipeline(
                db_session,
                inventory_id,
                translator=flaky_translator,
                forms_generator=lambda w, rows: {(1, 0): w},
                decider=lambda s, q: (_ for _ in ()).throw(AssertionError("single rule: no decider")),
                progress_cb=lambda result, index, total: progress.append(
                    (result["word_text"], index, total)
                ),
            )
        assert progress == [("el", 1, 2)]
        db_session.expire_all()
        items = {i.word_text: i for i in list_items(db_session, inventory_id)}
        assert items["el"].status == "imported"
        assert items["la"].status == "approved"
        assert db_session.query(BaseWord).filter_by(text="el").count() == 1

    def test_missing_translation_and_forms_queue_task(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        create_grammar_rule_row(db_session, article_rule.id, "Masculino", None, 1, 0)
        inventory_id = self._approved_item(
            db_session, language_es, language_en, article_category, article_rule
        )
        summary = run_light_pipeline(
            db_session,
            inventory_id,
            translator=lambda w, c: None,
            forms_generator=lambda w, rows: {},
            decider=lambda s, q: {"answers": {}},
        )
        assert summary["incomplete"] == 1
        result = summary["results"][0]
        assert "translation" in result["missing"]
        assert "forms" in result["missing"]
        task = db_session.query(WordTask).one()
        assert task.trigger == "inventory"
        assert task.status == "pending"

    def test_closed_inventory_refuses_run(
        self, db_session, language_es, language_en, article_category, article_rule
    ):
        from crud.closed_class_inventories import set_inventory_closed
        from models.closed_class_inventories import ClosedClassInventory

        inventory_id = self._approved_item(
            db_session, language_es, language_en, article_category, article_rule
        )
        set_inventory_closed(db_session, db_session.get(ClosedClassInventory, inventory_id), closed=True)
        with pytest.raises(ValueError):
            run_light_pipeline(db_session, inventory_id, translator=lambda w, c: "the")
