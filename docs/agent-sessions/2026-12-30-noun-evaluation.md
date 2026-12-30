# Noun pilot evaluation — 2026-12-30

End-of-session evaluation per instruction §8 for the noun pilot
(`2026-12-30-noun-session.md`): 12 attempted (10 completed, 2 parked), all in rank
order from the guide marker `año` (42). Sample re-verification (§8.1): all 10 words
re-assessed post-approval — translation present, assignments 3–6, forms 2 (tiempo 3),
`missing=[]`, lookup `EXISTS_STUB` only via the normal open `partial` task (same as
verbs; guide pieces-done ignores open tasks). One exercise + all prompt sentences
inspected per word in a separate step before approval.

## Headline answer: exercise volume

**Thin — but cheap.** 94 exercises created+approved across 10 nouns (avg 9.4/word;
range 3–14) vs verbs' ~40–100/word. Composition (this session's created ids):
translationMatch 26, translationSpelling 34, sentenceGapChoice 18, wordTransformation
10, translationChoice 6; variantSelection 0 (every word lost that 1 triple, see F2).
Qualitatively thinner than the count suggests:

- Only **1 unique prompt sentence per word** (18 sentenceGapChoice exercises share 10
  sentences; the same generated sentence is reused across the 2 rules). Verbs get a
  distinct sentence per form-cell.
- Duplication across lesson steps: e.g. cosa's 14 = 5 translationMatch + 5
  translationSpelling of the same word under different steps of the same rules.
- Only 2 stored forms per word (singular/plural in example-row rules) vs ~60–90/verb.

Offsetting: Step A ~6–7s/word (18 candidates, 3–15 accept) vs verbs ~40–60s
(150–250 candidates); whole word ≈8s of pipeline time. All 10 pilot words finished
in less wall time than ~2 verbs. Whether 9.4 mostly-match/spell exercises per noun is
"enough" is an owner/product call — mechanically the noun blueprint set
(11 rules, mostly translation kinds) cannot produce verb-like volume. Options in F2/F5.

## Findings (bucketed per §8.2)

### F1 — code — AS_FORM derailment blocks ~28% of nouns (PROPOSED — needs owner review)

Evidence: `parte` (62) and `forma` (90) parked. Lookup resolves the noun lemma to an
existing verb (`partir`/`formar`) via as-form match; `run_word_ingestion_events`
reuses that word's slug/stored classification (`services/word_ingestion_run.py:135-169`)
and runs the verb suitability report — 148 candidates, 96–98 accept, ~36s of paid
calls — before a post-run slug guard can park. No request parameter rescues it:
`resolve_typed_word`'s as-form step ignores `word_category_id`/`sense_hint`
(`services/word_lookup.py:348-356`), and the run's slug precedence gives the matched
base word priority over the request hint. Prevalence (DB lookup, first 100 nouns):
**28 EXISTS_AS_FORM** (parte, forma, cuenta, caso, hecho, debe, nombre, equipo,
medio, estado, tema, gobierno, estudio, pasado, cambio, acuerdo, programa, pregunta,
centro, paso, uso, partido, resultado, pasa, proyecto, desarrollo, base, proceso),
17 EXISTS_STUB, 55 NOT_FOUND. Note several are not verb homographs a human would
classify as verbs (`nombre`, `equipo`, `base`) — they merely coincide with a stored
verb form.

Proposed fix (not implemented, §8.4): in `_lookup`, when `word_category_id` is supplied
and no exact row matches in that category, do not resolve as-form to a different
category — return NOT_FOUND (lemma resolution then classifies the typed lemma, decider
still decides, gloss retry available for true homographs). Needs a reproducing test
(typed `parte` + noun category id → NOT_FOUND/classify, not partir) + full suite.
Cheaper interim mitigation already applied to the instruction (instruction bucket):
stop consuming the run generator at the lookup stage when outcome is EXISTS_AS_FORM
from another category, avoiding the paid wrong-category suitability.
Blast radius: lookup is shared (UI typed-word path too) — category-hinted lookups
change behavior for any AS_FORM collision; unhinted path unchanged.

### F2 — code — Quantifiers variantSelection structurally impossible for nouns (PROPOSED)

Evidence: every completed word lost exactly 1 triple:
`variantSelection on example-row blueprint for '<w>' has a single target row`
(`services/exercise_writer.py:1100-1104`). The Quantifiers blueprint expects ≥2 target
rows to sample distractors; noun example-row targeting yields exactly 1. This is
fail-closed by design, so it costs one guaranteed error + log noise per noun, forever.
Proposed (owner review): either mark that blueprint `exclude_from_suitability`
(metadata precedent: the hubiera sentenceTransformation blueprint, instruction §3F)
so the decider never accepts an unwritable triple, or teach the writer to sample
distractor rows from other lexemes' forms. The metadata route is smaller. Blast
radius: template data only (suitability exclusion) vs writer behavior change.

### F3 — instruction — noun gaps in §3 (APPLIED this session, instruction bucket)

Evidence: (a) Step D's "own form in every row" convention is wrong for noun
example-row rules — `tiempo` first pass errored `no form for rows ['tiempo']` at
Step E because the label-matching row (pos2) had no form; mesa/luz precedent is
label-match-else-position-0 with `""` elsewhere. (b) No AS_FORM stop condition.
(c) Verb offline assertions (1sg/boot/…) don't translate. Fixes applied directly to
`WORD_PIPELINE_AGENT_INSTRUCTION.md` (§3 Step A STOP list + §3 Step D example-row
paragraph). Blast radius: docs only.

### F4 — prompt/generative — suitability accept variance by ending typicality (observed, no fix)

Evidence: same 18-candidate pool: cosa 15 accept, año 11–12, vez 4 (glossed run).
`vez` facts foreground the z→c plural irregularity; the decider appears to reject
gender-endings/plural blueprints for atypical endings that are in fact teachable
(Formation of Noun Plurals accepted vez). Not clearly a prompt bug — plausibly the
decider correctly judging "typical endings" blueprints unsuitable for vez while also
under-accepting the plural rule. Monitor over a larger batch; if irregular-ending
nouns systematically land ≤5 exercises, revisit facts phrasing (generative side) or
suitability question wording (prompt bucket, owner review). Blast radius if revisited:
pattern-facts authoring convention only.

### F5 — product/profile — sentence coverage per noun is 1 sentence (no code fix proposed)

Evidence: sentence generator is only called for sentenceGapChoice triples (2/word);
both reuse one authored frame → 1 unique sentence/word. Verbs behave differently
because every tense/person cell is a distinct sentence-bearing target. If the owner
wants more sentence practice per noun, the lever is blueprint/template data (more
sentence-bearing noun blueprints or per-rule frames), not the pipeline. Left as a
decision for the owner; pilot frames were deliberately minimal and all sampled
sentences were grammatical ("El año pasa hoy.", "La vez es buena.", "Veo una cosa
hoy." …). One first-pass flaw (lowercase sentence start from my frame tokens) was
caught at sample, regenerated, and the 2 flawed drafts left unapproved (año linked
12 = 10 approved + 2 flawed drafts).

### F6 — no profile-data gaps found

Gender-exception (`día`), plural_es (`vez`, `lugar`), uncountable (`tiempo`) tags all
worked: subtype-filtered blueprints were offered and accepted where expected
(día → Gender Exceptions exercise created). No profile change proposed.

## Applied this session (§8.4 instruction/docs bucket only)

- `WORD_PIPELINE_AGENT_INSTRUCTION.md`: AS_FORM early-stop at lookup stage;
  noun example-row forms convention (label-match else position 0) + noun assertions.
- `ES_FREQUENCY_FILES_GUIDE.md`: noun resume marker recomputed from DB
  (next `parte` 62 PARKED AS_FORM, pieces-done 12).
- Session log `2026-12-30-noun-session.md`.

## PROPOSED — needs owner review (not implemented)

- F1: category-hinted lookup must not as-form-resolve across categories (+ test).
  Unblocks ~28% of the noun file (and any future type whose lemmas collide with
  stored verb forms, e.g. adjectives). Until then noun batches will park every
  AS_FORM lemma encountered — with the new instruction early-stop, each costs ~0s
  instead of ~36s of wrong-category suitability.
- F2: exclude the Quantifiers variantSelection blueprint from suitability, or
  writer-side distractor sampling across lexemes.
- F5 decision: accept ~9 exercises / 1 sentence per noun, or commission more
  sentence-bearing noun blueprints.

No production code changes were made; no commit (§8.5). Scratch: `noun_pilot.py`
(opencode temp dir). Decider usage: classification + suitability on the production
chain throughout; agent-suitability exception not invoked (18 candidates/word made
paid suitability cheap: ~7 batches/word).

## Addendum — owner feedback on sentence variation (2026-12-30)

Trigger: owner inspected `año` — both approved sentenceGapChoice exercises share the
single sentence "El año pasa hoy."; translationSpelling exercises are identical
across steps. Owner direction: multiple sentences per word/exercise area presenting
singular vs plural and varied contexts, for `año` and the other pilot nouns alike.

Verified anatomy (DB dump + writer code):
- F5 was understated: not just 1 sentence/word — the SAME sentence backs both
  sentence-bearing triples because the pilot generator keyed frames by lemma only.
  Generator-side fault, fixed by rule dispatch (same lesson as verb Step D).
- translationSpelling/Match duplicates across steps are writer-structural
  (one exercise per (rule, step, blueprint) triple; content identical because it is
  built from word+translation only). Fixing requires writer dedupe by content
  ignoring step — code bucket, PROPOSED below.
- Plural/quantifier prompt sentences are IMPOSSIBLE in the scalar
  sentenceGapChoice path: expected target is always the singular lemma
  (`exercise_writer.py:1567-1588`); options may contain the plural, and
  wordTransformation practices años/as cell value, but no sentence presents
  "Los años pasan hoy." / "Muchos años pasan hoy." To present plural in a sentence
  needs a blueprint whose expected targets are plural forms (table sentence kinds
  resolve per-cell forms via `_resolve_sentence_segments`) or a writer variant for
  the scalar path — PROPOSED below, owner review (new blueprint = template data;
  writer variant = code).

Applied (generative side only): rounds B+C with per-(lemma × rule) frames for all
10 nouns; 36 new exercises created, sampled separately (all grammatical), approved
by explicit id. Distinct approved prompt sentences per word now: año 4 across 6
exercises (round-A pair still shares), all others 3 per rule-triple set
(vez/lugar 3 sentences / 3 exercises). Instruction §3 Step E gained the
rule-dispatch requirement (instruction bucket, applied).

PROPOSED — needs owner review (not implemented):
- P1: noun sentenceGapChoice variant (or new table-kind blueprint on Formation of
  Noun Plurals / Quantifiers) whose targets are the PLURAL forms, presenting
  "Los años pasan hoy." / "Muchos años…" / "Pocos años…" sentences. Blueprint-only
  route preferred if a table-kind blueprint can carry plural expected targets.
- P2: writer dedupe of item-kind exercises by (kind, rule, content) ignoring
  scenario_step, so identical translationSpelling exercises are not re-created per
  step. Behavior change; needs test.

## Addendum 2 — relationship explorer was hiding the sentences (code, APPLIED)

Owner suspected the dashboard pulls only one sentence. Verified: correct in effect.
`explorer_detail` word view filtered `sentence_segments` rows to this word's tokens
only (`WHERE ss.base_word_id = :word_id OR ...`), then grouped them — every
"Sentence occurrence" rendered as a lone `año` button, although the full template
was in the payload (JS renders segments, not template). Fixed in
`services/exercise_relationship_explorer.py`: first select distinct sentence ids
containing the word (limit 100 sentences, same order), then return ALL segments of
those sentences. Regression test added in
`tests/routers/test_exercise_relationships.py` (full 3-token sentence asserted).
Full suite: 1076 passed, 59 skipped. Live check for `año`: 8 occurrences now render
full sentences (5 distinct approved + duplicates/flawed drafts). Note: server
restart/redeploy needed for the running dashboard to pick this up.

Still absent in DB (owner's plural request stands): no sentence contains `años` as
target — plural exists only as the wordTransformation cell value and as a
sentenceGapChoice option. Presenting "Los años pasan hoy." / "Unos años pasan hoy." /
"Muchos años pasan hoy." / "Pocos años pasan hoy." still needs the P1 blueprint
(table-kind sentence blueprint with plural expected targets) — see addendum 1.
No plural phrases exist in año's translationMatch pairs either (only año/year).

## Addendum 3 — plural presentations implemented (owner-directed, same evening)

Owner pressed the plural request (definite/indefinite/quantifier plural sentences,
first for `año`, then all pilot nouns). Implemented via template data only — no
writer/code change:

- New blueprint index 2 on *Formation of Noun Plurals* (template v2 -> v3, backup in
  scratch): kind `sentenceTransformation`, word_types [noun], 6 example-lexeme rows
  (libro/papel/luz/lunes/canción/joven, same GrammarRuleRows as bp0), kinds
  [sentenceTransformation], shared sentences with one blank per row presenting
  definite (Los/Las), indefinite (Unos/Unas), muchos and pocos frames.
- Forms convention for this rule changed accordingly: plural stored in EVERY row
  (the bp2 table path uses all rows for non-example words; single-row storage makes
  it error incomplete-paradigm). Quantifiers convention unchanged.
- Per word: fresh Step A (decider; stored-classification skip for already-filed
  words handled in scratch), confirm with accept choices (new candidate cand_006
  accepted for año; accepted for all 10), ensure (5 new plural forms each),
  Step E filtered to sentenceTransformation triples only, sampled separately
  (all 60 sentences grammatical, gender agreement correct), approved by id.
  Result per word: 1 approved sentenceTransformation exercise with 6 sentences, e.g.
  año: "Los años pasan hoy." / "Unos años pasan hoy." / "Muchos años pasan hoy." /
  "Pocos años pasan hoy." / "Los años son buenos." / "Unos años son buenos."
  Explorer word view for año now lists 14 occurrences incl. all plural sentences
  (after the Addendum-2 server restart).

Known side-effect / follow-up (PROPOSED, not implemented): with plural stored in
every Formation row, a future normal full run's wordTransformation bp0 triple will
now write a 6-row exercise (all rows = the word's plural, cues = example lexemes)
instead of the previous 1-row version. Pilot runs avoided this by filtering Step E
to sentenceTransformation triples. Consider excluding bp0 from suitability now that
bp2 presents plurals in sentences, or writer-side single-row preference for
example-row wordTransformation. Owner decision.

## Addendum 4 — batch 2: all remaining DB nouns

36 stubs + mesa/luz reworked (see session log). 44/48 noun rows pieces-done with
approved exercises (505 approved noun-rule exercises total incl. pilot).
Findings:
- instruction/code: stored sentence-stub classifications are reused verbatim by the
  run (word_ingestion_run.py:144-154) even when review/low-margin, and the §3 gloss
  retry cannot reclassify them (identical probabilities on retry for calma/camino/
  espanol). Unparking parked stored stubs needs an explicit admin reclassify path
  (existing scripts/reclassify_sentence_stubs.py precedent) - PROPOSED, owner-run.
- decider variance/thinness: estudiante/profe accepted only 2 triples (bp2 ST +
  wordTransformation draft) - common-gender pattern facts may be depressing
  gender-ending blueprint acceptance; paciencia/suerte accepted no sentence
  blueprint at all (bp2 in review band on two independent Step A runs). Bands were
  captured exactly; no re-rolling. Monitor if common-gender/mass nouns systematically
  land sentence-less.
- generative flaw caught at sampling: generic frames gave "La agua" for agua
  (stressed-a feminine takes el); fixed in scratch frames before approval.
  Generic-template risk noted for future batches: article/allomorph exceptions
  need per-lemma frame overrides, not gender-only defaults.

## Batch 3 addendum — 100-lemma timing trial (2026-12-30, ranks 62-362)

Scope per assignment: 100 assigned (ranks 62 `parte` … 362 `serie`, 14
pieces-done skipped in range), paid decider only, F1 hinted Step A, one
persistent scratch script + one stub-classifier instance. Outcome: 98
completed (drafts created, sampled, approved by explicit ids), 2 parked
(`favor` stopped_language after gloss retry; `serie` no_accepts).
Exercises: 1,224 created, 1,128 approved (Formation `wordTransformation`
bp0 junk drafts left unapproved, 1/word). Timing: median 9.7 s/word
machine time; session wall 13:29-13:54 (~25 min incl. authoring,
preflight, two repair passes, samples, approvals) ≈ 0.25 min/noun —
well under the 1-3 min/noun estimate, mostly because frame pools are
authored once and dispatched by hash. Variety audit (DB): median 22
distinct skeletons/word, max single-skeleton count 2 (cap 2 respected,
0 words above), thin exceptions joven (3), gente/debe/fin/embargo (5),
través (0, see F3). §8.1 sample: `parte`/`área`/`programa` re-assessed —
translation present, missing=[], forms 6, normal open `partial` task;
samples from the separate sample step were grammatical with correct
articles (incl. `El área`, `las áreas`, masculine `el tema`).

### F1 (CONFIRMED FIXED — code, previously PROPOSED)
Hinted lookup works as designed: 27 lemmas in range are EXISTS_AS_FORM
unhinted (parte, forma, cuenta, caso, hecho, debe, nombre, equipo,
medio, estado, tema, gobierno, estudio, cambio, acuerdo, programa,
pregunta, centro, paso, uso, partido, resultado, pasa, proyecto,
desarrollo, base, proceso) — all classified fresh as nouns under the
hint; parte/forma/cuenta (parked in the pilot) completed. No wrong-
category suitability spend observed.

### F2 — instruction — sentenceGapChoice `options` contract undocumented (§3 Step E)
Evidence: first-50 round A scalar triples all failed with
"sentenceGapChoice options must be at least two distinct texts including
the target exactly once" (`services/exercise_writer.py:2055`); the
generator must return `options` (pilot precedent in DB: [lemma, plural]),
but §3 Step E's generator schema mentions only `segments`. Fixed in
scratch (options=[target, plural-or-plural+"s"] shuffled by hash) +
`sentrounds` repair pass; no production change. PROPOSED: add the
options requirement to §3 Step E table/signature. Blast radius: docs only.

### F3 — instruction/code — table-cell rounds need `row_label` in generator seed
Evidence: ST bp2 rounds B/C hit the skeleton cap on every first-half word
until the scratch seed included `ctx["row_label"]` (writer passes it per
cell; §3 Step E lists context keys but the round guidance says dispatch
on lemma x rule x round x number — row_label is the per-cell discriminator
for the 6-row ST table). PROPOSED: instruction note to include row_label
(and variation) in the seed for table-kind cells. Blast radius: docs only.

### F4 — code/profile — "completed" words with 0 approvable exercises or 0 forms
Evidence: `través` (1 accept = Formation wordTransformation junk kind ->
0 approved, 0 sentences); `embargo` (2 accepts, neither row-bearing ->
0 forms, missing=["forms"] despite approved exercises). Both were
completed exactly per bands (thin acceptance completes the word) but
never reach pieces-done, so the guide marker sits at `embargo` (190)
with skip notes. PROPOSED (owner review): decide whether such words
should be parked-at-confirm when no non-junk triple / no form-bearing
rule was accepted, or whether pieces-done should count them. Blast
radius: marker/counting semantics only; no band re-rolls proposed.

### F5 — prompt/profile — subtype thinness persists
`serie` (plural_invariable): 0 accept bands of 18 -> parked no_accepts
(captured exactly). `joven` 4 created/3 approved (common gender authored
as masculine frames; pattern facts said so). `favor` still
stopped_language after gloss retry (English-identical; consistent with
batch 2 — stored-stub reclassify code path never engaged because the
stub is legacy/no stored report). Watch-item continuing F4/A4 from the
pilot evaluation; no prompt change proposed this session.

### F6 — instruction (positive) — timing basis updated
Measured: Step A ~7 s/word (18-20 candidates), whole word ~10 s machine,
~0.25 min/noun session wall at 100 scale with pooled frames (authoring
~15 min fixed + ~5 min repairs amortized). The 1-3 min/noun estimate in
*Noun batches at scale* (1) is conservative by ~4-10x once the scratch
framework exists; first-batch fixed costs (options bug, row_label seed)
are now one-time. PROPOSED: update that estimate with this data when
the owner next edits the instruction. No code changes made this session;
nothing committed.

Post-session note (owner follow-up, same day): the instruction-bucket
items F2/F3/F6 and the completed-with-gaps marker rule from F4 were
applied to `WORD_PIPELINE_AGENT_INSTRUCTION.md` (§3 Step E options +
row_label seed; Step A one-time gloss retry; Noun batches (1) measured
timing; Noun batches (7) completed-with-gaps). Code/template/prompt
items remain PROPOSED below in the owner's review queue — not
implemented this session.

### Implemented (owner follow-up, same day — "improve code and prompt the way you see it")

- Template data: `scripts/mark_formation_wordtransformation_excluded.py`
  (dry-run, then `--apply`; prior template sha256[:12]=99bd968fecf1)
  marks Formation of Noun Plurals bp0 `wordTransformation`
  `exclude_from_suitability`. Verified: suitability collection now
  lists it under excluded_blueprint and offers only bp1/bp2 for the rule.
- Code: `services/word_ingestion_confirm.py` — full-mode confirms now
  surface `completion_gaps` (`no_form_bearing_rule_accepted`,
  `only_word_transformation_accepts`) in details + return value;
  regression test `test_confirm_reports_completion_gaps`.
- Code: `scripts/recompute_resume_markers.py` — canonical
  pieces-done (translation + assignments + forms + >=1 approved
  exercise); nouns verified live: 137, marker `embargo` (190), ~11 s.
  Guide definition paragraph unified to the same definition.
- Docstring: `services/sentence_generation.py` return contract per
  kind (options for sentenceGapChoice, wrong_sentences for
  correctError, row_label seeding for table cells).
- Profile/prompt data: noun `pattern_guidance` in
  `data/language-ingestion-profile-es.json` enriched (countability,
  exceptional article behavior, explicit invariable-plural article
  forms; never claim common plural use for mostly-uncountable nouns);
  dev DB profile row updated to match. No decider prompt rewrites.
- Verification: `uv run pytest -q` — 1090 passed, 59 skipped.
  §9 grep over `git diff -- '*.py'`: no language-specific hits.
  Nothing committed.
