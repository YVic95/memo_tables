import pytest

from crud.table_data import (
    create_grammar_rule_row,
    create_word_rule_assignment,
    get_or_create_base_word,
    get_or_create_word_form,
    get_or_create_word_translation,
)
from crud.word_tasks import get_or_create_task, transition_task
from graphs.category_table_config import (
    PIPELINE_MODES,
    pipeline_mode_for_slug,
)
from models.word_categories import WordCategory
from services.word_lookup import (
    AMBIGUOUS,
    EXISTS_AS_FORM,
    EXISTS_COMPLETE,
    EXISTS_STUB,
    MULTI_WORD,
    NOT_FOUND,
    lookup_word,
    resolve_typed_word,
)


@pytest.fixture()
def verb_category(db_session):
    cat = WordCategory(name="Verbs", slug="verb")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    return cat


@pytest.fixture()
def article_category(db_session):
    cat = WordCategory(name="Articles", slug="article")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    return cat


def _complete_word(db_session, word, *, native_id, grammar_rule):
    get_or_create_word_translation(db_session, word.id, native_id, "table")
    assignment = create_word_rule_assignment(db_session, word.id, grammar_rule.id)
    row = create_grammar_rule_row(
        db_session, grammar_rule.id, "singular", None, 1, 0
    )
    get_or_create_word_form(db_session, assignment.id, row.id, word.text)
    return assignment


class TestPipelineModes:
    def test_fourteen_slugs_partitioned(self):
        assert set(PIPELINE_MODES) == {
            "noun", "verb", "adjective", "adverb",
            "article", "preposition", "conjunction", "pronoun", "determiner",
            "interjection", "numeral", "composite", "proper_noun", "particle",
        }
        assert pipeline_mode_for_slug("noun") == "full"
        assert pipeline_mode_for_slug("verb") == "full"
        assert pipeline_mode_for_slug("article") == "light"
        assert pipeline_mode_for_slug("composite") == "light"
        assert pipeline_mode_for_slug("particle") == "light"
        # Open set of names: stub-only, never light inventory or full pipeline.
        assert pipeline_mode_for_slug("proper_noun") == "stub"

    def test_unknown_slug_rejected(self):
        with pytest.raises(ValueError):
            pipeline_mode_for_slug("bogus")


class TestLookupWord:
    def test_not_found(self, db_session, language_es, word_category):
        result = lookup_word(db_session, "mesa", language_id=language_es.id)
        assert result.outcome == NOT_FOUND
        assert result.base_word is None

    def test_casefold_and_trim_normalization(self, db_session, language_es, word_category):
        get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
        result = lookup_word(db_session, "  MESA ", language_id=language_es.id)
        assert result.base_word is not None
        assert result.base_word.text == "mesa"
        assert result.lookup_key == "mesa"

    def test_bare_word_is_stub_with_missing_pieces(
        self, db_session, language_es, word_category
    ):
        get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
        result = lookup_word(db_session, "mesa", language_id=language_es.id)
        assert result.outcome == EXISTS_STUB
        assert result.state.missing == ["translation", "assignment"]
        assert not result.state.is_complete

    def test_complete_word(self, db_session, language_es, language_en, word_category, grammar_rule):
        word = get_or_create_base_word(
            db_session, "mesa", language_es.id, word_category.id
        )
        _complete_word(db_session, word, native_id=language_en.id, grammar_rule=grammar_rule)
        result = lookup_word(db_session, "mesa", language_id=language_es.id)
        assert result.outcome == EXISTS_COMPLETE
        assert result.state.is_complete
        assert result.state.assignment_count == 1
        assert result.state.form_count == 1

    def test_open_task_means_stub_even_when_pieces_exist(
        self, db_session, language_es, language_en, word_category, grammar_rule
    ):
        word = get_or_create_base_word(
            db_session, "mesa", language_es.id, word_category.id
        )
        _complete_word(db_session, word, native_id=language_en.id, grammar_rule=grammar_rule)
        task = get_or_create_task(db_session, word.id, "sentence_stub")
        result = lookup_word(db_session, "mesa", language_id=language_es.id)
        assert result.outcome == EXISTS_STUB
        assert result.state.open_task_statuses == ["pending"]
        transition_task(db_session, task, "done")
        assert lookup_word(db_session, "mesa", language_id=language_es.id).outcome == EXISTS_COMPLETE

    def test_accepted_translation_only_counts_complete(
        self, db_session, language_es, language_en, word_category
    ):
        word = get_or_create_base_word(
            db_session, "mesa", language_es.id, word_category.id
        )
        from crud.table_data import get_or_create_word_translation

        get_or_create_word_translation(db_session, word.id, language_en.id, "table")
        task = get_or_create_task(db_session, word.id, "inventory")
        task.details = {"accepted_translation_only": True, "missing": ["covering_rule"]}
        db_session.commit()
        transition_task(db_session, task, "done", reason="accepted translation-only")
        result = lookup_word(db_session, "mesa", language_id=language_es.id)
        assert result.outcome == EXISTS_COMPLETE
        assert result.state.accepted_translation_only
        assert result.state.missing == []

    def test_rule_less_light_category_translation_only_counts_complete(
        self, db_session, language_es, language_en
    ):
        """Light categories with zero covering rules (conjunction etc.)
        complete on translation alone, without a manual acceptance flag."""
        from models.word_categories import WordCategory

        conj = WordCategory(name="Conjunctions", slug="conjunction")
        db_session.add(conj)
        db_session.commit()
        db_session.refresh(conj)
        word = get_or_create_base_word(
            db_session, "pero", language_es.id, conj.id
        )
        from crud.table_data import get_or_create_word_translation

        get_or_create_word_translation(db_session, word.id, language_en.id, "but")
        result = lookup_word(db_session, "pero", language_id=language_es.id)
        assert result.outcome == EXISTS_COMPLETE
        assert result.state.accepted_translation_only
        assert result.state.missing == []

    def test_homograph_across_categories_is_ambiguous(
        self, db_session, language_es, word_category, verb_category
    ):
        get_or_create_base_word(db_session, "banco", language_es.id, word_category.id)
        get_or_create_base_word(db_session, "banco", language_es.id, verb_category.id)
        result = lookup_word(db_session, "banco", language_id=language_es.id)
        assert result.outcome == AMBIGUOUS
        assert len(result.candidates) == 2
        # With a category hint the exact row resolves.
        hinted = lookup_word(
            db_session, "banco", language_id=language_es.id,
            word_category_id=word_category.id,
        )
        assert hinted.base_word.word_category_id == word_category.id

    def test_same_category_different_senses_is_ambiguous_without_hint(
        self, db_session, language_es, word_category
    ):
        get_or_create_base_word(db_session, "banco", language_es.id, word_category.id)
        get_or_create_base_word(
            db_session, "banco", language_es.id, word_category.id,
            sense_hint="financial institution",
        )
        result = lookup_word(db_session, "banco", language_id=language_es.id)
        assert result.outcome == AMBIGUOUS
        hinted = lookup_word(
            db_session, "banco", language_id=language_es.id,
            word_category_id=word_category.id, sense_hint="Financial Institution",
        )
        assert hinted.base_word.sense_hint == "financial institution"

    def test_as_form_resolves_to_lemma(
        self, db_session, language_es, language_en, verb_category, grammar_rule
    ):
        from models.grammar_rules import GrammarRule

        verb_rule = GrammarRule(
            name="Present",
            language_id=language_es.id,
            word_category_id=verb_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(verb_rule)
        db_session.commit()
        db_session.refresh(verb_rule)
        word = get_or_create_base_word(
            db_session, "hablar", language_es.id, verb_category.id
        )
        assignment = create_word_rule_assignment(db_session, word.id, verb_rule.id)
        row = create_grammar_rule_row(db_session, verb_rule.id, "yo", None, 1, 0)
        get_or_create_word_form(db_session, assignment.id, row.id, "hablo")

        result = lookup_word(db_session, "hablo", language_id=language_es.id)
        assert result.outcome == EXISTS_AS_FORM
        assert result.base_word.text == "hablar"
        assert result.as_form_matches[0]["word_form"].form == "hablo"

    def _verb_with_form(
        self, db_session, language_es, verb_category, grammar_rule,
        *, verb_text="partir", form_text="parte",
    ):
        from models.grammar_rules import GrammarRule

        verb_rule = GrammarRule(
            name="Present",
            language_id=language_es.id,
            word_category_id=verb_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(verb_rule)
        db_session.commit()
        db_session.refresh(verb_rule)
        word = get_or_create_base_word(
            db_session, verb_text, language_es.id, verb_category.id
        )
        assignment = create_word_rule_assignment(db_session, word.id, verb_rule.id)
        row = create_grammar_rule_row(db_session, verb_rule.id, "yo", None, 1, 0)
        get_or_create_word_form(db_session, assignment.id, row.id, form_text)
        return word, verb_rule

    def test_category_hint_does_not_as_form_resolve_across_categories(
        self, db_session, language_es, language_en, word_category,
        verb_category, grammar_rule,
    ):
        """F1 (noun pilot): typed noun lemma coinciding with a stored verb
        form must NOT resolve to the verb when a noun category hint was
        supplied — NOT_FOUND lets lemma resolution/classification judge
        the typed lemma (.parte. -> verb *partir* derailed noun runs)."""
        self._verb_with_form(db_session, language_es, verb_category, grammar_rule)

        hinted_noun = lookup_word(
            db_session, "parte", language_id=language_es.id,
            word_category_id=word_category.id,
        )
        assert hinted_noun.outcome == NOT_FOUND
        assert hinted_noun.base_word is None
        # The cross-category form match stays visible for diagnostics.
        assert [m["word_form"].form for m in hinted_noun.as_form_matches] == ["parte"]

        # Unhinted path unchanged: as-form still resolves to the verb.
        unhinted = lookup_word(db_session, "parte", language_id=language_es.id)
        assert unhinted.outcome == EXISTS_AS_FORM
        assert unhinted.base_word.text == "partir"

        # A hint for the form's own category still resolves as-form.
        hinted_verb = lookup_word(
            db_session, "parte", language_id=language_es.id,
            word_category_id=verb_category.id,
        )
        assert hinted_verb.outcome == EXISTS_AS_FORM
        assert hinted_verb.base_word.text == "partir"

    def test_category_hint_no_cross_category_lemma_ambiguity(
        self, db_session, language_es, word_category, verb_category
    ):
        """A lemma row existing only in another category does not block a
        hinted lookup as AMBIGUOUS: no exact row in the hinted category
        means NOT_FOUND (classification judges the typed lemma)."""
        get_or_create_base_word(db_session, "poder", language_es.id, verb_category.id)
        hinted = lookup_word(
            db_session, "poder", language_id=language_es.id,
            word_category_id=word_category.id,
        )
        assert hinted.outcome == NOT_FOUND
        assert hinted.base_word is None
        unhinted = lookup_word(db_session, "poder", language_id=language_es.id)
        assert unhinted.outcome == EXISTS_STUB

    def test_lookup_index_invalidates_on_writes_within_session(
        self, db_session, language_es, word_category, grammar_rule
    ):
        """The per-session lookup index (performance) must not go stale:
        words/forms created after a lookup are visible to the next one
        on the same session."""
        assert lookup_word(
            db_session, "nueva", language_id=language_es.id
        ).outcome == NOT_FOUND
        word = get_or_create_base_word(
            db_session, "nueva", language_es.id, word_category.id
        )
        result = lookup_word(db_session, "nueva", language_id=language_es.id)
        assert result.outcome == EXISTS_STUB
        assert result.base_word.id == word.id

        assert lookup_word(
            db_session, "nuevas", language_id=language_es.id
        ).outcome == NOT_FOUND
        assignment = create_word_rule_assignment(
            db_session, word.id, grammar_rule.id
        )
        row = create_grammar_rule_row(
            db_session, grammar_rule.id, "plural", None, 2, 0
        )
        get_or_create_word_form(db_session, assignment.id, row.id, "nuevas")
        as_form = lookup_word(db_session, "nuevas", language_id=language_es.id)
        assert as_form.outcome == EXISTS_AS_FORM
        assert as_form.base_word.id == word.id

    def test_accent_folded_suggestion_does_not_match(
        self, db_session, language_es, word_category
    ):
        get_or_create_base_word(db_session, "sí", language_es.id, word_category.id)
        result = lookup_word(db_session, "si", language_id=language_es.id)
        assert result.outcome == NOT_FOUND
        assert [w.text for w in result.accent_folded_candidates] == ["sí"]

    def test_multi_word_rejected(self, db_session, language_es):
        result = lookup_word(db_session, "por favor", language_id=language_es.id)
        assert result.outcome == MULTI_WORD
        assert result.is_multi_word

    def test_blank_input(self, db_session, language_es):
        result = lookup_word(db_session, "   ", language_id=language_es.id)
        assert result.outcome == NOT_FOUND


class TestResolveTypedWord:
    def test_lemma_first_resolution(self, db_session, language_es, word_category):
        get_or_create_base_word(db_session, "hablar", language_es.id, word_category.id)
        result = resolve_typed_word(
            db_session,
            "hablo",
            language_id=language_es.id,
            lemmatize=lambda text: "hablar" if text == "hablo" else text,
        )
        assert result.base_word.text == "hablar"
        assert result.typed_text == "hablo"
        assert result.lemma_resolution == {"status": "resolved", "lemma": "hablar"}

    def test_lemmatizer_not_called_when_found(
        self, db_session, language_es, word_category
    ):
        get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
        calls = []

        def lemmatize(text):
            calls.append(text)
            return text

        result = resolve_typed_word(
            db_session, "mesa", language_id=language_es.id, lemmatize=lemmatize
        )
        assert calls == []
        assert result.outcome == EXISTS_STUB

    def test_lemmatizer_failure_flagged(self, db_session, language_es):
        def boom(text):
            raise RuntimeError("llm down")

        result = resolve_typed_word(
            db_session, "hablo", language_id=language_es.id, lemmatize=boom
        )
        assert result.outcome == NOT_FOUND
        assert result.lemma_resolution["status"] == "failed"

    def test_no_lemmatizer_wired(self, db_session, language_es):
        result = resolve_typed_word(db_session, "hablo", language_id=language_es.id)
        assert result.outcome == NOT_FOUND
        assert result.lemma_resolution["status"] == "not_attempted"
