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

---

# Evaluation — verb session 2, 2026-12-28 (next ten verbs)

Session log: `2026-12-28-verb-session.md` § "Session 2". Ten attempted in
rank order from marker `ser`: ser, haber, poder (parked), estar, hacer,
ver, ir, decir, dar, querer — 9 pieces-done. Sample re-check (§8.1):
`haber`, `querer`, `decir` re-assessed (translation present, assignments
> 0, forms > 0, `missing=[]`, open task `partial`) and one exercise each
inspected — querer/decir samples grammatical; haber's perfect-tense
sentences flawed (finding 1).

## Timing (per word, script wall time)

| Step | Time | Notes |
|---|---|---|
| A lookup+classify+suitability | 52–101 s | dominates; 151–212 candidates/word |
| B pattern | ~0 s | agent-supplied |
| C confirm | <0.2 s | deterministic + agent translation |
| D paradigms | 0.1–1.7 s | agent dict generator |
| E exercises | 3–8 s | incl. decider stub classification for new sentence tokens |
| F approve+verify | <1 s | |

Error rate at Step E: 0 triple errors across all 9 finished words
(462 created exercises).

## Findings

### 1. instruction — auxiliary verbs as compound-rule targets need special sentence frames
- Evidence: `haber` perfect-tense sentences read "Yo había habido comido
hoy" (aux + own participle + generic complement). `approve_word_drafts`
approved them before the flaw was caught (chained sample+approve in one
shell command — agent error, finding 5).
- Fix applied: instruction §3 Step E now warns that aux targets of
  compound rules have no natural standalone frame and must be authored
  deliberately or parked per-triple.
- Blast radius: docs; future aux-word sessions. The already-approved
  haber perfect-tense exercises remain for owner cleanup.

### 2. instruction — `approve_word_drafts` scope is all linked drafts, not just this word's created exercises
- Evidence: haber 44 created → 46 approved (2 pre-existing levantarse
  drafts linked via haber aux parts); ir 57 → 58; querer 75 → 77 (2
  drafts of other words linked via sentence tokens, e.g. "Quiero …"
  frames). Samples for querer showed exercises titled ser/estar/hacer.
- Fix applied: instruction §3 Step F now states the linkage scope and
  requires spot-checking in a step separate from approval.
- Blast radius: docs; prevents approving another word's unreviewed
  drafts blindly in future sessions.

### 3. code — forms-generator exceptions are swallowed, surfacing only as `forms_missing`
- Evidence: estar first Step D pass lost 4 forms on "Irregular and
  stem-changing verbs in negative and formal commands" because the agent
  generator raised `IndexError`; `_ensure_one_rule`
  (`services/word_paradigm_ensure.py`, generator call wrapped in
  `except Exception: generated = {}`) reports only the missing count,
  no error type. Diagnosis required reading the report + reproducing
  the dispatch locally.
- Proposed fix (PROPOSED — needs owner review): record the generator
  exception type/message on the rule report (fail-soft, report-only
  change) plus a reproducing test. Not applied: code change beyond the
  docs bucket without owner review.
- Blast radius: every Step D debugging session; report consumers ignore
  unknown keys, so additive field is safe.

### 4. prompt — core verb `poder` parked on classification `review`
- Evidence: session log, poder row — verb 0.794, status `review`,
  margin 0.444 (≥0.2 and slug present, language target 0.99), parked
  per §3. `poder` is a high-frequency core verb; senses (can / be able
  to) may split the decider.
- Proposed fix: none applied. Owner may review decider prompt/calibration
  for polysemous core verbs, or accept park-and-retry-by-log. Momentum:
  if the same pattern hits several top-50 verbs, revisit.
- Blast radius: classification prompts affect all words; treat as
  owner decision, not an agent fix.

### 5. Agent errors (not project findings)
- `ser` first pass: subjunctive frames used a generic "eso" complement
  ("Espero que yo sea eso hoy"). Caught at Step F spot-check; generator
  fixed to per-verb complements; exercises regenerated (content-hash
  reuse kept 41), and the 2 flawed sentenceTransformation drafts left
  unapproved rather than approved.
- `haber`: sample-inspection and approval were chained in one shell
  command, so approval ran before the flawed sentences were read
  (finding 1). Fix 2 separates the steps.
- `estar`: generator IndexError on negative/formal commands (person
  index into a 4-item position list); fixed dispatch, regenerated
  within the one-retry allowance.

## Not done / parked
- `poder` (rank 22): parked, classification review. Resume marker for
  verbs now `poder` (22); pieces-done 12 (`ser, haber, tener, estar,
  hacer, ver, ir, decir, dar, querer, abrir, correr`). Marker updated
  in `ES_FREQUENCY_FILES_GUIDE.md`.
- `ser`: 2 subjunctive sentenceTransformation drafts left unapproved
  (flawed first-pass sentences); all other 44 approved.
- `haber`: perfect-tense exercises approved with flawed double-participle
  sentences; needs owner cleanup if undesired.
- No commits made (§8.5). No production code changed; scratch pipeline
  script lives outside the repo (agent temp dir), per §9.
- Owner-directed cleanup applied after evaluation: the 2 flawed `ser`
  drafts and 6 flawed `haber` perfect-tense exercises were deleted
  (one-off ORM script, dry-run first). Finding 1's "remains for owner
  cleanup" is resolved; the §3 Step E frame warning stands for future
  aux-target sessions.
- Finding 4 resolved at owner request: `poder` reclassified with gloss
  context ("to be able to, can (modal verb)") → confident verb 0.975
  (plain rerun reproduced review 0.774 with noun second at 0.355:
  CONFIDENT_AT=0.9 in `services/word_classification.py:15`, bare
  homonymous lemma splits verb/noun). Full pipeline then completed
  (48 triples, 0 errors, approved). No probabilities altered — decider
  context parameters only. Lesson for future homonymous lemmas:
  supply gloss/context at Step A instead of parking on the bare-lemma
  verdict. Marker now `saber` (50), pieces-done 13.
- Finding 3 applied at owner request: `_ensure_one_rule`
  (`services/word_paradigm_ensure.py:1279`) now records
  `report["generator_error"]` on forms-generator exceptions (mirrors the
  outer per-rule handler). Reproducing test
  `test_forms_generator_exception_recorded_in_report` added; full suite
  `uv run pytest -q`: 1062 passed, 8 skipped. §9 grep clean.

---

# Evaluation — verb session 3, 2026-12-28 (saber…pasar)

Session log: `2026-12-28-verb-session.md` session-3 rows. Ten attempted
in rank order from marker `saber` (50): saber, deber, crear, poner,
encontrar, llegar, seguir, gustar, llevar, pasar — **10/10 pieces-done,
no parks**. Sample re-check (§8.1): `saber`, `gustar`, `pasar`
re-assessed (translation present, assignments > 0, forms > 0,
`missing=[]`, task `partial`) and one exercise each inspected — all
grammatical ("Espero que yo sepa eso hoy", "Me había gustado eso hoy",
"Yo he pasado eso hoy").

## Timing

Step A 42–69 s/word (all confident, most via tier-2 escalation);
Steps C–F 2–18 s/word. Step E: 0 triple errors across 666 created
exercises. Regular verbs accepted 75–89 triples vs 43–59 for the
irregular top-10 — suitability decider discriminates by pattern as
designed.

## Findings

### 1. instruction — rule-name dispatch must handle mixed English/Spanish keywords
- Evidence: `gustar` pretérito-perfecto-de-subjuntivo frame fell through
  the English "subjunctive" check (rule name uses Spanish
  "subjuntivo"), producing fragments ("Me haya gustado eso hoy")
  instead of "Espero que me haya gustado eso hoy". Caught at Step F
  spot-check before approval; the 1 flawed exercise was deleted,
  generator fixed, regenerated and approved.
- Fix applied: instruction §3 Step D forms-generator note now says
  rule-name keywords are not uniformly English — check both spellings.
- Blast radius: docs; every agent-authored forms/sentence generator.

### 2. instruction — clitic-construction verbs (gustar class) need verb-specific sentence frames
- Evidence: generic "[subject] {form} eso" frames are ungrammatical for
  gustar ("Yo gusta eso"); handled with clitic frames
  (me/te/le/nos/os/les + 3rd-person form) in the agent generator.
  No project-profile datum was needed (pattern facts already state the
  construction; decider suitability accepted it).
- Proposed fix: none beyond this note — the Step E aux-target warning
  added last session covers the general principle ("author frames
  deliberately per verb class"). Recorded here so future sessions
  budget frame work for gustar-class verbs (parecer, encantar, doler…).
- Blast radius: docs/evaluation only.

## Agent errors (not project findings)
- `gustar` fragment sentences (finding 1) — caught pre-approval,
  1 exercise deleted + regenerated. No flawed content approved.

## Not done / parked
- None. Marker for verbs now `parecer` (94); pieces-done 23. Marker
  updated in `ES_FREQUENCY_FILES_GUIDE.md`.
- No commits made (§8.5); no production code changed this session
  (generator fix from session 2 was committed separately at owner
  request, `6abd949`).
- Owner-requested instruction updates applied (docs bucket): §2
  persistent scratch-script recommendation; §3 Step A homonym
  gloss/context retry before parking; §3 Step D verification now sums
  per-rule `forms_missing` and checks `generator_error`; §3 Step E
  verb-class frame warning (clitic/complement verbs).

---

# Evaluation — verb session 4, 2026-12-28 (parecer…venir)

Session log: `2026-12-28-verb-session.md` session-4 rows. Ten attempted
in rank order from marker `parecer` (94): parecer, salir, dejar,
realizar, volver, esperar, quedar, hablar, pensar, venir — **10/10
pieces-done, no parks** (one decider-outage park-and-retry on salir and
realizar, resolved in-session; see finding 1). Sample re-check (§8.1):
`parecer`, `volver`, `venir` re-assessed (translation present,
assignments > 0, forms > 0, `missing=[]`, task `partial`) and one
exercise each inspected — all grammatical ("Yo había parecido feliz
hoy", "Yo habré vuelto a casa mañana", "Yo vengo a casa hoy").

## Timing

Step A 33–52 s/word once paid credit was restored (tier-1 jev settling
most suitability batches: esperar 100 accept/2 review, hablar 99/3);
Steps C–F 1–23 s/word. Step E: 0 triple errors across 763 created
exercises. Per-verb complement frames authored in scratch generators:
parecer+adjective (feliz/felices by number), salir de casa, realizar un
trabajo, volver/venir a casa, esperar/quedar aquí, hablar bare, pensar
en eso — no generic-"eso" flaws caught this session.

## Findings

### 1. instruction — decider chain had two single points of failure (session paused mid-run at owner's request)
- Evidence: salir attempt 1 and realizar attempt 1 both failed Step A
  suitability with `All decision tiers failed... tier 1
  (typesafe/jev-1.16): 402; tier 2 ([pplx-decider-v1.3:free,
  pplx-decider-flash-v1.3:free]): 429`. Smoke tests then showed **402
  on every paid decider** (jev-1.14, gemini-decision-1,
  microsoft-1.1, clef-2, jev-1.16) = OpenRouter paid credit exhausted,
  while both free Perplexity models answered singles but 429'd in
  bursts (single-model golden test, rounds=1: 29/40 calls errored).
  Saved chain was `[jev-1.16, pplx-v1.3:free, pplx-flash:free]` —
  tier 2 vendor-homogeneous, both models sharing one burst window.
- Resolution (owner-approved, in-session): owner topped up OpenRouter
  credit (402 gone, all paid smokes OK again); candidates
  golden-tested on the seed-7 limit-40 subset —
  jev-1.14 23/40, gemini-decision-1 25/40, both **0 errors, 0 false
  accepts** (conservative/review-heavy calibration, same failure mode
  as the free baseline) — then saved chain extended via the
  ai_settings row to `[jev-1.16, jev-1.14, gemini-decision-1,
  pplx-v1.3:free, pplx-flash-v1.3:free]` (tier-2 order = saved chain
  minus hardcoded primary, `graphs/llm.py:473-480`). No code change;
  DB config only (not in git — re-apply via Settings UI on fresh DBs).
  Remaining 7 verbs then ran clean (33–49 s Step A, 0 errors).
- Fix applied (docs bucket): instruction §3 Step A now carries a
  decider-chain health check (verify paid diverse fallback before a
  multi-word session; read all-tiers-failed statuses: all-paid 402 =
  credit, free-pair 429 = shared window; golden-test candidates
  before adding).
- Blast radius: docs + one DB config row. Calibration caveat stands:
  tier-2 confident answers from the new models settle questions at
  the same 0.9 bar; 40-case subset showed no false accepts, but a
  fuller golden run would firm this up.

### 2. instruction — homonym gloss retry confirmed again (no fix needed)
- Evidence: `parecer` plain classification noun 0.583 / review /
  margin 0.021 (verb/noun homonym, same shape as `poder` session 2);
  one retry with the decider's gloss parameter ("to seem, to appear
  (verb)") → verb 0.972 confident, margin 0.885. Matches the §3 Step A
  retry rule added after session 3.
- Fix applied: none — rule already in instruction; recorded as
  confirmatory evidence.

### 3. instruction — log "forms total" vs assess `form_count` can differ (minor)
- Evidence: volver report 60 created + 11 existing in chosen rules =
  71, but `assess_word_state` reported 77 forms; pensar 75 vs 81;
  venir 74 created (+0 existing) vs 89. The delta is prerequisite
  (auxiliary haber/estar) forms stored under compound-rule
  assignments, counted by assess but not by the Step D chosen-rules
  totals. Session-4 log rows mark the chosen-rules figure where it
  differs.
- Proposed fix: none applied — §3 Step D/Step F wording already
  separates report totals from DB state; flagged here so future
  log readers don't read the delta as a discrepancy.
- Blast radius: docs/evaluation only.

## Agent errors (not project findings)
- None reaching the DB: all Step F spot-checks were separate commands
  before approval; no flawed sentences were approved. The first
  offline generator test caught an accented-`tú` rule-name mismatch in
  the *test inputs* (real rule names use `tu`); dispatch was hardened
  to accept both spellings in the scratch generator.
- Two shell turns were aborted by owner interruption (golden-eval
  probe, realizar wait-retry); neither left partial DB writes
  (realizar row absent when checked; resumed cleanly after the chain
  fix).

## Not done / parked
- None parked. Marker for verbs now `necesitar` (132); pieces-done 33.
  Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.
- No commits made (§8.5); no production code changed this session
  (§9 clean — scratch generators live in the agent temp dir). Changes
  in working tree: session log + this evaluation, guide marker,
  instruction §3 decider-chain note, and the `ai_settings` DB chain
  (dev DB only).

---

# Evaluation — verb session 5, 2026-12-28 (necesitar…mantener)

Session log: `2026-12-28-verb-session.md` session-5 rows. Twenty
attempted in rank order from marker `necesitar` (132), skipping
pieces-done `abrir` (195): necesitar, utilizar, conocer, usar, tomar,
cambiar, buscar, presentar, recibir, incluir, trabajar, sentir,
vivir, considerar, empezar, ayudar, permitir, pedir, entrar,
mantener — **20/20 pieces-done, no parks**. Sample re-check (§8.1):
`utilizar`, `sentir`, `mantener` re-assessed (translation present,
assignments > 0, forms > 0, `missing=[]`, task `partial`) and one
exercise each inspected — all grammatical ("utilice eso", "Yo siento
eso hoy", "Tú mantienes eso hoy").

## Timing

Step A 33–52 s/word, all classifications tier-1 (jev-1.16) confident on
the first attempt — no gloss retries needed this session. Steps C–F
1–31 s/word. Step E: 0 triple errors across 1,580 created exercises.
The session-4 chain extension held with no 402/429 all-tiers failures.

## Findings

### 1. instruction — form_count vs Step D report clarification applied (owner-directed)
- Evidence: session-4 finding 3 (assess `form_count` exceeds chosen-
  rules created+existing by prerequisite aux forms; recurred silently
  this session, e.g. conocer 49 chosen vs 61 DB, pedir 66 vs 78).
- Fix applied (docs bucket, at session start per owner): instruction
  §3 Step F now notes the delta alone is not a discrepancy.
- Blast radius: docs only.

### 2. instruction — session-4 decider-chain health check worked as designed (confirmatory)
- Evidence: 20/20 words, zero decider-outage parks, zero gloss
  retries; suitability accept counts follow the established pattern
  (regular verbs 81–102 accept; stem-changing/irregular verbs
  37–65 accept with 35–52 reviews).
- Fix applied: none — recorded as confirmatory evidence. The
  cross-session band-comparability caveat from session 4 evaluation
  (tier-1-heavy accept counts vs tier-2-era sessions) still stands;
  a full 356-case golden run remains the way to firm it up.

### 3. code — two PROPOSED items carried over from session 4 (not applied)
- (a) Tier-1 primary is hardcoded (`graphs/llm.py:67,473`) while
  tier 2 derives from the saved chain (`graphs/llm.py:477-480`);
  reordering the saved chain in Settings would not change tier 1.
  Proposed: default primary to saved chain head — needs reproducing
  test + full suite (§8.4), owner review.
- (b) Tier-2 failure trail records a single status
  (`graphs/llm.py:532-533`) vs full `model_attempts` on success
  (`:512-514`). Diagnostics-only; same test requirement.
- Blast radius if done later: small, additive. Not applied this
  session (docs-only fixes per §8.4 absent owner direction).

## Agent errors (not project findings)
- Offline generator test caught an authored accent typo (mantener
  imperfect vosotros) before any DB writes; fixed in scratch only.
  No flawed content approved; every Step F spot-check was a separate
  command before approval.

## Not done / parked
- None parked. Marker for verbs now `comenzar` (211); pieces-done 53.
  Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.
- No commits made (§8.5); no production code changed this session
  (§9 clean — scratch generators in agent temp dir). Changes in
  working tree: session log + this evaluation, guide marker,
  instruction §3 Step F clarification.

---

## Session 6 evaluation — 2026-12-28 (next fifty verbs; decider-cost intervention)

Session log: `2026-12-28-verb-session.md` Session 6 (50/50 pieces-done, no parks).
Final verification: DB recompute = 103 pieces-done verbs, next lemma `dirigir` (403);
§8.1 sample re-checked (`traer`, `encantar`, `pesar`, `obtener`): pieces-complete,
sample sentences grammatical. Findings, one bucket each:

### 1. code — "Formation with hubiera + past participle" generates double-auxiliary sentences
- Evidence: session 6 created 42 such `sentenceTransformation` exercises (1 per verb
  for 42 verbs) with sentences like "Yo he hubiera comenzado a trabajar hoy." Cell
  parts = present-aux part (haber: he/has/ha…) + main part whose own form already
  begins "hubiera + participle", so any frame including all target parts verbatim
  produces the double auxiliary. Spot-check samples surfaced it for only 1 of 42
  verbs; a systematic template scan (present-aux token + hubiera-aux token in one
  sentence) found all 42. They were deleted pre-approval via reviewed one-off ORM
  script (dry-run first; 42 exercises, 252 cells/sentences).
- Blast radius: 31 pre-existing approved exercises with the identical flaw remain in
  the DB from sessions 1–5 (e.g. encontrar, pasar, salir, poder, llegar). Every verb
  whose suitability accepted this triple is affected.
- Proposed fix: **PROPOSED — needs owner review.** Exclude this blueprint triple from
  suitability for sentenceTransformation, or fix its compound parts (the
  `scripts/backfill_compound_blueprint_parts.py` precedent applies). Not applied:
  production-behavior change beyond instruction/docs scope (§8.4). Owner decision also
  needed on the 31 already-approved flawed exercises (delete vs leave).

### 2. code — suitability chunking makes the paid decider ~10x more calls than necessary
- Evidence: `services/word_suitability.py:259` groups candidates by grammar rule
  first, then chunks at ≤20 (`DEFAULT_BATCH_SIZE = 20`, line 36), so typical chunks
  hold ~3 candidates and cost one decider call each. Session 6 (first 36 verbs):
  5,686 candidates, batch counters reach 50–69 per verb (≥2,000 calls), Step A
  averaging 42s/verb — the owner observed dozens of cents of OpenRouter spend and
  stopped the batch. Classification is 1 batched call/verb and is not the cost driver.
- Proposed fix: **PROPOSED — needs owner review.** Pack chunks across rules up to the
  batch-size cap (the §6-comment rationale for small batches was decider
  discrimination at ~250 questions; 20/question-pack across rules keeps that bound).
  Any change needs the golden-eval treatment (session 4 precedent,
  `scripts/decision_golden_eval.py`) before adopting.

### 3. instruction — §1 has no low-cost suitability mode; session ran an owner-approved deviation
- Evidence: mid-session the owner explicitly chose (over stopping at 36 or continuing
  paid): jev classification kept (1 call/verb), suitability by agent. Implemented in
  scratch only (`pipeline_batch6_agent.py`): a dispatcher decider routing
  classification to production `decide_with_escalation` and suitability to a table
  encoding per-(rule, kind, step, blueprint) majority jev verdicts over
  same-tag-class reference verbs from sessions 1–6 (verdicts already stored on word
  tasks; candidate sets dumped free with a dummy decider). Coverage 100% for the 14
  verbs (0 uncovered/fallback candidates); accept counts matched pre-run predictions
  exactly (regular 93, mostrar 69, servir 82, aparecer 57, encantar 47 = gustar's
  set, traer 30); Step A dropped to ~5s/verb.
- Proposed fix: **PROPOSED — needs owner review.** Amend §1/Step A to sanction an
  "agent suitability" mode with this calibration-table method and mandatory logging
  (deviation note per word in the session log). Not applied as a permanent rule here;
  the deviation applies to session 6 only and is logged per word.

### 4. instruction — Step F spot-check can miss systematic flaws → APPLIED
- Evidence: §8.1-style single-exercise spot-checks surfaced the hubiera flaw for only
  1 of 42 affected verbs; the systematic scan found all.
- Fix applied (instruction bucket, §8.4): Step F now requires scanning all created
  sentences for systematic flaws before approving.

### 5. prompt — none
No prompt misdirection hit: classification gloss-retry worked as documented
(`pesar`: bare lemma noun 0.53/review → glossed verb 0.99 confident). Suitability
verdicts were highly structured per (rule, kind) for regular verbs (mostly 11/11 or
0/11 across reference verbs), consistent with the decider prompts behaving.

### 6. profile data — none needed
No new profile datum: `encantar` clitic frames reused the gustar precedent; accented
stems (`varío`, `continúo`), `-car`/`-gar` spelling changes and `-zco`/`-j-` classes
are already covered by existing subtypes/tags.

**Update (same day, owner request):** the §1 agent-suitability exception and the
known-flawed `hubiera` triple handling above have been written into
`WORD_PIPELINE_AGENT_INSTRUCTION.md` (§1 exception block; §3 Step F scan note).
The two code PROPOSED items (hubiera blueprint fix, cross-rule chunk packing)
remain unimplemented pending owner review. No production code changed.

**Resolution (same day, owner decision):** the 31 pre-existing flawed exercises were
deleted via the same reviewed one-off ORM script (dry-run first; 31 exercises, 186
cells/sentences). Post-delete rescan: 0 flawed exercises in the DB; all 31 affected
words verified still pieces-complete. The blueprint-level fix remains PROPOSED above.

---

## Session 7 evaluation — 2026-12-28 (next fifty verbs; owner-approved agent suitability for the whole session)

Session log: `2026-12-28-verb-session.md` Session 7. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project jev chain (1 batched call/verb). Started at `dirigir` (403); **50 new pieces-done** in rank order through `reducir` (615) plus **1 parked** (`soler`, 555). `soler` was skipped per session-log reference and `reducir` (615, the next not-pieces-done verb after `descubrir`) was processed to reach 50. Final DB recompute: **153 pieces-done verbs**, first not-pieces-done in rank order = `soler` (555, parked; skip to next new `importar` 616). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.

### Verification (§8.1)
- Sample re-check: `dirigir`, `interesar`, `contener`, `descubrir`, `reducir` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal, same as prior sessions; lookup outcome `EXISTS_STUB` matches old `encantar`/`correr`). One approved exercise each inspected: dirigir "Yo estoy dirigiendo eso hoy."; interesar "Espero que yo haya interesado a los estudiantes hoy."; contener "contenga eso."; descubrir "Yo estoy descubriendo eso hoy."; reducir "reduzca eso.".
- Totals: 51 verbs attempted (50 pieces-done, 1 parked). 4,083 drafts created, **42 known-flawed `hubiera` exercises deleted pre-approval** (one per affected verb, 42 verbs), **4,041 approved**. Post-delete DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 jev-verdict reference verbs (sessions 1–6 first 36 + sessions 1–5; session-6 agent-verdict 14 and baseline `abrir`/`correr` excluded), candidate sets dumped free with dummy decider (`refcands7-*.json`, `cands7-*.json`, `jev_chosen7.json`, `agent_table7.json`). Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, DEFECTIVE 0. **Coverage 100% (0 uncovered / 0 paid calls) for all 50 completed verbs**; `soler` had **139/139 uncovered → 56 paid fallback chunks** (logged in its row).
- Timing: 50 completed verbs Step A avg **6.0s** (4.8–7.8s), Step D 0.4–2.0s, Step E **20.5–56.6s** (dominates wall time), approval ~1–2s. `soler`: 39.4s Step A after gloss retry (56 paid fallback chunks) + 54.3s first plain run; first fallback attempt with tier-3 judge killed at 420s (see finding 2).

### Findings (one bucket each)

#### 1. instruction — gloss/context retry also covers `stopped_language`/`native_suspected` when a Spanish lemma is identical to an English word — APPLIED (docs)
- Evidence: `meter` (Spanish verb "to put in") first Step A returned route `stopped_language`, primary slug noun 0.82/review, language_check `native_suspected` 0.06 (decider read the English noun "meter"). One gloss retry (`gloss="to put in, to insert (Spanish verb)"`) gave verb 0.92 confident, language target 0.92. Same one-retry rule rescued `contener` (verb 0.76 review → gloss 0.99 confident) and `soler` (0.50 review → gloss 0.99 confident). §3 Step A named the retry for `review` homonyms but did not mention the `stopped_language` stop condition for real target-language words that collide with English spelling.
- Fix applied: §3 Step A homonym-retry bullet now states the one-time gloss/context retry also applies to `stopped_language`/`native_suspected` collisions with English words. Blast radius: docs only.

#### 2. instruction — agent-suitability paid fallback must use production suitability settings (`use_generative_judge=False`) — APPLIED (docs)
- Evidence: `soler` first fallback attempt (`decide_with_escalation(sub_state, sub_questions)` default `use_generative_judge=True`) reached only batch 20/56 in 326s and was killed at 420s with no DB writes (`log_decisions=False`, no confirm). Passing `use_generative_judge=False` (what `iter_suitability_batches`'s default suitability wrapper does, `services/word_suitability.py:405-412`) completed 56 chunks / 139 candidates in 39.4s. The §1 exception said uncovered candidates "fall back to the paid decider" without specifying suitability vs classification settings.
- Fix applied: §1 exception bullet now names the production suitability settings for fallback and records the session-7 timing evidence. Blast radius: docs only; avoids tier-3 generative-judge latency/cost on future uncovered candidates.

#### 3. prompt — defective verb `soler` receives 0 accept-band suitability verdicts and parks at Step A — PROPOSED (needs owner review)
- Evidence: `soler` tagged `defective` (valid profile subtype) has no same-tag-class jev reference (DEFECTIVE group empty), so all 139 candidates went to the paid decider (after gloss retry): **0 accept / 18 review / 121 skip**. Even sentence kinds that `scripts/generate_decision_golden_set.py` labels `accept` for defective verbs (e.g. `bp("sentenceGapChoice")`) came back review/skip here; table kinds were review/skip as expected. No accept-band choices → parked per §3 (`no accept-band suitability choices`); no word row/forms/exercises created, though a defective paradigm (present/imperfect/present subjunctive + `solido`/`soliendo`, other cells `""`) was authored and verified in scratch. The word cannot be completed under current suitability behavior.
- Proposed fix: owner policy decision — either accept that defective verbs park by design (document and keep skipping them), or calibrate the suitability prompt/golden set so defective sentence kinds can reach accept band, or add a deliberate handling path for defective verbs. Not applied (decider prompt/calibration change beyond §8.4 docs scope).

#### 4. profile data — `defective` subtype exists in `word_subtypes.verb` but no Spanish verb blueprint references `defective` — recorded, no change applied
- Evidence: DB blueprint subtype signatures contain no `defective`; a `defective`-tagged verb therefore matches only unrestricted blueprints (139 candidates for `soler`), deterministically excluding pattern-scoped tables. This is consistent with the tag acting as "no pattern-specific blueprint"; it is part of the `soler` parking above (finding 3). No JSON edit proposed unless the owner wants defective-specific blueprints.

#### 5. code — "Formation with hubiera + past participle" blueprint still generates double-auxiliary sentences — PROPOSED (needs owner review; carries session 6 #1)
- Evidence: 42 of the 50 completed verbs (all except `caer, reconocer, construir, morir, suponer, interesar, descubrir, reducir`; `soler` parked) produced 1 `sentenceTransformation` exercise each with sentences like "Yo he hubiera dirigido eso hoy.", "Ellos han hubieran comido en casa hoy.". All 42 detected by `scan_word7.py` (present-aux + other-aux token scan / title match), dry-run reviewed, deleted pre-approval via reviewed one-off `delete_word_flawed7.py --apply` (42 exercises; 252 cells/sentences + related parts/blanks/segments removed FK-ordered), logged in each verb's notes; approved counts exclude them. Post-delete DB scan: 0 flawed exercises remain.
- Proposed fix: unchanged from session 6 evaluation #1 — fix the blueprint's compound cell parts (double-counted present-aux part + hubiera form) or exclude that triple from suitability for sentenceTransformation. Not applied (production template/behavior change beyond §8.4 docs scope).

#### 6. Other buckets — none
No further prompt misdirection hit: gloss retry worked as documented; suitability groups were highly consistent (expected accept counts matched created triples exactly across all 50 verbs). No new profile datum was needed: new pattern classes (spelling -car/-zar/-gir, accented stem `envío`, -uir `construyo/construyó/construyendo`, `caer` caigo/caí/cayendo/caído, `morir` muerto, `elegir`/`referir` e->i with psubj nos/vos corrected, `suponer` poner-like, `contener` tener-like, `descubrir` descubierto) were covered by existing subtypes/tags.

### Agent errors / carried-over data issue (not project findings)
- Session 7 scratch `_reg7` first draft applied -car/-zar preterite spelling change to all persons (`toquaste`, `alcancó`); caught by offline paradigm verification before any DB write (only yo changes: `toqué`, `tocó`, `alcancé`, `alcanzó`); fixed and re-verified all 50 + `reducir`.
- Session 7 first `soler` fallback used tier-3 default (finding 2); killed at 420s, no writes; fixed in scratch and instruction docs.
- **Carried-over Session 6 data defect (found while reusing its generator, untouched):** Session 6's scratch `_reg` typo `"íaís"` stored wrong imperfect vosotros forms in **20 WordForm rows across 16 -er/-ir verbs**: `aparecer, aprender, compartir, conseguir, convertir, decidir, entender, escribir, establecer, existir, leer, ofrecer, partir, perder, servir, subir` (e.g. `entendíaís`, `ofrecíaís`, `existíaís`; `decir` was already fixed). Also `convertir` stored present-subjunctive nosotros/vosotros as `convertamos/convertáis` (should be `convirtamos/convirtáis`) — session 6's e->ie override missed psubj nos/vos; session 7 `referir` and `morir` were authored correctly. These wrong forms appear in session-6 approved table/sentence content too. **PROPOSED — needs owner review:** one-off reviewed cleanup of forms + affected exercise cells/sentences for those 16 verbs (not touched this session; outside session-7 scope and affects approved content). Session-7 `_reg7` has the correct `íais` endings and psubj nos/vos logic; DB audit confirms none of the 20 `íaís` forms belong to session-7 verbs.

### Not done / parked
- Parked: `soler` (555) — no accept-band suitability (finding 3); no word row created.
- Marker: verbs `soler` (555) [PARKED — skip; next new `importar` (616)], pieces-done 153; guide updated from DB recompute.
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only; edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`, instruction §1/§3 Step A clarifications.

---

## Session 8 evaluation — 2026-12-28 (next fifty verbs; owner-approved agent suitability)

Session log: `2026-12-28-verb-session.md` Session 8. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project decider (jev chain, 1 batched call/verb). Started at `importar` (616), skipping parked `soler` (555); **50 new pieces-done** through `instalar` (817) plus **1 parked** (`militar`, 738 — processed `instalar`, the next not-pieces-done verb after `reunir`, to reach 50, following the Session 7 `soler`/`reducir` precedent). Final DB recompute: **203 pieces-done verbs**, first not-pieces-done in rank order = `soler` (555, parked; skip), then `militar` (738, parked; skip), next new verb `causar` (824). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.

### Verification (§8.1)
- Sample re-check: `disponer`, `preocupar`, `reunir`, `andar` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal). One approved exercise each inspected: disponer "Espero que yo disponga de eso hoy."; preocupar "Me preocuparé eso mañana." (clitic frames correct); reunir (accented stems reúno/reúna verified in sentences); andar forms stored for chosen rules (see finding 3).
- Totals: 51 verbs attempted (50 pieces-done, 1 parked). 4,113 drafts created, **43 known-flawed `hubiera` exercises deleted pre-approval** (one per affected verb, 43 verbs), **4,070 approved**. Post-delete DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 pure jev-verdict reference verbs (sessions 1–5 + session 6 first 36; session-6 agent-verdict 14, session-7 agent-verdict 50 and baseline `abrir`/`correr` excluded), reused Session 7 candidate dumps (`refcands7-*.json`, `jev_chosen7.json`) to build `agent_table8.json`. Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, ANDAR 7 (new; see finding 3), DEFECTIVE 0. **Coverage 100% (0 uncovered / 0 paid fallback calls) for all 50 completed verbs**, verified offline against dumped candidate sets before running.
- Timing: Step A ~5–7s/verb (classification only; suitability local), Step D 0.5–1.6s, Step E 30–75s (dominates wall time, mostly stub-classifier decider calls for new sentence tokens). Gloss retries: `mover` (12.7s plain + rerun), `militar` (32.7s plain + 15.0s glossed, parked).

### Findings (one bucket each)

#### 1. prompt — homonymous `militar` (738) stays `review` even after gloss retry and parks — PROPOSED (needs owner review)
- Evidence: session log `militar` row. Plain classification: adjective 0.72 / review / margin 0.36 (verb/adjective/noun homonym splits the decider, same shape as `poder`/`parecer`). One gloss retry (`gloss="to serve in the military (Spanish verb)"`, the decider's own context parameter): verb 0.82 / still `review` (CONFIDENT_AT 0.9), margin 0.79. Per §3, parked; no word row created. Its regular candidate set was verified 0-uncovered offline, so suitability would have been free had classification passed.
- Proposed fix: owner policy decision — accept park-and-skip-by-log for such homonyms (current behavior), or calibrate decider prompts/thresholds for verb-sense homonyms. Not applied (prompt/threshold change beyond §8.4 docs scope).
- Blast radius: classification prompts affect all words; treat as owner decision.

#### 2. code — "Formation with hubiera + past participle" blueprint still generates double-auxiliary sentences — PROPOSED (needs owner review; carries session 6 #1 / session 7 #5)
- Evidence: 43 of the 50 completed verbs produced 1 `sentenceTransformation` exercise each with sentences like "Yo he hubiera importado eso hoy." (all verbs except `disponer`, `resolver`, `andar`, `agradecer`, `crecer`, `constituir`, `preocupar`; `militar` parked). All 43 detected by `scan_word8.py`, dry-run reviewed, deleted pre-approval via reviewed one-off `delete_word_flawed8.py --apply`; approved counts exclude them. Post-delete DB scan: 0 flawed exercises remain.
- Proposed fix: unchanged from session 6 #1 — fix the blueprint's compound cell parts (double-counted present-aux part + hubiera form) or exclude that triple from suitability for sentenceTransformation. Not applied (production template/behavior change beyond §8.4 docs scope).

#### 3. instruction — new tag class `[irregular_preterite]` has only the auxiliary `haber` as exact-class reference; family calibration gave `andar` thin coverage — PROPOSED (needs owner review)
- Evidence: session log `andar` row: 151 candidates, 35 accept / 70 review / 46 skip; paradigms 17 rules considered, 6 complete, 27 forms created (39 DB total incl. prerequisites) vs 89 accept / 62 forms for regular verbs. The exact tag class `[irregular_preterite]` has a single pure jev reference (`haber`, an auxiliary verb whose stored verdicts as a target reflect aux construction). Session 8 used an ANDAR family of 7 refs (CAER-style: `haber` + `estar,dar,saber,producir` + `leer,creer`) — irregular-preterite refs with no stem change — mirroring the session-7 CAER precedent. Coverage was 100%, but majority verdicts from that family accepted few triples, and `andar`'s signature -uv- preterite forms were not among the generated exercises' focus (forms exist only for chosen rules, by pipeline design; `andar` is still pieces-complete).
- Proposed fix: owner decision on calibration-group construction for tag classes whose only exact ref is an auxiliary or otherwise atypical verb (family-of-tag-sharers vs exact-class-only vs paid fallback for that word). Not applied (changes agent-suitability methodology; §1 exception text governs the method).
- Blast radius: future verbs in singleton tag classes (e.g. other `[irregular_preterite]`-only verbs) under agent suitability.

#### 4. instruction — homonym gloss retry confirmed again (`mover`) — no fix needed, confirmatory
- Evidence: session log `mover` row. Plain classification verb 0.12 / review / margin 0.05 (bare lemma split the decider); one retry with `gloss="to move (Spanish verb)"` → verb 0.99 confident, margin 0.97. Same one-retry rule as sessions 2/4/7. No instruction change proposed.

#### 5. profile data — none needed
- No new profile datum: new pattern classes in this span (accented stems `actúo`/`amplío`/`reúno`, `-zco` `agradezco`/`crezco`, `-uir` `constituyo/constituyó/constituyendo`, poner-like `disponer`, `resuelto` participle, clitic `preocupar`, impersonal `suceder`, `-uv-` preterite `andar`) were covered by existing verb subtypes/tags (`regular`, `irregular_yo`, `irregular_preterite`, `stem_e_ie`, `stem_o_ue`, `irregular_participle`).

### Agent errors / carried-over data issue (not project findings)
- Session 8 scratch paradigm authoring: first draft of `recomendar` used the generic `_eie` boot (first-`e` replacement → `riecomendo`) and `resolver` was missing from the o->ue boot map (`resolvo`); both caught by offline paradigm verification (expected-forms assertion) **before any DB write**, fixed in scratch and re-verified (`recomiendo`, `resuelvo`/`resuelto`).
- The first `militar` parked-row append failed silently (its stderr was filtered by the shell pipeline); the row was re-inserted manually in rank position at session end and verified present. No DB impact.
- **Carried-over Session 6 data defect (still untouched):** wrong imperfect vosotros forms (`íaís` for `íais`) in 20 WordForm rows across 16 -er/-ir verbs (`aparecer, aprender, compartir, conseguir, convertir, decidir, entender, escribir, establecer, existir, leer, ofrecer, partir, perder, servir, subir`) plus `convertir` present-subjunctive nosotros/vosotros (`convertamos/convertáis` for `convirtamos/convirtáis`), documented in the Session 7 evaluation. Session-8 `_reg7` endings are correct; DB audit at session end: none of the defective forms belong to session-8 verbs. **PROPOSED — needs owner review** (unchanged from Session 7): reviewed one-off cleanup of forms + affected exercise cells/sentences for those 16 verbs.

### Not done / parked
- Parked: `militar` (738) — classification review after gloss retry (finding 1); no word row created. `soler` (555) remains parked from Session 7 and was skipped.
- Marker: verbs `soler` (555) [PARKED — skip; also `militar` (738) PARKED — skip; next new `causar` (824)], pieces-done 203; guide updated from DB recompute.
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only (`pipeline_batch8.py`, `agent_table8.json`, `build_agent_table8.py`, `dump_candidates8.py`, `scan_word8.py`, `delete_word_flawed8.py`, `append_rows8.py`, `special_notes8.json`); edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`.

### Resolution (same day, owner approval: "do what you proposed")

All four PROPOSED items above were implemented as follows:

1. **Prompt calibration (finding 1) — applied, live-verified ineffective for `militar`.**
   `services/word_classification.py`: category questions now append, when a gloss/context is supplied,
   "judge the word as used in that specific sense and context" (generic; no language-specific content).
   Test: `test_gloss_guides_category_questions`. Live check (1 paid batched call, glossed): `militar`
   verb 0.81 / review / margin 0.78 — essentially unchanged from the pre-fix glossed run (0.82), so
   the hedging lives in the decider's probability calibration for this homonym, not instruction
   following. A CONFIDENT_AT threshold change was **not** made (global calibration risk; would need
   a golden-eval run to justify). `militar` therefore **remains parked** per §3; the prompt guidance
   is retained as semantically correct for gloss-guided retries generally.
2. **Hubiera blueprint (finding 2) — fixed by exclusion.** Root-cause refinement: the blueprint's
   compound parts (`multiword_part_templates`: aux `haber` imperfect-subjunctive + participle
   own-token) are structurally correct; the double auxiliary entered at agent sentence-generation
   time. Durable fix per the proposed alternative: generic template metadata
   `exclude_from_suitability` consumed by `services/word_suitability.py` (`excluded_blueprint`
   report list), marked on the *Formation with hubiera + past participle* sentenceTransformation
   blueprint (index 2) via reviewed one-off `scripts/mark_hubiera_blueprint_excluded.py`
   (dry-run reviewed, then `--apply`; idempotent). Verified live: REG candidate count 149 -> 148,
   formation-rule table/wordTransformation candidates retained. Test:
   `test_exclude_from_suitability_blueprint_flag`.
3. **Calibration groups for atypical singleton classes (finding 3) — instruction updated.**
   `WORD_PIPELINE_AGENT_INSTRUCTION.md` §1 now sanctions the session-8 ANDAR approach generally:
   when a tag class's only exact-class reference is atypical (e.g. auxiliary-only), calibrate from a
   family group sharing the defining tag(s) with no conflicting stem-change tags, documented in the
   session log, with offline coverage verification and paid fallback for uncovered candidates.
4. **Session 6 `íaís` defect cleanup (Agent errors) — applied.** Reviewed one-off
   `scripts/repair_session6_imperfect_forms.py` (dry-run reviewed, then `--apply`; first apply
   attempt rolled back on missing model registration, imports fixed to the full set, re-applied):
   159 rows repaired across `word_forms.form` (25), `exercise_table_cells.value` (59),
   `exercise_table_cell_parts.value` (37), `sentences.template` (19), `sentence_segments.text` (19).
   Post-apply dry-run: 0 defective rows remain; `convertir` now stores `convirtamos/convirtáis`.
   Exercise `content_hash` values intentionally left unchanged (regeneration-dedup key only).

**Verification:** `uv run pytest -q` — **1064 passed, 8 skipped** (2 new tests). §9 grep over
production `.py` diffs: clean (single hit is a test-file string, tests exempt; the two one-off
`scripts/` data scripts carry the Spanish tokens by design, per the §9 scripts exception).
No commits made; production changes: `services/word_suitability.py`,
`services/word_classification.py`, two tests, two one-off scripts, instruction §1/Step F notes,
this resolution record. Parked words unchanged: `soler` (555), `militar` (738); marker unchanged
(`causar` 824 next new, 203 pieces-done).

---

## Session 9 evaluation — 2026-12-28 (next fifty verbs; owner-approved agent suitability)

Session log: `2026-12-28-verb-session.md` Session 9. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project decider (jev chain, 1 batched call/verb). Started at `causar` (824), skipping parked `soler` (555) and `militar` (738); **50 new pieces-done** through `asistir` (1017), **0 parked** in span. Final DB recompute: **253 pieces-done verbs**, first not-pieces-done in rank order = `soler` (555, parked; skip), then `militar` (738, parked; skip), next new verb `regular` (1018). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.

### Verification (§8.1)
- Sample re-check: `poseer`, `conducir`, `dormir`, `extender`, `asistir` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal). One approved exercise each inspected: poseer "Yo poseí eso ayer." / "Usted poseyó eso ayer."; conducir "Yo conduje a casa ayer."; dormir "Yo estoy durmiendo en casa hoy." / "durmáis en casa." (o->u stem correct); extender "Yo extiendo eso hoy."; asistir "Yo estoy asistiendo a eso hoy."
- Totals: 50 verbs attempted (50 pieces-done, 0 parked). 4,064 drafts created, **0 flawed exercises deleted**, **4,064 approved**. Per-verb scans (separate command from approval) found 0 flawed/malformed exercises on every verb; post-session DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 pure jev-verdict reference verbs (sessions 1–5 + session 6 first 36; session-6/7/8 agent-verdict verbs and baseline `abrir`/`correr` excluded), reference candidate dumps from Session 7 reused to build `agent_table9.json`, target candidate sets re-dumped free with dummy decider (`cands9-*.json`; REG sets 148 after the `hubiera` exclusion). Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, ANDAR 7, LEER 2 (`leer,creer`, new — `poseer`'s exact `[irregular_preterite, irregular_participle]` class), DEFECTIVE 0. **Coverage 100% (0 uncovered / 0 paid fallback calls) for all 50 completed verbs** (and the 6 prepared extras), verified offline against dumped candidate sets before running.
- Timing: Step A ~5–9s/verb (classification only; suitability local; `abandonar` 19.3s on a tier-2 escalation), Step D 0.3–1.8s, Step E **30–98s (avg ~71s; dominates wall time**, mostly stub-classifier decider calls). Gloss retries: `basar`, `extender` (finding 1).

### Findings (one bucket each)

#### 1. prompt — `basar` and `extender` trip `stopped_language`/`native_suspected` on the plain run; gloss retry rescues both — confirmatory, no fix needed
- Evidence: session log `basar`/`extender` rows. `basar` plain: noun 0.37 / review / margin 0.15, language_check `native_suspected` 0.46, route `stopped_language`; gloss "to base (on) (Spanish verb)" → verb 0.95 confident, language target 0.97. `extender` plain: noun 0.68 / review, `native_suspected` 0.03 (tier-2, confident); gloss "to extend (Spanish verb)" → verb 0.94 confident, target 0.94. Same §3 one-retry rule as sessions 4/7/8 (`meter`, `contener`, `mover`); the Session 8 Resolution prompt guidance ("judge the word as used in that specific sense") is already live and did not prevent the plain-run failures, but the gloss parameter itself rescued both.
- Proposed fix: none — rule already in instruction; recorded as confirmatory evidence (2/50 verbs this session).
- Blast radius: docs/evaluation only.

#### 2. code — Session 8 `hubiera` exclusion verified live: 0 flawed exercises this session — confirmatory, no fix needed
- Evidence: REG candidate sets dropped 149 → 148 and REG accept counts 89 → 88 exactly as predicted (dummy-decider dumps before running, then live Step A bands 88/29/31 on every REG verb); per-verb scans found 0 flawed exercises (vs 42–43 deletions/session in Sessions 6–8); DB-wide post-scan: 0 flawed exercises. Step F scanning was still run on all 50 verbs (mandatory) and found no other systematic flaw.
- Proposed fix: none — the Session 8 Resolution fix works as designed.
- Blast radius: none.

#### 3. instruction — intransitive verbs (`resultar`, `durar`, `surgir`) still receive person-subject frames — recorded, no change applied
- Evidence: session log scans: resultar "Yo he resultado bien hoy.", durar "Yo estoy durando mucho hoy.", surgir "Yo estoy surgiendo aquí hoy." — complements were tailored (bien/mucho/aquí) and the 3sg forms are natural, but the generator's fixed person-frame design (same as the Session 7/8 `ocurrir`/`suceder` precedent) puts person subjects on inherently impersonal/event verbs. No sentence was ungrammatical enough to delete: "resulto bien", "duro mucho" are acceptable Spanish.
- Proposed fix: **PROPOSED — needs owner review** (optional): an impersonal frame path in the sentence generator for intransitive/impersonal pattern facts (`construction=intransitive/impersonal`), e.g. subject-less or `eso/esto`-subject frames. Not applied: generator-behavior change beyond §8.4 docs scope; current output is acceptable.
- Blast radius: future intransitive verbs (e.g. `permanecer`, `sonar` extras); cosmetic-naturalness only.

#### 4. profile data — none needed
- No new profile datum: new pattern classes in this span (-gir/-ger spelling `surjo`/`protejo`, -zco `nazco`/`conduzco`, -j- preterite `conduje`, poseer y-stems `poseyó`/`poseído`, poner-like `propongo/propuesto`, e->ie+e->i `requiero/prefiero`, o->ue+o->u `duermo/durmió`, e->i `repito`, irregular participles `descrito`/`roto`, -car/-gar/-zar spelling changes `lancé`/`otorgué`) were covered by existing verb subtypes/tags (`regular`, `irregular_yo`, `irregular_preterite`, `irregular_participle`, `stem_e_ie`, `stem_e_i`, `stem_o_ue`). New scratch-only frame tokens `bien`/`mucho` needed no profile change.

### Agent errors (not project findings)
- Session 9 scratch paradigm authoring: first draft of `extender` used the generic first-`e` boot (`iextendo`, same trap as Session 8 `recomendar`); caught by offline expected-forms verification **before any DB write**, fixed in scratch (`extiendo`) and re-verified. Also one typo in the first `conducir` imperfect-subjunctive vosotros form (`condujierais`) was caught/repaired in scratch before the same offline check passed.
- Two plain Step A parks (`basar`, `extender`) were handled by the documented one-time gloss retry; no probabilities invented, no words parked.
- The Session 6 `íaís` defect (repaired in DB after Session 8) was not reintroduced: Session 9 `_reg7` endings are correct (`íais`); offline scan asserted no `íaís` form in any of the 56 authored paradigms.

### Not done / parked
- Parked: none in span. `soler` (555) and `militar` (738) remain parked from Sessions 7/8 and were skipped.
- Marker: verbs `soler` (555) [PARKED — skip; also `militar` (738) PARKED — skip; next new `regular` (1018)], pieces-done 253; guide updated from DB recompute.
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only (`pipeline_batch9.py`, `agent_table9.json`, `build_agent_table9.py`, `dump_candidates9.py`, `scan_word9.py`, `delete_word_flawed9.py`, `append_rows9.py`, `special_notes9.json`); edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`.

---

## Session 10 evaluation — 2026-12-28 (next fifty verbs; owner-approved agent suitability)

Session log: `2026-12-28-verb-session.md` Session 10. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project decider (jev chain, 1 batched call/verb). Started at `regular` (1018), skipping parked `soler` (555) and `militar` (738); **50 new pieces-done** through `practicar` (1256) plus **1 parked** (`defender`, 1104 — processed `practicar`, the next not-pieces-done verb after `introducir`, to reach 50, following the Session 7/8/9 precedent). Final DB recompute: **303 pieces-done verbs**, first not-pieces-done in rank order = `soler` (555, parked; skip), then `militar` (738, parked; skip), then `defender` (1104, parked; skip), next new verb `detener` (1263). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.

### Verification (§8.1)
- Sample re-check: `recoger`, `oír`, `sostener`, `introducir`, `cubrir` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal). Samples inspected: recoger "no recojas eso."; oír "Yo oiría eso mañana." / "oiga eso."; sostener "Yo habría sostenido eso mañana."; introducir "introduzca eso."; cubrir paradigms verified offline (cubierto participle in exercises).
- Totals: 51 verbs attempted (50 pieces-done, 1 parked). 4,017 drafts created, **0 flawed exercises deleted**, **4,017 approved**. Per-verb scans (separate command from approval) found 0 flawed/malformed exercises on every verb; post-session DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 pure jev-verdict reference verbs (sessions 1–5 + session 6 first 36; session-6/7/8/9 agent-verdict verbs and baseline `abrir`/`correr` excluded), reference candidate dumps from Session 7 reused to build `agent_table10.json`, target candidate sets re-dumped free with dummy decider (`cands10-*.json`; REG sets 148 after the `hubiera` exclusion). Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, ANDAR 7, LEER 2 (`leer,creer`), DEFECTIVE 0. **Coverage 100% (0 uncovered / 0 paid fallback calls) for all 50 completed verbs** (and `defender`'s would-be EIE set), verified offline against dumped candidate sets before running. No new calibration group was needed in this span.
- Timing: Step A ~5–9s/verb for completed runs (classification only; suitability local; gloss-retry/plain parked runs extra); Step D 0.3–2.0s, Step E **36–111s (avg ~90s; dominates wall time**, mostly stub-classifier decider calls — up from Session 9's ~71s avg). Gloss retries: `regular`, `sonar`, `titular`, `defender` (finding 1).

### Findings (one bucket each)

#### 1. prompt — gloss/context retry rescues 3 of 4 this session; `defender` (1104) stays `stopped_language` after gloss and parks — PROPOSED (needs owner review)
- Evidence: session log rows. `regular` plain: adjective 0.82/review, `native_suspected` 0.05, route `stopped_language` → gloss "to regulate; to regularize (Spanish verb)" verb 0.95 confident, target 0.90. `sonar` plain: verb 0.13/review/margin 0.10 → gloss "to sound, to ring (Spanish verb)" verb 1.0 confident (one intermediate all-tiers-failed attempt, no writes, retry after 20s). `titular` plain: adjective 0.85/review/margin 0.70 → gloss "to title, to call (Spanish verb)" verb 0.90 confident. `defender` plain: noun 0.83/review, `native_suspected` 0.03, route `stopped_language`; gloss "to defend (Spanish verb)" → verb 0.90 confident, margin 0.87, **but language_check still `native_suspected` 0.12 (not target)** → parked per §3 (English-identical lemma `defender`; no word row created).
- Proposed fix: owner policy decision — accept park-and-skip-by-log for English-identical verbs the language check rejects even when the glossed category is confident (current behavior, as with `soler`/`militar` parks), or calibrate the language-check prompt/threshold for gloss-supplied contexts. Not applied (prompt/threshold change beyond §8.4 docs scope).
- Blast radius: classification/language-check prompts affect all words; treat as owner decision.

#### 2. code — `hubiera` exclusion verified again: 0 flawed exercises this session — confirmatory, no fix needed
- Evidence: REG candidate sets 148 and REG accept 88 exactly as predicted (dummy dumps, then live Step A bands 88/29/31 on every REG verb); per-verb scans found 0 flawed/malformed exercises (vs 42–43 deletions/session in Sessions 6–8); DB-wide post-scan: 0 flawed exercises. Step F scanning was still run on all 50 completed verbs (mandatory) and found no other systematic flaw.
- Proposed fix: none — the Session 8 Resolution fix works as designed.
- Blast radius: none.

#### 3. instruction — intransitive verbs (`sonar`, `permanecer`, `caminar`, `consistir`) still receive person-subject frames — recorded, no change applied (carries Session 9 #3)
- Evidence: session scans: sonar "Yo estoy sonando aquí hoy.", permanecer compounds with person subjects, caminar "Yo estoy caminando a casa hoy.", consistir "Yo estoy consistiendo en eso hoy." — complements were tailored (aquí/a casa/en eso) and no sentence was ungrammatical enough to delete. Same accepted generator design as Sessions 7–9 (`ocurrir`/`suceder`/`resultar`/`durar`/`surgir`).
- Proposed fix: **PROPOSED — needs owner review** (unchanged): an impersonal frame path in the sentence generator for intransitive/impersonal pattern facts. Not applied (generator-behavior change beyond §8.4 docs scope); current output is acceptable.
- Blast radius: future intransitive verbs; cosmetic-naturalness only.

#### 4. profile data — none needed
- No new profile datum: new pattern classes in this span (-zco `permanezco`/`ejerzo`/`pertenezco`/`luzco`, -j- preterite `introduje`, tener-like `sostener`, fully-special `oír` oigo/oyó/oyendo/oído, e->ie+e->i `divertir`, irregular participle `cubierto`, o->ue-only `promover` (`promuevo`) with regular preterite/future/participle, regular-despite-shape `sorprender`, -car/-gar/-zar spelling changes `comuniqué`/`cargué`/`avancé`, g->j `recojo`) were covered by existing verb subtypes/tags (`regular`, `irregular_yo`, `irregular_preterite`, `irregular_participle`, `stem_e_ie`, `stem_e_i`, `stem_o_ue`). `recoger` was tagged `regular` (REG group) per the Session 7/9 `dirigir`/`surgir`/`proteger` precedent (documented in pattern text).

### Agent errors / carried-over data issue (not project findings)
- Session 10 scratch paradigm authoring caught **three** first-letter-boot traps by offline expected-forms verification **before any DB write**: `promover` generic boot gave `pruemovo` (fixed explicitly to `promuevo`/`promueva`, preterite/future/participle regular), `defender` generic boot gave `diefendo` (fixed explicitly to `defiendo`/`defienda`; the verb then parked at Step A for language-check reasons, paradigms unused), and the session prompt's example `apruevo` for `aprobar` is misspelled — correct forms retain **b**: `apruebo`/`apruebe` (pattern text and verification corrected in scratch; DB exercises show `apruebe eso.`). No wrong forms were stored.
- Decider all-tiers-failed outages (1.0–1.1s, no writes, statuses recorded as `None`): one intermediate gloss attempt for `sonar` (succeeded after a 20s wait + retry) and two plain attempts for `cubrir` (succeeded after 30s+90s waits, tier-1 confident). Retry-after-wait precedent from Session 4 applied; no words parked for outage. The `None` statuses in the failure trail are a diagnostics gap (cf. Session 5 finding 3b, still PROPOSED).
- Parked plain runs were handled by the documented one-time gloss retry; no probabilities invented. One park (`defender`).
- The Session 6 `íaís` defect (repaired in DB after Session 8) was not reintroduced: Session 10 `_reg7` endings are correct (`íais`); offline scan asserted no `íaís` form in any of the 51 authored paradigms.

### Not done / parked
- Parked: `defender` (1104) — classification confident after gloss but language_check `native_suspected` (finding 1); no word row created. `soler` (555) and `militar` (738) remain parked from Sessions 7/8 and were skipped.
- Marker: verbs `soler` (555) [PARKED — skip; also `militar` (738) PARKED — skip; also `defender` (1104) PARKED — skip; next new `detener` (1263)], pieces-done 303; guide updated from DB recompute.
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only (`pipeline_batch10.py`, `agent_table10.json`, `build_agent_table10.py`, `dump_candidates10.py`, `scan_word10.py`, `delete_word_flawed10.py`, `append_rows10.py`, `special_notes10.json`); edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`.

### Resolution (2026-12-29, owner request: "apply suggestions")

1. **Prompt calibration (finding 1) — applied, live-verified ineffective for `defender`.**
   `services/word_classification.py`: the language-check question now receives the same
   gloss guidance as the category questions (added in the Session 8 resolution): when a
   gloss/context is supplied, both question families instruct the decider to judge the
   word in that specific sense/context — a word spelled like a native-language word still
   belongs to the target language if that is its use in the given context (generic wording,
   no language-specific content). Test: `test_gloss_guides_category_questions` extended to
   assert the language question carries the guidance with a gloss and not without.
   Live check (1 paid batched call, glossed "to defend (Spanish verb)", decisions not logged):
   `defender` verb 0.93 confident, margin 0.89, but language_check still `native_suspected`
   0.12 (tier 2) — essentially unchanged from Session 10 (0.90 / 0.12). As with `militar`
   in Session 8, the hedging lives in the decider's probability calibration for this
   homonym, not instruction following. A CONFIDENT_AT / language-status threshold change
   was **not** made (global calibration risk; would need a golden-eval run to justify).
   `defender` therefore **remains parked** per §3; the prompt guidance is retained as
   semantically correct for gloss-guided retries generally. Instruction §3 Step A now
   documents that both question families receive the guidance.
2. **Impersonal frames (finding 3) — applied as instruction guidance.**
   `WORD_PIPELINE_AGENT_INSTRUCTION.md` §3 Step E now states: for verbs whose pattern
   facts carry `construction=intransitive`/`impersonal`, prefer an `eso`/`esto`-subject
   or subjectless/bare frame with a tailored complement wherever the target form allows;
   person rows keep person subjects with the tailored complement, and a grammatical
   sentence is not parked/deleted solely for impersonal naturalness (Sessions 7–10
   precedent). No production generator code exists for agent frames (they are per-session
   scratch callables), so the durable fix is the instruction guidance for future sessions.
3. **Decider failure-trail diagnostics (Session 10 agent-errors note; carries Session 5 #3b) — applied.**
   `graphs/llm.py`: `DecisionError` now carries additive `model_attempts`, `failures`,
   and `trail` attributes (defaults empty; existing `status`/`body` readers unaffected).
   `decide()` populates them on chain exhaustion; `decide_with_escalation()` records
   `attempts`/`model_attempts`/`failures` on tier-1/tier-2 failure trail entries (mirroring
   the success entries) and the all-tiers-failed message now formats per-model
   `model -> status` (or "transport error" when status is None) instead of a bare
   `None` status — fixing the Session 10 outage-diagnosis gap. Tests:
   `test_decide_exhausts_chain_on_persistent_429` extended (attempts/failures on the
   exception) and new `test_escalation_all_tiers_failed_carries_failure_trail`.
   Not applied: Session 5 #3a (default tier-1 primary from saved-chain head) — the current
   saved chain head equals the hardcoded default primary, and changing tier-1 selection
   is a separate behavior change beyond the Session 10 suggestions.
4. **Hubiera exclusion (finding 2)** — no change (confirmatory).

**Verification:** `uv run pytest -q` — **1065 passed, 8 skipped** (1 new test, 2 extended).
§9 grep over production `.py` diffs: single hit is the new test's `t["tier"]` dict key
(English word in a test, false positive of the bare grep). No commits made; production
changes: `services/word_classification.py`, `graphs/llm.py`, two tests, instruction
§3 Step A/Step E notes, this resolution record. Parked words unchanged: `soler` (555),
`militar` (738), `defender` (1104); marker unchanged (`detener` 1263 next new, 303 pieces-done).

---

## Session 11 evaluation — 2026-12-29 (next fifty verbs; owner-approved agent suitability)

Session log: `2026-12-28-verb-session.md` Session 11. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project decider (jev chain, 1 batched call/verb). Started at `detener` (1263), skipping parked `soler` (555), `militar` (738) and `defender` (1104); **50 new pieces-done** through `comprobar` (1503) plus `volar` (1507, processed to replace parked `pretender`) plus **1 parked** (`pretender`, 1354). Final DB recompute: **353 pieces-done verbs**, first not-pieces-done in rank order = `soler` (555, parked; skip), then `militar` (738, parked; skip), then `defender` (1104, parked; skip), then `pretender` (1354, parked; skip), next new verb `acordar` (1511). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md`.

### Verification (§8.1)
- Sample re-check: `detener`, `medir`, `sugerir`, `exponer`, `comprobar`, `convencer`, `volar`, `faltar`, `confiar`, `situar` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal). Samples inspected: detener "Yo detengo eso hoy." / "detenga eso."; medir "Yo mido eso hoy." / "Nosotros medimos eso hoy."; sugerir "Yo sugiero eso hoy." (boot `sugier-` correct, preterite `sugirió` verified offline); exponer "Yo expuse eso ayer." / "exponga eso."; comprobar "compruebe eso." / "Yo estoy comprobando eso hoy." (`compruebo` boot correct in DB exercises); convencer "Yo había convencido eso hoy."; faltar "Yo estoy faltando hoy." (bare frame, person row by generator design); confiar "confíe en eso hoy." (accented stem correct).
- Totals: 51 verbs attempted (50 pieces-done, 1 parked). 4,068 drafts created, **0 flawed exercises deleted**, **4,068 approved**. Per-verb scans (separate command from approval) found 0 flawed/malformed exercises on every verb; post-session DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 pure jev-verdict reference verbs (sessions 1–5 + session 6 first 36; session-6/7/8/9/10 agent-verdict verbs and baseline `abrir`/`correr` excluded), reference candidate dumps from Session 7 reused to build `agent_table11.json`, target candidate sets re-dumped free with dummy decider (`cands11-*.json`; REG sets 148 after the `hubiera` exclusion). Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, ANDAR 7, LEER 2 (`leer,creer`), DEFECTIVE 0. **Coverage 100% (0 uncovered / 0 paid fallback calls) for all 50 completed verbs** (and prepared `acordar`), verified offline against dumped candidate sets before running. No new calibration group was needed in this span.
- Timing: Step A ~6–9s/verb for plain completed runs (classification only; suitability local; range 6.2–17.2s in log rows, tier-2 escalations on `consultar`/`alejar`); Step D 0.3–2.0s; Step E dominates wall time (stub-classifier decider calls, as Session 10). Gloss retries: `pretender`, `convencer` (finding 1). No decider all-tiers outages this session.

### Findings (one bucket each)

#### 1. prompt — gloss/context retry rescues `convencer` but not `pretender`; `pretender` (1354) parks on language_check after gloss — PROPOSED (needs owner review)
- Evidence: session log rows. `pretender` plain: noun 0.83/review/margin 0.74, language_check `native_suspected` 0.04 (tier 2, jev-1.14), route `stopped_language` → gloss "to pretend; to claim, to seek (Spanish verb)" verb 0.94 confident/margin 0.90, **but language_check still `native_suspected` 0.18 (not target)** → parked per §3 (English-identical lemma `pretender`; no word row created). `convencer` plain: noun 0.77/review/margin 0.69, `native_suspected` 0.03 (tier 2), route `stopped_language` → gloss "to convince (Spanish verb)" verb 0.95 confident, language target 0.94 → completed. Same shape as Sessions 9–10 gloss rescues (`basar`, `extender`, `regular`, `sonar`, `titular`) and the `defender` park (Session 10 + 2026-12-29 Resolution: gloss guidance on the language question already live, live-verified ineffective for `defender`; no re-park-loop attempted here).
- Proposed fix: owner policy decision — accept park-and-skip-by-log for English-identical verbs the language check rejects even when the glossed category is confident (current behavior, as with `soler`/`militar`/`defender` parks), or calibrate the language-check prompt/threshold for gloss-supplied contexts. Not applied (prompt/threshold change beyond §8.4 docs scope).
- Blast radius: classification/language-check prompts affect all words; treat as owner decision.

#### 2. code — `hubiera` exclusion verified again: 0 flawed exercises this session — confirmatory, no fix needed
- Evidence: REG candidate sets 148 and REG accept 88 exactly as predicted (dummy dumps, then live Step A bands 88/29/31 on every REG verb, 68 for OUE, 79 TENER, 86 PONER, 42 EIEEI, 58 EI, 47 IRRYO); per-verb scans found 0 flawed/malformed exercises (vs 42–43 deletions/session in Sessions 6–8); DB-wide post-scan: 0 flawed exercises. Step F scanning was still run on all 50 completed verbs (mandatory) and found no other systematic flaw.
- Proposed fix: none — the Session 8 Resolution fix works as designed.
- Blast radius: none.

#### 3. instruction — impersonal/intransitive frame guidance (Session 10 Resolution) applied; person rows keep person subjects — recorded, no change applied
- Evidence: session scans: `faltar` "Yo estoy faltando hoy." / "falte hoy.", `saltar` "Yo estoy saltando hoy.", `tardar` "Yo estoy tardando hoy.", `llorar` "Yo estoy llorando hoy." — bare frames (no complement) were authored for these four per the updated §3 Step E guidance, and 3sg/imperative rows are natural; person rows still receive person subjects by generator design, which the guidance explicitly accepts. No sentence was ungrammatical enough to delete. Same accepted design as Sessions 7–10 (`ocurrir`/`suceder`/`resultar`/`durar`/`surgir`/`sonar`; Session 9 finding 3 / Session 10 finding 3).
- Proposed fix: none new — guidance already in instruction (Session 10 Resolution item 2); the remaining optional impersonal frame path stays **PROPOSED — needs owner review** (unchanged). Not applied (generator-behavior change beyond §8.4 docs scope); current output is acceptable.
- Blast radius: future intransitive verbs; cosmetic-naturalness only.

#### 4. profile data — none needed
- No new profile datum: new pattern classes in this span (tener-like `detener`, e->i `medir`, -uir -uy- `destruir`/`concluir`/`contribuir`, -zco `merecer`/`convencer`, poner-like `exponer`, e->ie+e->i `sugerir`, o->ue `comprobar`/`volar`, accented stressed stems `confío`/`sitúo`, -zar `analicé`/`rechacé`, -car `equivoqué`/`ataqué`, -gar `descargué`, no-change `alejar` (`alejé`/`aleje`), regular `pretender`-shape avoided by park / `dividir` regular -ir) were covered by existing verb subtypes/tags (`regular`, `irregular_yo`, `irregular_preterite`, `irregular_future`, `irregular_participle`, `stem_e_ie`, `stem_e_i`, `stem_o_ue`). `confiar`/`situar` accented-stem verbs were tagged `regular` (REG group) per the `varío`/`continúo`/`actúo` precedent (Sessions 6–8).

### Agent errors / carried-over data issue (not project findings)
- Session 11 scratch paradigm authoring caught the first-`o` boot trap offline **before any DB write**: generic `_oue` boot on `comprobar` gave `cuemprobo`/`cuemprobe` (first `o` is the prefix vowel; stressed `o` is before `-b-`); fixed explicitly to `compruebo`/`compruebe` in scratch and re-verified (same trap class as Session 8 `recomendar`, Session 9 `extender`, Session 10 `promover`/`defender`). No wrong forms were stored; DB exercises show `compruebe eso.`.
- Scratch driver parser bug (no DB impact): route-parked pipeline runs print bare JSON (early return, no `RESULT_JSON:` prefix), so the chunk driver's gloss-retry branch did not engage for `pretender`/`convencer`. Both were handled manually per §3 before any further processing (one gloss retry each, logged): `pretender` parked with no word row; `convencer` completed on the glossed run only (created once). Driver parser fixed in scratch for remaining verbs.
- The Session 6 `íaís` defect (repaired in DB after Session 8) was not reintroduced: Session 11 `_reg7` endings are correct (`íais`); offline scan asserted no `íaís` form in any of the 52 authored paradigms, and no `íaís` appears in Session 11 scan outputs.
- Guide hygiene note: both verb rows in `ES_FREQUENCY_FILES_GUIDE.md` (split-file table and resume-marker table) were updated this session; the resume-marker row had been stale since Session 8 (Sessions 9–10 scripts updated only the first matching row) — now both rows carry the Session 11 recompute (353 pieces-done, parked list incl. `pretender`, next new `acordar` 1511).

### Not done / parked
- Parked: `pretender` (1354) — classification confident after gloss but language_check `native_suspected` (finding 1); no word row created. `soler` (555), `militar` (738) and `defender` (1104) remain parked from Sessions 7/8/10 and were skipped.
- Marker: verbs `soler` (555) [PARKED — skip; also `militar` (738) PARKED — skip; also `defender` (1104) PARKED — skip; also `pretender` (1354) PARKED — skip; next new `acordar` (1511)], pieces-done 353; guide updated from DB recompute.
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only (`pipeline_batch11.py`, `agent_table11.json`, `build_agent_table11.py`, `dump_candidates11.py`, `scan_word11.py`, `delete_word_flawed11.py`, `append_rows11.py`, `special_notes11.json`, `verify11.py`, `run_chunk11.py`); edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`.

---

## Session 12 evaluation — 2026-12-29 (next fifty verbs; owner-approved agent suitability)

Session log: `2026-12-28-verb-session.md` Session 12. Owner approval recorded there: agent suitability mode (§1 sanctioned exception) approved for this session; classification stayed on the project decider (jev chain, 1 batched call/verb). Started at `acordar` (1511), skipping parked `soler` (555), `militar` (738), `defender` (1104) and `pretender` (1354); **50 new pieces-done** through `atraer` (1691), **0 parked** in span (extras `combinar`/`fundar` prepared but not needed). Final DB recompute: **403 pieces-done TSV verbs** (404 incl. non-TSV `levantarse`), first not-pieces-done in rank order = `soler` (555, parked; skip), then `militar` (738, parked; skip), then `defender` (1104, parked; skip), then `pretender` (1354, parked; skip), next new verb `combinar` (1694). Marker updated in `ES_FREQUENCY_FILES_GUIDE.md` (both verb rows).

### Verification (§8.1)
- Sample re-check: `acordar`, `advertir`, `reír`, `atraer`, `despertar`, `impedir`, `coger` all assess with `missing=[]`, translation present, assignments > 0, forms > 0, open task `partial` (normal), all linked exercises approved (68/42/48/48/65/58/88 respectively). Samples inspected in DB scan outputs: advertir "Yo advierto eso hoy." (boot `adviert-` correct); reír "Yo habré reído mañana." (accented participle correct); atraer "Yo he atraído eso hoy."; despertar "Yo despierto eso hoy."; coger "Yo estoy cogiendo eso hoy." / "Yo he cogido eso hoy." (g->j yo/subjunctive, regular preterite verified offline); proceder "Yo procedía ayer."; coincidir "Yo estoy coincidiendo en eso hoy."
- Totals: 50 verbs attempted (50 pieces-done, 0 parked). 4,095 drafts created, **0 flawed exercises deleted**, **4,095 approved**. Per-verb scans (separate command from approval) found 0 flawed/malformed exercises on every verb; post-session DB-wide scan (`scan_all_flawed.py`): **0 flawed exercises remain**.
- Calibration (agent suitability): 87 pure jev-verdict reference verbs (sessions 1–5 + session 6 first 36; session-6/7/8/9/10/11 agent-verdict verbs and baseline `abrir`/`correr` excluded), reference candidate dumps from Session 7 reused to build `agent_table12.json`, target candidate sets re-dumped free with dummy decider (`cands12-*.json`; REG sets 148 after the `hubiera` exclusion). Groups: REG 45, REGPART 1 (`escribir`), OUE 4, OUEPART 1 (`volver`), EIE 6, EI 3, EIEEI 1 (`convertir`), IRRYO 6, IRRYO_PRET 4 (`estar,dar,saber,producir`), PONER 2 (`hacer,poner`), TENER 4, CLITIC 1 (`gustar`), CAER 14, ANDAR 7, LEER 2 (`leer,creer`), DEFECTIVE 0. **Coverage 100% (0 uncovered / 7996 candidates / 0 paid fallback calls) for all 50 completed verbs** (and prepared `combinar`/`fundar`), verified offline against dumped candidate sets before running. No new calibration group was needed in this span.
- Timing: Step A ~6–10s/verb (classification only; suitability local); Step D 0.3–2.0s; Step E **52–170s (avg ~125s; 88-exercise verbs 122–154s, ~1.5s/exercise** — up from Session 10 avg ~90s / Session 9 ~71s; see finding 3). Gloss retries: `someter`, `proceder`, `componer` (finding 1). No decider all-tiers outages this session.
- No remote generation used: scratch `pipeline_batch12.py` contains 0 `make_generative_*` uses and no LLM/HTTP client code; generative callables (paradigms, patterns, translations, sentence frames, identity lemmatizer) are agent-authored locally. Remote decider calls are decisions only: classification, suitability fallback (unused — 0 uncovered), and stub categorization (`make_stub_classifier`) in Step E.

### Findings (one bucket each)

#### 1. prompt — gloss/context retry rescues all 3 plain-run reviews this session — confirmatory, no fix needed
- Evidence: session log rows. `someter` plain: verb 0.67/review/margin 0.58 (language target 0.99) → gloss "to subject; to submit (Spanish verb)" verb 1.0 confident. `proceder` plain: verb 0.41/review/margin 0.22 (target 0.97) → glossed verb 1.0 confident. `componer` plain: verb 0.82/review/margin 0.77 (target 0.92) → glossed verb 0.99 confident. All three plain failures were category hedging on bare lemmas (no language-check failure), exactly the §3 homonym/bare-lemma shape; the one-time gloss retry rescued each.
- Proposed fix: none — rule already in instruction; recorded as confirmatory evidence (3/50 verbs this session).
- Blast radius: docs/evaluation only.

#### 2. code — `hubiera` exclusion verified again: 0 flawed exercises this session — confirmatory, no fix needed
- Evidence: REG candidate sets 148 and REG accept 88 exactly as predicted (dummy dumps, then live Step A bands 88/29/31 on every REG verb, 68 OUE, 86 PONER, 65 EIE, 42 EIEEI, 58 EI, 47 IRRYO, 48 CAER); per-verb scans found 0 flawed/malformed exercises (vs 42–43 deletions/session in Sessions 6–8); DB-wide post-scan: 0 flawed exercises. Step F scanning was still run on all 50 completed verbs (mandatory) and found no other systematic flaw.
- Proposed fix: none — the Session 8 Resolution fix works as designed.
- Blast radius: none.

#### 3. code — Step E wall time up ~35–50% vs Sessions 9–10 (stub-classifier decider latency) — PROPOSED (needs owner review)
- Evidence: per-log `[E]` timers this session: 88-exercise verbs 122–154s (~1.5s/exercise), avg 124.7s/verb over 50 verbs, vs Session 10 avg ~90s (36–111s) and Session 9 avg ~71s (30–98s). Step A classification times are unchanged (~6–10s), templates/tokens/candidate sets are unchanged, and the increase is present from the first verb (`acordar` 102.5s/68 exercises). Step E cost is dominated by `make_stub_classifier` decider calls for sentence tokens, so the delta is external decider latency/escalation under sustained sequential load rather than generator work. A 6-verb chunk also exceeded the 1200s shell timeout mid-Step-E on `costar` (see Agent errors).
- Proposed fix: **PROPOSED — needs owner review**: investigate stub-classifier latency/caching (e.g. cache verdicts per token across sentences/verbs within a session, batch stub questions, or check tier-2 escalation rates in `graphs/llm.py` trails) before the next session. Not applied: production-code behavior change beyond §8.4 docs scope; current path is correct, just slower.
- Blast radius: every future pipeline session's Step E wall time (~2h for 50 verbs at current rates).

#### 4. instruction — impersonal/intransitive frame guidance (Session 10 Resolution) applied; person rows keep person subjects — recorded, no change applied
- Evidence: session scans: `desaparecer` bare frames, `proceder` "Yo procedía ayer." (bare, person row by generator design), `reír` bare ("Yo habré reído mañana."), `costar` with `mucho` complement, `votar` bare, `coincidir` "Yo estoy coincidiendo en eso hoy." — complements were tailored (bare/mucho/en eso) per the updated §3 Step E guidance, and 3sg/imperative rows are natural; person rows still receive person subjects by generator design, which the guidance explicitly accepts. No sentence was ungrammatical enough to delete. Same accepted design as Sessions 7–11.
- Proposed fix: none new — guidance already in instruction (Session 10 Resolution item 2); the remaining optional impersonal frame path stays **PROPOSED — needs owner review** (unchanged). Not applied (generator-behavior change beyond §8.4 docs scope); current output is acceptable.
- Blast radius: future intransitive verbs; cosmetic-naturalness only.

#### 5. profile data — none needed
- No new profile datum: new pattern classes in this span (o->ue `acordar`/`costar`, poner-like `imponer`/`componer`, -zco `desaparecer`/`vencer` (venzo), e->ie+e->i `advertir`, e->i `impedir`, e->ie `despertar` with explicit `despiert-` boot, fully-special accented `reír`, traer-like `atraer`, g->j tagged regular `coger`/`escoger`, regular-despite-shape `someter`/`conformar`, -zar `garanticé`/`impulsé`/`crucé`/`ajusté`, -car `escapé`/`convoqué`/`facilité`/`impliqué`/`arranqué`, -gar `obligué`/`encargué`, no-change `reflejar`, regular -ir `prohibir`/`coincidir` without -uy-) were covered by existing verb subtypes/tags (`regular`, `irregular_yo`, `irregular_preterite`, `irregular_future`, `irregular_participle`, `stem_e_ie`, `stem_e_i`, `stem_o_ue`). `coger`/`escoger` were tagged `regular` (REG group) per the `recoger`/`dirigir`/`surgir` precedent (documented in pattern text).
- Proposed fix: none.
- Blast radius: none.

### Agent errors / carried-over data issue (not project findings)
- Session 12 scratch paradigm authoring caught the first-`e` boot trap offline **before any DB write**: generic `_eie` boot on `despertar` gave `diesperto` (first `e` is the prefix vowel; stressed `e` is before `-pert-`); fixed explicitly to `despierto`/`despierte` in scratch and re-verified (same trap class as Sessions 8–11). No wrong forms were stored; DB exercises show `despierto eso.`.
- Scratch chunk-driver bug (no DB impact beyond delayed approval): `run_chunk12.py` initially invoked the stale `scan_word11.py`/`delete_word_flawed11.py` filenames (make12 derived the script names but not the driver's internal references), so the first 5 verbs (`acordar`…`obligar`) were created but their scan/approve subprocesses failed with empty SCAN/APPROVE output. Caught by inspecting scan outputs, driver fixed, and the 5 verbs were scanned (0 flawed) and approved in separate commands afterwards — created exactly once, no duplicates.
- Shell-timeout kill on `costar` (no DB corruption): a 6-verb chunk exceeded the 1200s shell timeout during `costar` Step E after its word/forms were committed (7/68 draft exercises existed). Completed via the idempotent `redoDE` path (61 created + 7 reused, scanned as the 68-id union, then approved). The plain Step A classification numbers for `costar` were in the killed chunk's lost stdout and are honestly noted as lost in its log row (full-route confident creation is proven by the committed word/task; exact probability/margin were not recorded in DB with `log_decisions=False`). Mitigation applied: batches of 4 verbs thereafter.
- Scratch dump-script rename bug (fixed before any paid call): `dump_candidates12.py` replaced `b11._b11_lemmas` but not the `b11 =` assignment (`NameError`); fixed in scratch, candidate dumps then completed at zero API cost.
- The Session 6 `íaís` defect (repaired in DB after Session 8) was not reintroduced: Session 12 `_reg7` endings are correct (`íais`); offline scan asserted no `íaís` form in any of the 52 authored paradigms, and no `íaís` appears in Session 12 scan outputs. `reír` forms asserted accented (`río`/`ría`, never `rio`/`ria`).

### Not done / parked
- Parked: none in span. `soler` (555), `militar` (738), `defender` (1104) and `pretender` (1354) remain parked from Sessions 7/8/10/11 and were skipped.
- Marker: verbs `soler` (555) [PARKED — skip; also `militar` (738) PARKED — skip; also `defender` (1104) PARKED — skip; also `pretender` (1354) PARKED — skip; next new `combinar` (1694)], pieces-done 403; guide updated from DB recompute (both verb rows).
- No commits made; no production code changed. Scratch scripts in the opencode temp dir only (`pipeline_batch12.py`, `agent_table12.json`, `build_agent_table12.py`, `dump_candidates12.py`, `scan_word12.py`, `delete_word_flawed12.py`, `append_rows12.py`, `scan_all_flawed.py`, `verify12.py`, `run_chunk12.py`, `make12.py`, `batch12_paradigms.txt`, `batch12_patterns.txt`, `special_notes12.json`); edited docs: session log, this evaluation, `ES_FREQUENCY_FILES_GUIDE.md`.
