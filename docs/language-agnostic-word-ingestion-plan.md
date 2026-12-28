# Language-Agnostic Word Ingestion — Remediation Plan

**Status:** Implemented in the working tree (2026-12-26); full test suite verified.
This document records remediation of Spanish-specific assumptions baked into the
word-ingestion pipeline during Phases 1–4, so a target language without a profile
degrades generically instead of falling back to Spanish.

**Companion plan:** `docs/word-ingestion-pipeline-plan.md` (the original pipeline design;
note it is currently uncommitted in the working tree and its Appendix A.15 handoff is
stale — it stops at Phase 2 slice C, while `main` has since landed Phase 3/4/5).
This document supersedes nothing in that plan's design decisions; it removes
language-specific implementation assumptions and records the explicit metadata now
required where generic behavior cannot safely infer a construction.

**Audit baseline:** `memo_tables/` at commit `9fe5107` (2026-12-26). Audit file/line
references describe that baseline; implementation details describe the current
working tree and those line numbers may have drifted.

---

## 1. Problem statement

The pipeline's core skeleton is language-parameterized: lookup, classification,
suitability, and sentence generation all take the target language (id/name) from the
DB. However, during Phases 1–4 a ring of Spanish-specific constants, prompt guidance,
closed tag vocabularies, and rule-name-parsing logic was hardcoded in Python. The
original intent (see companion plan §4.4: *"'is `noun` open-class?' is a fixed fact,
decided once by you — never asked of the decision model per word"*, and §11.3B:
contracted/composite families are *"inventoried per language pair"*) was that such
facts are **per-language data**, editable by admin. In practice they became code
constants tuned to Spanish.

Spanish *content* in the DB (grammar rules, exercise blueprints, lessons for es→en)
is data and is **not** part of this problem. Only code is in scope.

### Governing principle for the fix

> **Per-language data lives in a per-language settings row. Code contains only
> generic mechanism. If a language has no settings row, behavior must degrade to
> generic (no seeds, no aliases, generic guidance) — never fall back to Spanish.**

---

## 2. Audit — every language-specific spot (verified at `9fe5107`)

Severity: **B** = blocks/wrong-results for another language, **C** = cosmetic/comment only.

### 2A. Pure data lists in code (move to settings table as-is)

| # | What | Where | Introduced | Severity |
|---|---|---|---|---|
| A1 | `SEED_INVENTORIES["es"]` — article/pronoun/determiner/preposition/conjunction/interjection/numeral/`composite: ("del","al")`/`particle: ("pues","ya")` tuples | `services/closed_class_inventories.py:82-167`; used `:336`, `:361-366`, `:377-387` (collection gating) and `services/sentence_persistence.py:36-54`, `:96-142` (stub filing, §7.2 step 4) | `b408de2` | B |
| A2 | `AUXILIARY_WORDS = {"haber","ir","estar"}` | `services/word_paradigm_ensure.py:359`; consumed `:542`, `:1136`, `:1229`, `:1268`, `services/exercise_writer.py:683` | `0e860db` | B |
| A3 | `_PERSON_SEGMENT_ALIASES` (`él/ella/usted→él`, `nosotros/nosotras→nosotros`, `vosotros/vosotras→vosotros`, plus `he/she/it→he`) and `", no"` strip | `services/word_paradigm_ensure.py:445-459`, `:469`; literal `"no"` insertion `:1125-1128`. `person_key()` used at `:515,526,583,741,759,780,901,914,994,1047,1084,1142` and imported by `services/exercise_writer.py:57` | `cb3ca05` | B |
| A4 | `_DERIVE_REFLEXIVE_PRONOUNS = {"me","te","se","nos","os"}` | `services/exercise_templates.py:236`; used `:396,437,506,519,631,700,835,845` | `da84b3a` (pre-pipeline, Dec 22) — but Phase 3/4 writer now depends on this derivation layer | B |

### 2B. Prompt guidance + closed tag vocabulary (Spanish morphology)

| # | What | Where | Introduced | Severity |
|---|---|---|---|---|
| B1 | `_CATEGORY_GUIDANCE` — verb: "regular -ar/-er/-ir, stem change e->ie/o->ue/e->i, irregular yo (-go/-zco), future `tendré/saldré`, preterite `-uv- tuve`"; noun: masculine/feminine + `-o/-a` exceptions; adjective: "apocopated short form"; adverb: "-mente from the feminine adjective". Invoked for any language; only the language *name* is swapped (`:92-107`) | `services/word_pattern.py:42-73` | `8937e12` | B (actively misinstructs the extractor for e.g. German/French) |
| B2 | `WordSubtype` is a closed `Literal` of Spanish-shaped tags (`stem_e_ie`, `stem_o_ue`, `irregular_yo`, `plural_es`, `apocopated`, `mente_derived`, …); deterministic filter in suitability | `graphs/exercise_template_models.py:29-42`, description `:44-48`; matched at `services/word_suitability.py:214-229`. One-off DB-population scripts: `scripts/apply_blueprint_subtypes.py:36-71`, `scripts/suggest_blueprint_subtypes.py:25-54` | `8937e12` | B |
| B3 | Lemmatizer prompt: "singular **masculine**/base form, a **contractible** form returns its base form" | `services/word_lemmatization.py:38-42` | `6ed3b50` | B (wrong lemma convention for many languages) |
| B4 | Exercise-blueprint authoring prompts and subtype picker also enumerate Spanish-shaped transformations (e.g. `-se`, six Spanish persons, `o→ue`) | `graphs/exercise_blueprint_graph.py`, `graphs/exercise_template_graph.py`, `static/js/exercise_templates.js` | pre-existing | B |

### 2C. Validators with no DB/language context (hardest — no session available)

| # | What | Where | Introduced | Severity |
|---|---|---|---|---|
| C1 | `_ENGLISH_VALUE_WORDS` (assumes native/support language = English) | `graphs/exercise_template_models.py:58-62` | `da84b3a` | B for non-English native pairs; pair-scoped, not target-language-scoped |
| C2 | `_ARTICLES = {el,la,los,las,un,una,unos,unas}` (answer-copy check) | `graphs/exercise_template_models.py:63`, used `:796` | `da84b3a` | B |
| C3 | `_person_groups()` (yo/tu/él/ella/usted/nosotros/vosotros/ellos/ellas/ustedes) and `_REFLEXIVE_PRONOUN_BY_PERSON` (`yo→me, tu→te, el_ella_usted→se, nosotros→nos, vosotros→os, ellos→se`) | `graphs/exercise_template_models.py:71-102` | `da84b3a` | B |
| C4 | `_check_reflexive_phrase()` — multiword values allowed only for reflexive pronoun + verb from an infinitive ending in `-se` (`lavarse`), pronoun must match row person; extended to compounds by `_check_compound_phrase()` | `graphs/exercise_template_models.py:105-131`, `:151-177` | `da84b3a`, extended `cb3ca05` | B |

These are pure Pydantic validators: no DB session, no language parameter. This is
why a settings table alone does not fix §2C (see §4, Phase 3).

### 2D. Construction logic keyed on Spanish rule names / forms (needs code change, not just data)

| # | What | Where | Introduced | Severity |
|---|---|---|---|---|
| D1 | Multiword-construction detection by regex over the **rule name**: `(haber\|haya\|hubiera\|hube)…participle`, `ir a + infinitive`, `estar + gerund` | `services/word_paradigm_ensure.py:306-310` (supplement to the generic blueprint-parts detection at `:313-356`) | `0e860db` | B |
| D2 | Synthetic `ir a + infinitive` part template hardcoding base word `"ir"` and literal `"a"` when the rule name contains `ir a + infinitive` | `services/word_paradigm_ensure.py:432-437` | `0e860db` | B |
| D3 | Auxiliary tense chosen from compound rule name keywords: `pluscuamperfecto→imperfecto`, `futuro perfecto→futuro`, `hubiera`, `hube→pretérito indefinido`, `ir a + infinitive→present`; present-vs-subjunctive name guard | `services/word_paradigm_ensure.py:495-510`, `:534` | `0e860db` | B |
| D4 | Negative command = literal `no` + present-subjunctive form; detection by English words in rule name (`negative`+`command`, `present subjunctive`, `regular formation`) | `services/word_paradigm_ensure.py:638-663` (`is_negative_command_name`, `find_present_subjunctive_rule`); used `services/exercise_writer.py:619-620,711-721`, `word_paradigm_ensure.py:1296-1301` | `0e860db`/`cb3ca05` | B |
| D5 | Clitic/enclitic machinery: decomposition prompt ("reflexive verb lemma may contain a pronoun clitic fused to the stem"), clitic-per-person-label insertion before finite verb, enclitic-suffix detection in imperatives | Prompt `services/word_light_generation.py:49-82`; display/insertion `services/word_paradigm_ensure.py:152-193,1162-1175`; writer `services/exercise_writer.py:647-674,728-740,1131-1147,1919-1924` | `0e860db`/`cb3ca05` | B for languages with different clitic placement (Fr. proclisis/elision, Ger. separable verbs) |

Note: the *primary* multiword mechanism is already generic — parts templates are
read from blueprint example JSON (`multiword_part_templates`, `word_paradigm_ensure.py:362-428`;
`blueprint_part_specs_by_row`, `:666+`). §2D items are fallback/special-case paths
layered on top for Spanish constructions the blueprints didn't express.

### 2E. Global (not per-language) structural assumptions

| # | What | Where | Introduced | Severity |
|---|---|---|---|---|
| E1 | `pipeline_mode` is a global code dict per category slug (full = noun/verb/adjective/adverb; light = 9 slugs; stub = proper_noun); raises on unknown slug. This is category-processing policy, not inherently language data; the concern is fixed category coverage, not Spanish morphology. Companion plan §4.4 deferred the DB column to "optional Phase 5" — never landed | `graphs/category_table_config.py:107-126`, `pipeline_mode_for_slug` `:129-134`; read at `services/word_ingestion_run.py:142`, `services/word_ingestion_confirm.py:139`, `services/word_backfill.py:29-31`, `routers/word_ingestion.py:822` | `f848687` | C/B for newly configured categories |
| E2 | Step-2 inventory gate requires **all 9** hardcoded light categories closed for a pair (duplicates E1's slug list) | `services/closed_class_inventories.py:168-178`, `:466`, `:478-493` (`inventory_gate`) | `b408de2` | B (article-less languages can never pass) |
| E3 | `word_categories` is a fixed global set of 14 slugs incl. Spanish-shaped `composite`; `models/language.py:16` `code` has no unique constraint | `models/word_categories.py:9-14`, `models/language.py:12-17`; seeded `5d87850` | `5d87850` | C/B (new category needs a seed migration + code paths that assume the slug set) |

### 2F. Spanish-only calibration/test data (not runtime — thresholds inherit it)

| # | What | Where |
|---|---|---|
| F1 | Golden set (356 cases, es→en only) and generators: patterns `regular_ar`, `stem_eie`, gender tables, `el/la` examples | `data/decision_golden_set.json`, `scripts/generate_decision_golden_set.py:56-125,142-148`, `scripts/decision_golden_eval.py:30-34`, `scripts/decision_spike.py` |
| F2 | Pattern experiments hardcoding Spanish words/rules | `scripts/word_pipeline_pattern_test.py:49-65`, `scripts/word_suitability_pattern_experiment.py:38-71` |

`CONFIDENT_AT`/suitability bands were only validated on es→en. Not a code defect;
mentioned so nobody assumes calibration transfers to a new pair.

### Already language-agnostic (do not touch)

- `services/word_lookup.py` — scoped by `language_id`, NFC/casefold/accent-fold are Unicode-generic.
- `services/word_classification.py` — category questions built from DB `WordCategory` rows; language names from DB (`:91-94`).
- `services/word_suitability.py` candidate building — categories/rules/blueprints filtered by DB ids; only the *subtype* filter (§2B.2) is Spanish-shaped.
- `services/sentence_generation.py`, `services/stub_processing.py`, `services/word_backfill.py` (except E1 read), `services/paradigm_table_ensure.py` — generic; they consume blueprint/DB data.
- DB content itself (es rules/blueprints/lessons) — data, out of scope.

---

## 3. Fix design

### 3.1 New table: `language_ingestion_profiles`

One row per **target** language. Alembic migration (app schema — per `AGENTS.md`,
Alembic for application tables; do **not** use a Supabase migration). Model in
`models/language_ingestion_profiles.py`, registered in `alembic/env.py` and
`tests/conftest.py` (same as every other model).

Use **JSONB columns, not Postgres `ARRAY`** — the test suite runs on SQLite
(`tests/conftest.py` already shims JSONB→JSON); arrays would break it.

| Column | Type | Replaces (§2) | Notes |
|---|---|---|---|
| `id` | UUID PK | — | `uuid.uuid4()` default, per codebase convention |
| `language_id` | FK `languages.id`, **unique**, NOT NULL | keying | Key by FK id, **not** by `languages.code` (not unique today, §2E.3) |
| `seed_inventories` | JSONB `{category_slug: [word, …]}` | A1 | All values stored casefolded (lookup code already casefolds). Disjoint-across-categories invariant (one filing per word) is enforced by admin UI validation, mirroring today's seed lists — see §3.3 alternative |
| `auxiliary_words` | JSONB list of strings | A2 | Compared casefolded |
| `person_aliases` | JSONB `{canonical: [alias, …]}` | A3 | `person_key()` canonicalizes each segment via this map; canonical itself always maps to itself |
| `reflexive_pronoun_by_person` | JSONB `{person_key: pronoun}` | A4, C3 (derivation side) | Derive the flat pronoun set from this map; avoid storing duplicate representations |
| `reflexive_lemma_suffixes` | JSONB list of strings | A4/D5 | Language-specific lemma suffixes removed only when an explicitly modeled component is represented separately |
| `pattern_guidance` | JSONB `{category_slug: "prompt text"}` | B1 | Replaces `_CATEGORY_GUIDANCE`; missing category → generic guidance string already in code (`word_pattern.py:95`) |
| `word_subtypes` | JSONB `{category_slug: [tags…]}` | B2 | Allowed-tag vocabulary per language/category; see §4 Phase 2 for the `Literal` change |
| `lemma_form_note` | TEXT, nullable | B3 | Extra sentence for the lemmatizer prompt, e.g. es: *"an inflected noun/adjective returns the singular masculine/base form; a contractible form returns its base form"* |
| `light_categories` | JSONB list of slugs | E2 | Categories the step-2 gate requires for this language; absent profile must not inherit the Spanish list. Define an explicit generic no-profile gate behavior. |
| `created_at` / `updated_at` | TIMESTAMP | — | Follow `models/word_tasks.py` conventions if present |

**Loader:** one function, e.g. `services/language_profiles.py::get_profile(db, language_id) -> LanguageIngestionProfile`,
returning a validated typed object with generic defaults for missing optional values.
Resolve it once at a service/graph boundary and pass it down; avoid repeated DB
queries in helpers. Do not use a module-level cache (tests build fresh SQLite DBs).
Pair-scoped checks must use the pair's native/support language from pair context,
not this target-language profile. Call sites should receive the already-resolved
profile where practical.

**Fallback contract:** an absent profile provides no seed words, aliases,
reflexive forms, or language-specific prompt guidance. Keep the global category-mode
map as category policy unless a concrete language-specific need is demonstrated;
the closed-class completion gate must not inherit the Spanish category list.

**Seeding:** the Alembic migration seeds the bundled Spanish profile if exactly one
`languages.code='es'` row already exists. This repo also migrates empty databases
before inserting language rows, so migration intentionally skips seeding when there
is no Spanish row; `scripts/seed_language_profiles.py` is the idempotent post-migration
path invoked by `scripts/migrate.sh`. Multiple `es` rows fail clearly. Seed content
is snapshotted in `data/language-ingestion-profile-es.json`; runtime code reads
settings only from the DB profile.

### 3.2 Admin UI

Add a minimal "Language profiles" JSON editor to the existing Word Ingestion admin page
(`templates/menu-sections/_word_ingestion_content.html`, JS in
`static/js/word-ingestion.js`; bump the `?v=` cache-bust on any JS/CSS change —
see companion plan A.6 lesson):

- **Target-language selector** (from existing `/api/language-pairs` / languages list).
- JSON object editor for the profile's validated fields: inventories, auxiliary
  words, aliases, reflexive settings, pattern guidance, subtype tags, and gate categories.
- Pipeline-mode mapping remains global category policy; it is deliberately not
  duplicated into language profiles.
- Save = upsert the profile row; validate server-side (not only in the browser): JSON shapes, category slugs exist,
  seed words disjoint across categories (warn, don't silently drop), subtype tags
  match `^[a-z0-9_]+$`.

Endpoints: `GET/PUT /api/admin/word-ingestion/language-profiles/{language_id}`
in `routers/word_ingestion.py`, admin-gated like the rest of that router.

### 3.3 Alternative considered for seeds (decide at kickoff)

`closed_class_inventory_items` already stores admin-approved per-pair inventory
words in the DB. The seed table would duplicate that. Two options:

- **(chosen) Seed table is the source for collection gating + stub filing**, because
  stub filing (`sentence_persistence.py`) needs language-only (not pair) lookup and
  must work before any inventory is collected for a pair.
- (alternative) Derive seeds from approved/imported inventory items of that language
  across all pairs; no new column. Rejected: couples stub filing to inventory
  workflow state; a language with no pair yet has no seeds.

If the alternative is preferred, drop `seed_inventories` from §3.1 and implement the
derivation in the loader. Everything else is unchanged.

---

## 4. Implementation phases

Do these in order; each phase is independently shippable and must keep the es→en
test suite green (see §5). Suggested commit granularity: one commit per phase.

### Phase 1 — Profile table + data-list migration (§2A, §2E.2) ✅ mechanical

1. Alembic migration creating `language_ingestion_profiles` (§3.1); model +
   registration in `alembic/env.py`, `tests/conftest.py`.
2. `services/language_profiles.py::get_profile(db, language_id)` with generic defaults.
3. Snapshot the `es` settings in the profile JSON; seed conditionally in the
   migration and run the idempotent post-migration seed script for languages created
   later.
4. Rewire call sites, deleting constants:
   - A1: `closed_class_inventories.py` (drop `SEED_INVENTORIES`, read profile;
     `seed_words` lookup at `:336` becomes profile-driven), `sentence_persistence.py:36-54`.
   - A2: `word_paradigm_ensure.py:359` → profile `auxiliary_words` (thread language
     via `word.language_id`); update `exercise_writer.py:683` call site accordingly.
    - A3: `person_key()` gains a profile/aliases argument; internal callers pass
      the word's language profile. Normalize comma-delimited row qualifiers
      generically rather than keeping Spanish `", no"` as a language setting.
   - A4: `exercise_templates.py:236` → profile `reflexive_pronouns`; derivation
     functions there receive `db`+language (check each call site).
    - E2: `inventory_gate()` uses profile `light_categories` for the pair's target
      language. Drop the duplicated `LIGHT_CATEGORY_SLUGS`; a missing profile must
      not silently restore the Spanish list. The no-profile gate has no required
      closed-class categories, while approved-but-unimported items still block it.
5. Admin UI + endpoints (§3.2) — can be Phase 1b if the phase gets large.

### Phase 2 — Prompt guidance + subtype vocabulary (§2B)

1. B1: `word_pattern.py` reads `pattern_guidance` from profile (extractor factory
   already receives language name/code at `:76-90`; add `db`/`language_id`).
   Keep the generic fallback string. Update `WordPatternResult` field descriptions
   (`:24-39`) to not enumerate Spanish examples — point at the profile instead.
2. B3: lemmatizer prompt (`word_lemmatization.py:38-42`) becomes generic
   ("return its dictionary-form lemma") + profile `lemma_form_note` when present.
3. B2: change `WordSubtype` from `Literal[...]` to `str` with pattern
    `^[a-z0-9_]+$` in `graphs/exercise_template_models.py:29-48`; validate against
    the selected rule's profile `word_subtypes` when that vocabulary is configured;
    otherwise accept any well-formed slug. The exercise-template subtype picker
    reads the selected rule's profile instead of a Spanish-only JS list. Existing
    es tags remain valid through the seeded profile.
   The two one-off scripts (`apply_/suggest_blueprint_subtypes.py`) are **not**
    runtime code: leave them, but note in their docstrings they are es-specific
    one-offs (do not rerun for other languages).
4. B4: remove Spanish morphology examples and fixed language assumptions from the
   planning/blueprint prompts; the prompt directs generation to the supplied rule,
   target-language profile, and accepted blueprint structure.

### Phase 3 — Validator layer (§2C)

Pure Pydantic validators in `graphs/exercise_template_models.py` have no session
and no language. Options, in increasing invasiveness:

1. Reduce Pydantic validation to structure: a multiword value must be decomposed
   into ordered one-word parts that join exactly to the full value. Drop person
   vocabulary, reflexive suffix/person agreement, English token, and Spanish article
   assumptions from this context-free layer. A separate service validation on
   blueprint save checks explicit dependent-token parts against the target profile's
   person map and lemma suffixes. Derivation also uses profile tokens/suffixes when
   building explicit parts. The answer-copy validator is language-neutral: the
   complete answer may not appear as a whole visible word segment.
2. If future rules need linguistic agreement validation, add it as a separate
   language-aware service check with profile context; do not reintroduce it into
   context-free Pydantic validators.

Blast radius to check before choosing: blueprint generation graph, template
authoring endpoints, and every test in `tests/graphs/test_exercise_template_models.py`
that asserts the Spanish reflexive/person errors. Update those tests to the
structural rules; do not keep Spanish accept/reject cases as generic tests.

### Phase 4 — Rule-name parsing removal (§2D)

1. Before removal, generate a report for every rule matching D1/D4 patterns: whether
   its blueprint provides parts/templates, whether it has stored forms, and the
   expected post-removal pipeline outcome. Use this as a regression gate.
2. Delete D1 regex supplement, D2 synthetic template, D3 tense-by-name mapping,
   and D4 name-based negative-command/subjunctive resolution. Auxiliary component
   parts may carry an explicit `sourceRuleId`; without it, the construction remains
   partial for review. Rely on blueprint parts
   (`multiword_part_templates`, `blueprint_part_specs_by_row`); unresolved
   constructions → existing `partial` + `word_tasks` path, never silent invention
   (same philosophy as the forms contract in `closed_class_inventories.py:571-575`).
3. D5: use the blueprint's declared part order/roles for attached components; do
   not infer placement from suffixes or rule names. Keep reading the existing
   `stem_word`/`clitic_by_label` task-detail shape for backward compatibility, but
   do not require decomposition for whole-token or non-composite forms.

### Phase 5 — Calibration data (optional, last)

Per-language golden-set packs (same JSON schema as
`data/decision_golden_set.json`) before trusting thresholds on a new pair.
No code change; document per-pair `CONFIDENT_AT` validation in the companion plan.

---

## 5. Acceptance criteria / verification

Per phase, before committing:

1. `uv run pytest` — full suite green. The implementation run passed 1,049 tests;
   eight live-Postgres gated tests were skipped because Supabase was not running.
2. Spanish-profile service/route tests verify seed collection, aliases, auxiliary
   recognition, reflexive derivation, profile-backed prompt guidance, and subtype tags.
   This covers deterministic fixtures; it does not claim byte-identical output from
   real generative models.
3. Generic-fallback tests verify an absent profile has no seed words, aliases,
   reflexive forms, subtype tags, or Spanish morphology prompt guidance. The closed-
   class gate has no required categories for that language rather than using Spanish.
4. Rule-name parsing paths for compound/negative constructions are gone. A component
   without explicit `sourceRuleId` metadata stays partial/blocked for review.
   The read-only `scripts/audit_spanish_construction_blueprints.py` was run against
   the configured dev DB: 12 legacy-name-matching rules were found and all 12 need
   admin blueprint review/explicit part metadata. No DB content was changed.
5. The migration and seed script are wired into the workflow; the live disposable-
   Postgres upgrade/downgrade cycle remains to be run with
   `ALEMBIC_LIVE_CHECK=1 uv run pytest tests/test_alembic_migrations.py`.
6. **Dev DB is not in git:** profile data comes from the migration when possible or
   the idempotent `scripts/seed_language_profiles.py` after language rows exist; no
   manual DB edit is required.

Explicit non-goals: changing es→en content data; adding a second language's
content; recalibrating decision thresholds (Phase 5); changing LangSmith opt-in
behavior (`959e3ba` — do not re-add forced tracing).

---

## 6. Implementation notes and residual limitations

1. Seed inventories are profile-owned; deriving them from inventory workflow state
   remains rejected because stub filing must work before pair inventory collection.
2. `person_key` receives a resolved profile explicitly. The per-session cache avoids
   repeated DB reads and profile writes invalidate it.
3. Previously stored decomposition JSON remains readable. New component placement
   comes from declared roles/order; whole-token forms are not split by suffix tests.
   The audited es compound/negative blueprints do not yet carry enough part metadata
   for automatic assembly, so those rules intentionally remain blocked until an admin
   authors explicit parts/sourceRuleId values.
4. The v1 admin UI edits profile JSON directly with server-side validation rather
   than building a rich form. Unknown categories and pipeline modes remain governed
   by global category policy, intentionally unchanged.
5. Pair-specific support-language checks are not inferred from a target-language
   profile; context-free validation now enforces only structural invariants.

---

## 7. Commit history referenced

```
da84b3a 2026-12-22  rule-scoped exercise template authoring (pre-pipeline; §2A.4, §2C)
13e890c 2026-12-24  decision model chain + golden set (Phase 1; §2F)
5d87850 2026-12-24  sense_hint + composite/proper_noun/particle seeds (§2E.3)
f848687 2026-12-24  Phase 2 foundations — pipeline_mode dict (§2E.1)
488a129 2026-12-24  paradigm-table ensure + initial ingestion UI (pipeline entry point)
6ed3b50 2026-12-24  classify + suitability backend (§2B.3 call site)
2824b79 2026-12-24  single-word ingestion form + confirmation persistence (ingestion path)
761ac1d 2026-12-24  proper_noun pipeline mode change (§2E.1)
a90de9b 2026-12-24  suitability batching + pattern-match criterion (calibration context)
 b408de2 2026-12-24  closed-class inventories + SEED_INVENTORIES (§2A.1, §2E.2)
8937e12 2026-12-25  word-pattern stage + blueprint subtypes (§2B.1, §2B.2)
 0e860db 2026-12-25  Phase 3 — paradigm ensure + exercise writer (§2A.2, §2D)
bd568e7 2026-12-25  persist per-candidate suitability choices (confirmation path)
cb3ca05 2026-12-26  Phase 4 — sentence kinds, mixed parts (§2A.3, §2C.4, §2D.5)
f1fa979 2026-12-26  Phase 4 gaps — light stubs from seeds (§2A.1 second consumer)
8973082 2026-12-26  Phase 5 backfill report (reads pipeline_mode, §2E.1)
9fe5107 2026-12-26  HEAD at audit time
```
