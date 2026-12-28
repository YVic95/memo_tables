# Evaluation — verb session 2026-12-28 (`tener`, rank 19)

Session log: `2026-12-28-verb-session.md`. Sample re-check (§8.1): `tener`,
`abrir`, `correr` all assess as translation present, assignments > 0,
forms > 0, `missing=[]`, open task `partial` — tener matches the two
known-good processed verbs exactly. One exercise per word inspected;
tener's E→IE present-tense `sentenceTransformation` verified manually:
all six person forms correct, sentences grammatical, targets verbatim.

## Timing (script wall time, excluding agent authoring between steps)

| Step | Time | Notes |
|---|---|---|
| A lookup+classify+suitability | 121.3s | classify ~1s; suitability ~118s over 215 candidates (remote decider, batches of ≤20/rule) |
| B pattern | ~0s | agent-supplied, instant |
| C confirm | 1.2s | deterministic |
| D paradigms | 1.7s + 1.4s retry | agent dict generator; production generative path would be ~35 LLM calls |
| E exercises | 25.1s | incl. decider stub-classification for 14 new sentence tokens; 101 sentences, 235 cells; production path would be 1 generative call per sentence |
| F approve+verify | 0.7s | |

Decider cost is dominated by Step A suitability. Everything else is
fast when the generative side is local.

## Findings

### 1. instruction — Step D report is not persisted by the service
- Evidence: `ensure_word_paradigms` (`services/word_paradigm_ensure.py:1374`)
  returns the report but writes nothing to the task; the router persists
  it (`routers/word_ingestion.py:654-656`, `:736-741`). Following §3
  literally left `word_paradigms_generated` False.
- Fix applied: instruction §3 Step D now tells the agent to store
  `details["paradigm_ensure"]` on the latest task (mirroring the router).
  In this session the report was persisted the same way.
- Blast radius: docs only.

### 2. instruction — standalone scripts need full model registration
- Evidence: first Step E run crashed with `NoReferencedTableError`
  (`exercises.scenario_step_id` → `video_scenario_steps` not imported);
  a later task-details write hit the same for `word_categories`.
  `tests/conftest.py` shows the canonical all-models import list.
- Fix applied: instruction §2.3 now requires registering all models
  (conftest-style) before flushing in standalone scripts.
- Blast radius: docs only.

### 3. code — multiword aux parts lack `sourceRuleId` in blueprint parts (PROPOSED — needs owner review)
- Evidence: 21 of 97 chosen triples errored in Step E:
  `auxiliary part 'haber'/'estar' in rule ... needs an explicit
  sourceRuleId` (all haber+participle rules and present-progressive).
  `_find_aux_rule` (`services/word_paradigm_ensure.py:441-457`)
  deliberately returns None without explicit `sourceRuleId` metadata,
  even though `haber` already has 42 stored forms in the DB.
  Prerequisites in the Step D report likewise show
  `"status": "missing_rule"` for every haber/estar aux.
- Proposed fix: backfill `sourceRuleId` on auxiliary parts in the
  affected `GrammarRuleExerciseTemplate` blueprints (data fix), or
  owner-decided fallback resolution. Not applied: template-data change
  beyond a docs/profile/instruction edit.
- Blast radius: every full-class verb using haber/estar compounds;
  ~22% of tener's accepted triples unwritable.

### 4. code — negative-command assembly blocked on role-None parts (PROPOSED — needs owner review)
- Evidence: `Negative tú and vosotros commands` blueprints 2 and 3
  errored: `unsupported part role None ... assembly is blocked for
  this rule`. The multiword detector classifies the rule as multiword
  (tokenized plain values), but the assembler rejects parts whose
  `role` is None.
- Proposed fix: give those blueprint parts explicit roles (e.g.
  `literal` for `no`) in template data, or teach the assembler role-None
  tokenized parts. Not applied (needs owner review + tests).
- Blast radius: table/sentenceTransformation exercises for negative
  tú/vosotros commands for all verbs.

### 5. instruction — Step E generative volume is per-cell, not per-word
- Evidence: 74 exercises required 101 generated sentences (235 cells);
  the instruction describes the sentence generator without noting the
  fan-out. A template-pool generator (authored once per paradigm
  group) absorbed this; a naive one-sentence-per-call agent workflow
  would need ~100 sequential generations.
- Proposed fix: note the fan-out in §3 Step E (already partially
  implied); no change applied beyond this evaluation — flagged for
  owner if a rewrite of §3E is wanted.
- Blast radius: planning/time estimates for future sessions.

## Agent errors (not project findings)
- First Step D pass returned `""` for both rows of
  `Affirmative usted and ustedes commands` (generator dispatch bug:
  treated as tú-affirmative). Caught by report verification, fixed,
  regenerated within the one-retry allowance. 2 forms stored on retry.
- First Step E run crashed on missing model registration (finding 2);
  rerun idempotent, no partial writes survived.

## Addendum — owner-approved fixes applied (same day)

Findings 3 and 4 were fixed after owner review, with reproducing test
coverage and the full suite green (`uv run pytest -q`: 1061 passed,
8 skipped):

- **Data**: `scripts/backfill_compound_blueprint_parts.py` (one-off,
  dry-run reviewed, then applied): 312 changes — `sourceRuleId` resolved
  by unique stored-form match on multi-part slots (haber/estar aux parts
  included), and explicit `[literal, verb]` parts for the 12
  negative-command table cells. Rerun is idempotent (0 planned).
- **Code**: `services/exercise_writer.py` — a verb/form part with an
  explicit `sourceRuleId` whose base word is a blueprint example lexeme
  (not a profile auxiliary, not the target) now resolves the target
  word's own form under that rule; auxiliary parts unchanged.
  `services/word_paradigm_ensure.py` — prerequisites treat such parts
  as the target's own (ensure its forms under the source rule) and no
  longer treat example lexemes as auxiliaries.
- **Test**: `test_write_negative_command_resolves_example_lexeme_part_to_target_word`.
- **Verified live**: tener Step E rerun — 97 triples, **0 errors**
  (was 23), 104 exercises total now approved (was 74). §9 grep over
  production `.py` diffs: clean (hits only in tests, which are exempt).

## Not done / parked
- Originally 23 triples parked (findings 3–4); resolved by the fixes
  above — rerun shows 0 errors, 104 exercises approved. Word is
  pieces-complete (translation, 36 assignments, 101 forms); task
  remains `partial` exactly like `abrir`/`correr`.
- No commits made (§8.5). No production code changed (§9 clean).
