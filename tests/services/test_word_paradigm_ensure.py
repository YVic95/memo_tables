from crud.table_data import get_or_create_base_word
from models.grammar_rule_rows import GrammarRuleRow
from models.word_forms import WordForm
from models.word_rule_assignments import WordRuleAssignment
from services.word_paradigm_ensure import ensure_word_paradigms


def _rows(db_session, rule_id, count=3):
    rows = []
    for position in range(count):
        row = GrammarRuleRow(
            grammar_rule_id=rule_id,
            label=f"cell-{position}",
            description=None,
            table_no=0,
            position=position,
        )
        db_session.add(row)
        rows.append(row)
    db_session.commit()
    for row in rows:
        db_session.refresh(row)
    return rows


def _chosen(rule_id, **extra):
    entry = {
        "grammar_rule_id": str(rule_id),
        "blueprint_index": 0,
        "step_id": "00000000-0000-0000-0000-000000000001",
        "kind": "table",
        "band": "accept",
        "probability": 0.95,
    }
    entry.update(extra)
    return entry


def test_ensure_passes_rule_context_to_generator(
    db_session, language_es, word_category, grammar_rule
):
    """Row labels alone (Yo/Tú/...) are tense-ambiguous: the generator must
    receive the rule name so it returns THIS rule's forms (futuro, not presente)."""
    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=1)
    captured = {}

    def capturing_generator(word_text, rows):
        captured["rows"] = rows
        return {(0, 0): "mesa"}

    ensure_word_paradigms(
        db_session, word, [_chosen(grammar_rule.id)], forms_generator=capturing_generator
    )
    assert captured["rows"][0]["rule"] == grammar_rule.name


def test_clitic_for_label_matches_configured_label_variants(db_session, language_es):
    """Agent keys may use a shorter label form ('Ellos') than a rule's row
    ('ellos/ellas/ustedes') — lookup must match by segment, not exact key."""
    from services.word_paradigm_ensure import clitic_for_label

    from services.language_profiles import get_profile
    profile = get_profile(db_session, language_es.id)
    decomp = {"clitic_by_label": {"yo": "me", "ellos": "se", "él/ella": "se"}}
    assert clitic_for_label(decomp, "ellos/ellas/ustedes", profile) == "se"
    assert clitic_for_label(decomp, "Yo", profile) == "me"
    assert clitic_for_label(decomp, "Él/Ella/Usted", profile) == "se"
    assert clitic_for_label(decomp, "Vosotros", profile) is None
    assert clitic_for_label(None, "Yo", profile) is None
    # Standalone formal rows (negative-usted rules) resolve to the
    # él/ella and ellos groups; stored keys are canonicalized too, so
    # decompositions persisted under the old 'él/ella' key still match.
    assert clitic_for_label(decomp, "Usted", profile) == "se"
    assert clitic_for_label(decomp, "Ustedes", profile) == "se"
    assert clitic_for_label(decomp, "Él", profile) == "se"
    assert clitic_for_label(decomp, "Ella", profile) == "se"
    assert clitic_for_label(decomp, "Ellas", profile) == "se"


def test_person_key_segment_variants_from_profile(db_session, language_es):
    """Segment-aware canonicalization: gendered-pair and formal-address
    variants of the same person group share one key (levantarse writer
    skipped exercises whose stem rule wrote 'nosotros' where the compound
    rule wrote 'nosotros/nosotras')."""
    from services.word_paradigm_ensure import person_key

    from services.language_profiles import get_profile
    profile = get_profile(db_session, language_es.id)
    assert person_key("nosotros/nosotras", profile) == person_key("Nosotros", profile) == "nosotros"
    assert person_key("vosotros/vosotras", profile) == person_key("Vosotros", profile) == "vosotros"
    assert person_key("Él/Ella/Usted", profile) == person_key("él/ella", profile) == person_key("Usted", profile) == "él"
    assert person_key("ellos/ellas/ustedes", profile) == person_key("Ellos", profile) == person_key("Ustedes", profile) == "ellos"
    assert person_key("Yo, no", profile) == "yo"
    assert person_key("Tú", profile) == "tú"
    # Distinct groups stay distinct.
    assert person_key("Usted", profile) != person_key("Ustedes", profile)
    assert person_key("Nosotros", profile) != person_key("Vosotros", profile)


def test_decomposition_fn_converts_entry_list_to_mapping():
    """Structured schema uses a list of entries (providers reject free-form
    dict schemas); the fn converts them to the clitic_by_label mapping
    callers consume."""
    from services.word_light_generation import (
        CliticByLabelEntry,
        LexemeDecompositionResult,
        make_generative_decomposition_fn,
    )

    class _Chain:
        def invoke(self, prompt):
            return LexemeDecompositionResult(
                stem_word="levantar",
                is_composite=True,
                clitic_entries=[
                    CliticByLabelEntry(label="Yo", clitic="me"),
                    CliticByLabelEntry(label="Tú", clitic="te"),
                ],
            )

    class _FakeModel:
        def with_structured_output(self, schema):
            assert schema is LexemeDecompositionResult
            return _Chain()

    decompose = make_generative_decomposition_fn(
        target_language_name="Spanish", model=_FakeModel()
    )
    assert decompose("levantarse", ["Yo", "Tú"]) == {
        "stem_word": "levantar",
        "is_composite": True,
        "clitic_by_label": {"Yo": "me", "Tú": "te"},
    }


def test_forms_generator_prompt_includes_rule_context():
    from services.word_light_generation import make_generative_forms_generator

    prompts = []

    class _Chain:
        def invoke(self, prompt):
            prompts.append(prompt)
            return {"forms": [{"table_no": 0, "position": 0, "form": "abriré"}]}

    class _FakeModel:
        def with_structured_output(self, schema):
            return _Chain()

    generate = make_generative_forms_generator(
        target_language_name="Spanish", model=_FakeModel()
    )
    result = generate(
        "abrir",
        [{"table_no": 0, "position": 0, "label": "Yo",
          "rule": "Regular formation of the Spanish futuro simple"}],
    )
    assert result == {(0, 0): "abriré"}
    assert "futuro simple" in prompts[0]
    assert "not forms from another tense" in prompts[0]


def test_forms_generator_stays_single_token():
    """Design (plan §8): WordForms are single tokens of one word; multiword
    cells ("he corrido") are decomposed into ordered parts at exercise
    level, never stored as one form. Spaced answers are dropped, not glued."""
    from services.word_light_generation import make_generative_forms_generator

    class _Chain:
        def invoke(self, prompt):
            assert "single token (no spaces)" in prompt
            return {"forms": [
                {"table_no": 0, "position": 0, "form": "he corrido"},
                {"table_no": 0, "position": 1, "form": "corriendo"},
                {"table_no": 0, "position": 2, "form": ""},
            ]}

    class _FakeModel:
        def with_structured_output(self, schema):
            return _Chain()

    generate = make_generative_forms_generator(
        target_language_name="Spanish", model=_FakeModel()
    )
    result = generate("correr", [
        {"table_no": 0, "position": 0, "label": "Yo"},
        {"table_no": 0, "position": 1, "label": "Gerundio"},
        {"table_no": 0, "position": 2, "label": "Nosotros"},
    ])
    assert result == {(0, 1): "corriendo", (0, 2): ""}


def test_ensure_blocks_multiword_construction_rules(
    db_session, language_es, word_category, grammar_rule
):
    """Compound-construction rules (haber + participle etc.) decompose into
    ordered single-token parts at exercise time; ensure must not generate
    one glued form per row for them."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate

    word = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=2)
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=grammar_rule.id,
            template={"exercise_blueprints": [{
                "kind": "table",
                "example": {"table": {"cells": [[
                    {"slots": [{"kind": "table", "value": "he corrido"}],
                     "value": ["he corrido"]},
                ]]}},
            }]},
        )
    )
    db_session.commit()

    def exploding_generator(word_text, rows):  # must not be called
        raise AssertionError("generator called for multiword-construction rule")

    report = ensure_word_paradigms(
        db_session, word, [_chosen(grammar_rule.id)], forms_generator=exploding_generator
    )
    assert report["rules"][0]["status"] == "blocked_multiword"
    assert report["totals"]["blocked_multiword"] == 1
    assert db_session.query(WordForm).count() == 0


def test_usage_rule_mentioning_construction_in_description_is_not_multiword(
    db_session, language_es, word_category, grammar_rule
):
    """Regression: "Main uses of the Spanish futuro simple for future
    events" was flagged parts-based (and generated nothing, 6/6 with no
    forms) only because its DESCRIPTION mentions "ir a + infinitive" as a
    contrast. Construction detection must match the rule NAME, not the
    description; single-token blueprint examples stay single-token."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from services.word_paradigm_ensure import _rule_is_multiword_construction

    rule = GrammarRule(
        name="Main uses of the Spanish futuro simple for future events",
        description=(
            "How the futuro simple expresses future actions, in contrast "
            "with ir a + infinitive for near plans."
        ),
        language_id=language_es.id,
        word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)
    _rows(db_session, rule.id, count=2)
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=rule.id,
            template={"exercise_blueprints": [{
                "kind": "sentenceTransformation",
                "example": {"table": {"cells": [[
                    {"slots": [{"kind": "sentenceTransformation", "value": "saldré"}],
                     "value": ["saldré"]},
                ]]}},
            }]},
        )
    )
    db_session.commit()

    assert _rule_is_multiword_construction(db_session, rule.id) is False

    word = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    report = ensure_word_paradigms(
        db_session, word, [_chosen(rule.id)],
        forms_generator=lambda w, rows: {(0, 0): "correré", (0, 1): "correrás"},
    )
    (entry,) = report["rules"]
    assert entry["status"] == "complete"
    assert entry["forms_created"] == 2


def test_ensure_creates_assignment_and_forms(db_session, language_es, word_category, grammar_rule):
    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id)

    def fake_generator(word_text, rows):
        assert word_text == "mesa"
        return {(0, 0): "mesa", (0, 1): "mesas", (0, 2): ""}

    report = ensure_word_paradigms(
        db_session, word, [_chosen(grammar_rule.id)], forms_generator=fake_generator
    )

    (rule_report,) = report["rules"]
    assert rule_report["status"] == "complete"
    assert rule_report["forms_created"] == 2
    assert rule_report["forms_absent_empty"] == 1
    assert rule_report["forms_missing"] == 0
    assert report["totals"] == {
        "rules": 1,
        "complete": 1,
        "incomplete": 0,
        "blocked_no_rows": 0,
        "blocked_multiword": 0,
        "errors": 0,
        "forms_created": 2,
        "forms_existing": 0,
    }
    assignment = db_session.query(WordRuleAssignment).filter_by(base_word_id=word.id).one()
    forms = (
        db_session.query(WordForm)
        .filter_by(word_rule_assignment_id=assignment.id)
        .order_by(WordForm.form)
        .all()
    )
    assert [f.form for f in forms] == ["mesa", "mesas"]

    # Idempotent rerun: existing cells are not regenerated/recreated.
    calls = []

    def exploding_generator(word_text, rows):  # only the "" cell is re-asked
        calls.append(rows)
        return {(0, 2): ""}

    rerun = ensure_word_paradigms(
        db_session, word, [_chosen(grammar_rule.id)], forms_generator=exploding_generator
    )
    assert rerun["rules"][0]["forms_created"] == 0
    assert rerun["rules"][0]["forms_existing"] == 2
    assert db_session.query(WordForm).count() == 2


def test_ensure_reports_missing_and_blocked_rules(
    db_session, language_es, word_category, grammar_rule
):
    from models.grammar_rules import GrammarRule

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=2)
    blocked_rule = GrammarRule(
        name="Blocked rule (no rows)",
        description="no paradigm rows yet",
        language_id=language_es.id,
        word_category_id=word_category.id,
        canonical_rule_id=grammar_rule.canonical_rule_id,
    )
    db_session.add(blocked_rule)
    db_session.commit()
    db_session.refresh(blocked_rule)

    def partial_generator(word_text, rows):
        return {(0, 0): "mesa"}  # (0, 1) never answered

    report = ensure_word_paradigms(
        db_session,
        word,
        [_chosen(grammar_rule.id), _chosen(blocked_rule.id)],
        forms_generator=partial_generator,
    )
    by_status = {r["status"]: r for r in report["rules"]}
    assert by_status["incomplete"]["forms_missing"] == 1
    assert by_status["blocked_no_rows"]["rows_total"] == 0
    assert report["totals"]["incomplete"] == 1
    assert report["totals"]["blocked_no_rows"] == 1


def test_forms_generator_exception_recorded_in_report(
    db_session, language_es, word_category, grammar_rule
):
    """A raising forms generator must surface in the rule report, not
    vanish into a bare forms_missing count (live estar diagnostic)."""
    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=2)

    def exploding_generator(word_text, rows):
        raise RuntimeError("generator boom")

    report = ensure_word_paradigms(
        db_session, word, [_chosen(grammar_rule.id)], forms_generator=exploding_generator
    )
    (rule_report,) = report["rules"]
    assert rule_report["status"] == "incomplete"
    assert rule_report["forms_missing"] == 2
    assert rule_report["forms_created"] == 0
    assert rule_report["generator_error"] == "RuntimeError: generator boom"
    assert report["totals"]["incomplete"] == 1
    assert db_session.query(WordForm).count() == 0


def test_ensure_isolates_per_rule_failures(
    db_session, language_es, word_category, grammar_rule, monkeypatch
):
    """One rule exploding must not abort the batch (the live 500 path)."""
    import services.word_paradigm_ensure as ensure_mod

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=1)
    real_one_rule = ensure_mod._ensure_one_rule
    calls = {"n": 0}

    def flaky(db, word_, rid, generator, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return real_one_rule(db, word_, rid, generator, **kwargs)

    monkeypatch.setattr(ensure_mod, "_ensure_one_rule", flaky)
    report = ensure_mod.ensure_word_paradigms(
        db_session,
        word,
        [_chosen("00000000-0000-0000-0000-0000000000aa"), _chosen(grammar_rule.id)],
        forms_generator=lambda w, rows: {(0, 0): "mesa"},
    )
    assert report["totals"]["errors"] == 1
    assert report["totals"]["complete"] == 1
    assert [r["status"] for r in report["rules"]] == ["error", "complete"]


def test_assignment_for_recovers_from_unique_race(
    db_session, language_es, word_category, grammar_rule, monkeypatch
):
    """Concurrent insert wins -> IntegrityError -> re-read winner's row."""
    from sqlalchemy.exc import IntegrityError

    import services.word_paradigm_ensure as ensure_mod
    from crud.table_data import get_or_create_word_rule_assignment as real_create

    other = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    calls = {"n": 0}

    def racing(db, word_id, rule_id, commit=False):
        calls["n"] += 1
        if calls["n"] == 1:
            real_create(db, word_id, rule_id, commit=True)  # "winner" commits
            raise IntegrityError("INSERT", {}, Exception("duplicate key"))
        return real_create(db, word_id, rule_id, commit=commit)

    monkeypatch.setattr(ensure_mod, "get_or_create_word_rule_assignment", racing)
    assignment = ensure_mod._assignment_for(db_session, other.id, grammar_rule.id)
    assert assignment.base_word_id == other.id
    assert assignment.grammar_rule_id == grammar_rule.id


def test_ensure_multiword_rule_ensures_prerequisites(
    db_session, language_es, word_category, grammar_rule
):
    """Compound rule: no glued forms for the compound rule itself, but the
    auxiliary (haber) forms and the word's own participle token get ensured
    under their own rules."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_categories import WordCategory

    db_session.add(WordCategory(name="Verbs", slug="verb"))
    db_session.commit()

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    aux_rule = _rule("Present conjugation of haber as auxiliary")
    _rows(db_session, aux_rule.id, count=2)  # labels cell-0/cell-1 are fine here
    participle_rule = _rule("Regular past participle endings -ado and -ido")
    _rows(db_session, participle_rule.id, count=1)
    compound_rule = _rule("Formation of pretérito perfecto with haber + participle")
    _rows(db_session, compound_rule.id, count=2)
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=compound_rule.id,
            template={"exercise_blueprints": [{
                "kind": "wordTransformation",
                "example": {"table": {"cells": [[
                    {"slots": [
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                             "value": "he", "baseWord": "haber", "sourceRuleId": str(aux_rule.id)}], "value": "he"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "participle", "index": 0,
                             "value": "corrido", "baseWord": "correr"}], "value": "corrido"},
                    ], "value": ["he", "corrido"]},
                ]]}},
            }]},
        )
    )
    db_session.commit()

    word = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    generated_for = []

    def fake_generator(word_text, rows):
        generated_for.append(word_text)
        if word_text == "haber":
            return {(0, 0): "he", (0, 1): "has"}
        return {(0, 0): "corrido"}

    report = ensure_word_paradigms(
        db_session, word,
        [_chosen(compound_rule.id)],
        forms_generator=fake_generator,
    )
    entry = report["rules"][0]
    assert entry["status"] == "blocked_multiword"
    assert entry["prerequisites"]["auxiliary"][0]["word"] == "haber"
    assert entry["prerequisites"]["auxiliary"][0]["forms_created"] == 2
    assert entry["prerequisites"]["own_token"]["forms_created"] == 1
    assert set(generated_for) == {"haber", "correr"}
    # The auxiliary word is queued unfinished (depth-1 stub) for step 3.
    from models.base_words import BaseWord as _BW
    from models.word_tasks import WordTask as _WT

    haber_word = db_session.query(_BW).filter_by(text="haber").one()
    aux_task = db_session.query(_WT).filter_by(base_word_id=haber_word.id).one()
    assert aux_task.status == "pending"
    assert aux_task.trigger == "sentence_stub"
    assert aux_task.depth == 1

    # Nothing stored under the compound rule itself.
    import uuid as _uuid

    from models.word_forms import WordForm as _WF

    assert db_session.query(_WF).filter_by(
        word_rule_assignment_id=_uuid.UUID(entry["assignment_id"])
    ).count() == 0


def test_find_aux_rule_matches_tense(
    db_session, language_es, word_category, grammar_rule
):
    """Aux rule selection is tense-aware: pluscuamperfecto needs haber's
    imperfect forms, plain pretérito perfecto needs present forms."""
    from models.grammar_rules import GrammarRule
    from services.word_paradigm_ensure import _find_aux_rule

    def _rule(name, labels):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        _rows(db_session, rule.id, count=len(labels))
        # _rows labels are cell-N; rewrite to person labels for matching
        from models.grammar_rule_rows import GrammarRuleRow

        for row, label in zip(
            db_session.query(GrammarRuleRow).filter_by(grammar_rule_id=rule.id).all(),
            labels,
        ):
            row.label = label
        db_session.commit()
        return rule

    labels = ["Yo", "Tú"]
    present_aux = _rule("Present conjugation of haber as auxiliary", labels)
    imperfect = _rule("Regular pretérito imperfecto endings for -ar, -er and -ir verbs", labels)
    compound_present = _rule("Formation of pretérito perfecto with haber + participle", labels)
    compound_imperfect = _rule("Formation of the pretérito pluscuamperfecto", labels)

    assert _find_aux_rule(db_session, "haber", compound_present) is None
    assert _find_aux_rule(db_session, "haber", compound_imperfect, str(imperfect.id)).id == imperfect.id


def test_eligible_words_assemble_multiword_forms_for_display_only(
    db_session, language_es, word_category, grammar_rule
):
    """Step-4 payload shows assembled cells ("he corrido") for parts-based
    rules, assembled transiently from the stored single-token parts. The DB
    keeps parts separate: no spaced WordForm, nothing under the compound
    rule's own assignment (plan §8)."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_categories import WordCategory
    from models.word_tasks import WordTask
    from services.word_paradigm_ensure import eligible_generation_words

    db_session.add(WordCategory(name="Verbs", slug="verb"))
    db_session.commit()

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    aux_rule = _rule("Present conjugation of haber as auxiliary")
    _rows(db_session, aux_rule.id, count=2)
    participle_rule = _rule("Regular past participle endings -ado and -ido")
    _rows(db_session, participle_rule.id, count=1)
    compound_rule = _rule("Formation of pretérito perfecto with haber + participle")
    _rows(db_session, compound_rule.id, count=2)
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=compound_rule.id,
            template={"exercise_blueprints": [{
                "kind": "wordTransformation",
                "example": {"table": {"cells": [[
                    {"slots": [
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "verb", "index": 0,
                             "value": "he", "baseWord": "haber", "sourceRuleId": str(aux_rule.id)}], "value": "he"},
                        {"kind": "wordTransformation", "parts": [
                            {"mode": "transformation", "role": "participle", "index": 0,
                             "value": "corrido", "baseWord": "correr"}], "value": "corrido"},
                    ], "value": ["he", "corrido"]},
                ]]}},
            }]},
        )
    )
    db_session.commit()

    word = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)

    def fake_generator(word_text, rows):
        if word_text == "haber":
            return {(0, 0): "he", (0, 1): "has"}
        return {(0, 0): "corrido"}

    report = ensure_word_paradigms(
        db_session, word, [_chosen(compound_rule.id)],
        forms_generator=fake_generator,
    )
    db_session.add(WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1, status="partial",
        details={
            "suitability_review": {"chosen": [_chosen(compound_rule.id)]},
            "paradigm_ensure": report,
        },
    ))
    db_session.commit()

    (entry,) = [w for w in eligible_generation_words(db_session) if w["word_text"] == "correr"]
    (compound_forms,) = [
        g for g in entry["generated_forms"]
        if g["grammar_rule_id"] == str(compound_rule.id)
    ]
    assert compound_forms["forms"] == [
        {"label": "cell-0", "form": "he corrido"},
        {"label": "cell-1", "form": "has corrido"},
    ]
    # Display-only: stored forms stay single tokens of their own words.
    assert all(" " not in f.form for f in db_session.query(WordForm).all())
    compound_assignment = db_session.query(WordRuleAssignment).filter_by(
        base_word_id=word.id, grammar_rule_id=compound_rule.id
    ).one()
    assert db_session.query(WordForm).filter_by(
        word_rule_assignment_id=compound_assignment.id
    ).count() == 0


def test_unmodeled_negative_command_stays_blocked_without_name_inference(
    db_session, language_es, word_category, grammar_rule
):
    """Negative commands ('no corras') assemble as literal 'no' +
    present-subjunctive form. Regression: role=None tokenized parts used
    to fall back to the participle form, producing 'corrido corrido'."""
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_tasks import WordTask
    from services.word_paradigm_ensure import eligible_generation_words

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    def _labelled_rows(rule, labels):
        rows = []
        for pos, label in enumerate(labels):
            row = GrammarRuleRow(
                grammar_rule_id=rule.id, label=label, description=None,
                table_no=0, position=pos,
            )
            db_session.add(row)
            rows.append(row)
        db_session.commit()
        for row in rows:
            db_session.refresh(row)
        return rows

    subj_rule = _rule("Regular formation of the present subjunctive")
    _labelled_rows(subj_rule, ["Tú", "Vosotros"])
    neg_rule = _rule("Negative tú and vosotros commands")
    _labelled_rows(neg_rule, ["Tú", "Vosotros"])
    db_session.add(
        GrammarRuleExerciseTemplate(
            grammar_rule_id=neg_rule.id,
            template={"exercise_blueprints": [{
                "kind": "table",
                "example": {"table": {"cells": [[
                    {"slots": [{"kind": "table", "value": "no corras"}],
                     "value": ["no corras"]},
                ]]}},
            }]},
        )
    )
    db_session.commit()

    word = get_or_create_base_word(db_session, "correr", language_es.id, word_category.id)
    report = ensure_word_paradigms(
        db_session, word, [_chosen(neg_rule.id)],
        forms_generator=lambda w, rows: {(0, 0): "corras", (0, 1): "corráis"},
    )
    (entry,) = report["rules"]
    assert entry["status"] == "blocked_multiword"
    assert entry["prerequisites"].get("command_form") is None
    assert "auxiliary" in entry["prerequisites"]

    db_session.add(WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1, status="partial",
        details={
            "suitability_review": {"chosen": [_chosen(neg_rule.id)]},
            "paradigm_ensure": report,
        },
    ))
    db_session.commit()
    (word_entry,) = [w for w in eligible_generation_words(db_session) if w["word_text"] == "correr"]
    assert not any(g["grammar_rule_id"] == str(neg_rule.id) for g in word_entry["generated_forms"])


def test_reflexive_word_decomposed_by_agent_into_stem_and_clitic(
    db_session, language_es, word_category, grammar_rule
):
    """Generic decomposition: blueprint per-row specs contain a pronoun
    selection part, so one (injected) agent call decomposes 'levantarse'
    into stem 'levantar' + clitic tokens. Stem forms are ensured clean,
    composite display assembles [clitic, stem] — no language-specific
    pronoun tables in code."""
    from models.base_words import BaseWord
    from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
    from models.grammar_rules import GrammarRule
    from models.word_tasks import WordTask
    from services.word_paradigm_ensure import (
        blueprint_part_specs_by_row,
        eligible_generation_words,
    )

    def _rule(name):
        rule = GrammarRule(
            name=name, description=name, language_id=language_es.id,
            word_category_id=word_category.id,
            canonical_rule_id=grammar_rule.canonical_rule_id,
        )
        db_session.add(rule)
        db_session.commit()
        db_session.refresh(rule)
        return rule

    def _labelled_rows(rule, labels):
        rows = []
        for pos, label in enumerate(labels):
            row = GrammarRuleRow(
                grammar_rule_id=rule.id, label=label, description=None,
                table_no=0, position=pos,
            )
            db_session.add(row)
            rows.append(row)
        db_session.commit()
        for row in rows:
            db_session.refresh(row)
        return rows

    present_rule = _rule("Regular present tense endings for -ar, -er, -ir verbs")
    _labelled_rows(present_rule, ["Yo", "Tú"])
    refl_rule = _rule("Regular reflexive -ar verbs in the present tense")
    _labelled_rows(refl_rule, ["Yo", "Tú"])

    def _cell(pronoun, verb_form, base_word):
        return {"slots": [{"kind": "table", "parts": [
            {"mode": "selection", "role": "pronoun", "index": 0, "value": pronoun},
            {"mode": "transformation", "role": "verb", "index": 1,
             "value": verb_form, "baseWord": base_word},
        ], "value": f"{pronoun} {verb_form}"}], "value": [f"{pronoun} {verb_form}"]}

    db_session.add(GrammarRuleExerciseTemplate(
        grammar_rule_id=refl_rule.id,
        template={"exercise_blueprints": [{
            "kind": "table",
            "example": {"table": {
                "rows": [{"label": "Yo"}, {"label": "Tú"}],
                "columns": [{"label": "lavar"}, {"label": "levantar"}],
                "cells": [
                    [_cell("me", "lavo", "lavar"), _cell("me", "levanto", "levantar")],
                    [_cell("te", "lavas", "lavar"), _cell("te", "levantas", "levantar")],
                ],
            }},
        }]},
    ))
    db_session.commit()

    specs = blueprint_part_specs_by_row(db_session, refl_rule.id)
    assert specs["yo"][0] == {
        "role": "pronoun", "mode": "selection", "base_word": None, "value": "me",
    }
    assert specs["tú"][0]["value"] == "te"

    word = get_or_create_base_word(db_session, "levantarse", language_es.id, word_category.id)
    calls = {"decompose": 0}

    def fake_decompose(word_text, row_labels):
        calls["decompose"] += 1
        assert word_text == "levantarse"
        return {
            "stem_word": "levantar",
            "is_composite": True,
            "clitic_by_label": {"Yo": "me", "Tú": "te"},
        }

    def fake_generator(word_text, rows):
        if word_text == "levantar":
            return {(0, 0): "levanto", (0, 1): "levantas"}
        return {(0, 0): "melevanto", (0, 1): "televantas"}

    chosen = [_chosen(present_rule.id), _chosen(refl_rule.id)]
    report = ensure_word_paradigms(
        db_session, word, chosen,
        forms_generator=fake_generator, decompose_fn=fake_decompose,
    )
    assert calls["decompose"] == 1  # cached across rules in the run
    refl_entry = next(r for r in report["rules"] if r["grammar_rule_id"] == str(refl_rule.id))
    assert refl_entry["prerequisites"]["decomposition"]["stem_word"] == "levantar"

    stem = db_session.query(BaseWord).filter_by(text="levantar").one()
    stem_assignment = db_session.query(WordRuleAssignment).filter_by(
        base_word_id=stem.id, grammar_rule_id=present_rule.id
    ).one()
    stem_forms = {
        f.grammar_rule_row_id: f.form
        for f in db_session.query(WordForm).filter_by(
            word_rule_assignment_id=stem_assignment.id
        )
    }
    assert set(stem_forms.values()) == {"levanto", "levantas"}
    # A whole-token blueprint stays whole-token; stem decomposition is used
    # only when the blueprint explicitly declares a separate pronoun part.
    composite_assignment = db_session.query(WordRuleAssignment).filter_by(
        base_word_id=word.id, grammar_rule_id=present_rule.id
    ).one()
    composite_forms = db_session.query(WordForm).filter_by(
        word_rule_assignment_id=composite_assignment.id
    )
    assert composite_forms.count() == 2

    db_session.add(WordTask(
        base_word_id=word.id, trigger="manual_form", depth=1, status="partial",
        details={
            "suitability_review": {"chosen": chosen},
            "paradigm_ensure": report,
        },
    ))
    db_session.commit()
    (entry_word,) = [w for w in eligible_generation_words(db_session) if w["word_text"] == "levantarse"]
    by_rule = {g["grammar_rule_id"]: g["forms"] for g in entry_word["generated_forms"]}
    assert by_rule[str(present_rule.id)] == [
        {"label": "Yo", "form": "melevanto"},
        {"label": "Tú", "form": "televantas"},
    ]
    assert by_rule[str(refl_rule.id)] == [
        {"label": "Yo", "form": "me levanto"},
        {"label": "Tú", "form": "te levantas"},
    ]


def test_ensure_rule_filter_pilots_single_rule(
    db_session, language_es, word_category, grammar_rule
):
    import uuid

    word = get_or_create_base_word(db_session, "mesa", language_es.id, word_category.id)
    _rows(db_session, grammar_rule.id, count=1)

    report = ensure_word_paradigms(
        db_session,
        word,
        [_chosen(grammar_rule.id), _chosen(uuid.uuid4())],
        forms_generator=lambda w, rows: {(0, 0): "mesa"},
        rule_ids=[grammar_rule.id],
    )
    assert [r["grammar_rule_id"] for r in report["rules"]] == [str(grammar_rule.id)]
