# Noun pilot session — 2026-12-30

Pilot: ~10 nouns (owner request) to probe problems + exercise volume for the noun type,
starting at the guide resume marker `año` (42). Classification + suitability = project
decider (default, `decider=None`, `log_decisions=False` in Step A per instruction §3);
generative callables (lemmatizer=identity, pattern, translator, forms, sentences) authored
by this agent session in scratch `noun_pilot.py` (opencode temp dir, outside production
code). Owner wording this session ("you decide most of the things but classification is up
to decider model") read as the §1 generative/decider split — suitability stays on the paid
decider, no agent-suitability exception invoked.

Forms convention (mesa/luz precedent, verified in DB): example-row rules store the target's
own form in the label-matching row else position 0, `""` elsewhere.

| lemma | file+rank | route | category (probability, status) | subtype/tags | translation | paradigms (rules, forms, missing) | exercises (drafts created, approved) | final state | notes |
|---|---|---|---|---|---|---|---|---|---|
| año | es-frequency-2026-nouns.tsv rank 42 | full | noun (0.98, confident, margin 0.96; language target 1.0) | regular | year | 4 rules: 2 complete, 2 blocked_no_rows; 2 forms created (años Formation of Noun Plurals pos0, año Quantifiers pos0; "" other example rows); missing 0 | 10 created + 10 approved (2 flawed lowercase-start sentenceGapChoice drafts from first pass left unapproved after regen; 1 triple error) | pieces complete, task `partial` (normal) | Step A 6.5s (18 candidates: 11 accept/3 review/4 skip; first probeA differed 12 accept — decider variance). Sampled in separate step ("El año pasa hoy." after fix) before approving only created ids. |
| vez | rank 49 | full | noun (0.99, confident, margin 0.97 after gloss retry; plain 0.82 review margin 0.74; language target 1.0) | plural_es | time, occasion | 3 rules: 2 complete, 1 blocked_no_rows; 2 forms (veces z->c); missing 0 | 3 created + 3 approved (1 triple error) | pieces complete | Plain review -> gloss retry "time, occasion (noun)" per §3 -> confident. Only 4 accept/18 candidates (vs cosa 15) — atypical-ending thinness, see evaluation. |
| día | rank 59 | full | noun (0.99, confident, margin 0.97; language target 1.0) | gender_exception | day | 4 rules: 2 complete, 2 blocked_no_rows; 2 forms (días); missing 0 | 7 created + 7 approved (1 triple error) | pieces complete | Was EXISTS_STUB; Gender Exceptions blueprint accepted as designed. |
| parte | rank 62 | PARKED at Step A | — (lookup resolved to verb partir; stored verb classification reused) | — | — | — | — | parked | EXISTS_AS_FORM derailment: suitability ran 148 VERB candidates (36.4s paid) before slug guard parked pre-confirm. No request parameter rescues it. 28% of first 100 nouns AS_FORM — evaluation PROPOSED. |
| tiempo | rank 69 | full | noun (1.0, confident, margin 0.96; language target 1.0) | uncountable | time; weather | 5 rules: 2 complete, 3 blocked_no_rows; 2 forms first pass + 1 retry (Quantifiers label row tiempo pos2); missing 0 | 12 created + 12 approved (1 triple error after retry) | pieces complete | Was EXISTS_STUB. First pass Quantifiers error `no form for rows ['tiempo']` — label-match row needs form there (convention fixed, one retry). |
| cosa | rank 79 | full | noun (0.93, confident, margin 0.88; language target 1.0) | regular | thing | 6 rules: 2 complete, 4 blocked_no_rows; 2 forms; missing 0 | 14 created + 14 approved (1 triple error) | pieces complete | Highest accept (15/18). |
| vida | rank 81 | full | noun (0.97, confident, margin 0.94; language target 0.99) | regular | life | 5 rules: 2 complete, 3 blocked_no_rows; 2 forms; missing 0 | 10 created + 10 approved (1 triple error) | pieces complete | — |
| persona | rank 87 | full | noun (0.95, confident, margin 0.87; language target 0.98) | regular | person | 4 rules: 2 complete, 2 blocked_no_rows; 2 forms; missing 0 | 9 created + 9 approved (1 triple error) | pieces complete | — |
| forma | rank 90 | PARKED at Step A | — (lookup resolved to verb formar) | — | — | — | — | parked | AS_FORM derailment (148 verb candidates, 98 accept wasted) parked pre-confirm. |
| trabajo | rank 91 | full | noun (0.99, confident, margin 0.96; language target 1.0) | regular | work, job | 5 rules: 2 complete, 3 blocked_no_rows; 2 forms; missing 0 | 11 created + 11 approved (1 triple error) | pieces complete | Was EXISTS_STUB. Linked count 42 via other words' sentences containing token trabajo — only my 11 ids approved. |
| lugar | rank 93 | full | noun (0.99, confident, margin 0.97; language target 1.0) | plural_es | place | 3 rules: 2 complete, 1 blocked_no_rows; 2 forms (lugares); missing 0 | 8 created + 8 approved (1 triple error) | pieces complete | Was EXISTS_STUB. |
| momento | rank 105 | full | noun (0.94, confident, margin 0.90; language target 0.99) | regular | moment | 5 rules: 2 complete, 3 blocked_no_rows; 2 forms; missing 0 | 10 created + 10 approved (1 triple error) | pieces complete | 10th completed noun. |

Pilot totals: 12 attempted (10 completed, 2 parked AS_FORM), 94 exercises created+approved
(año 10, vez 3, día 7, tiempo 12, cosa 14, vida 10, persona 9, trabajo 11, lugar 8, momento 10).
Every completed word lost exactly 1 triple to the same variantSelection example-row error.
Step A ~6-7s/word (18 candidates) vs verbs ~40-60s (~150-250 candidates).

## Owner feedback round — sentence variation (same evening)

Owner inspected `año`: only one sentence ("El año pasa hoy.") behind both approved
sentenceGapChoice exercises, and the 4 translationSpelling exercises are identical
(`year -> año`). Root causes verified in DB/code: (1) pilot generator dispatched on
lemma only, ignoring `rule_name` (both triples got the same frame); (2) writer makes
one exercise per (rule, step, blueprint) triple, so same-rule-different-step
duplicates are structural; (3) scalar sentenceGapChoice forces target = singular
lemma verbatim (`exercise_writer.py:1567`), so plural/quantifier prompt sentences
("Los años pasan", "Muchos años") are not generatable through that blueprint.

Fix applied to all 10 pilot nouns: two extra Step E rounds (B, C) with rule-dispatched
distinct frames (definite/indefinite/demonstrative articles, pasa/es bueno/empieza/
camina/veo/tengo verbs, mucho/poco with tiempo). Each round created new
content-hash-distinct sentenceGapChoice exercises (B: 18, C: 18), sampled in a
separate step (all grammatical), then approved by explicit id. Result per word:
3 sentence frames per sentence-bearing rule (6 approved sentenceGapChoice exercises
for 2-rule words, 4 distinct sentences as round A shared one frame across rules;
3/3 distinct for 1-rule words vez/lugar). Pilot exercise total now 94 + 36 = 130
approved. Remaining structural duplication (translationSpelling/Match identical
across steps; plural prompt sentences impossible) is PROPOSED in the evaluation
addendum — needs blueprint/writer changes, owner review.

## Plural round — owner-directed (same evening)

Template: Formation of Noun Plurals bp2 `sentenceTransformation` added (v3, backup
saved). All 10 pilot nouns re-run Step A (decider accepted the new candidate in
every case), confirm, ensure with plural-in-every-row for Formation, Step E filtered
to bp2 only: 1 exercise/word created, 6 plural sentences each (definite/indefinite/
muchos/pocos + 2 variants), sampled separate step (all grammatical), approved.
Pilot approved total now 94 + 36 (rounds B/C) + 10 (plural) = 140 exercises.
Explorer occurrences for año: 14 (incl. plural sentences; 2 lowercase flawed drafts
from round A remain unapproved).

## Batch 2 — all remaining DB nouns (owner-directed, same evening)

Scope: 36 pending noun stubs present in DB + mesa/luz (manual-path completions).
Same treatment as pilot: full pipeline (round A), variation rounds B/C
(sentenceGapChoice), plural blueprint round. wordTransformation creations from the
every-row Formation convention are NOT approved (left draft, see evaluation addendum 3).

## Batch 2 results (all other DB nouns)

36 pending stubs run full pipeline (round A) + variation rounds B/C + plural
blueprint (bp2 already accepted at round A for most; agua/paciencia/suerte decider
put bp2 in review twice - no plural exercise, bands captured exactly).
mesa/luz: plural + B/C + A rounds applied to their manual-path completions.
Sampling caught and fixed one flaw before approval: agua frames used "La agua"
(generic fallback) - corrected to "El agua" (stressed-a feminine), regenerated.

Approved noun-rule exercises per word (final DB verification):
agua 10, alumno 14, amigo 14, café 13, casa 15, chico 14, clase 12, coche 12,
cuidado 13, escuela 14, estudiante 1 (ST only - decider accepted 2 triples total),
hotel 9, idea 12, jabon 11, libro 16, mercado 14, musica 13, noche 9,
paciencia 8 (translation kinds only - no sentence blueprint accepted),
parque 9, pasajero 15, profe 1 (ST only, same thinness), profesora 12,
respuesta 14, reunion 6, suerte 9 (translation kinds only), tendero 10,
tienda 14, tren 11, vendedor 5, viaje 13, viajero 14, mesa 17, luz 9.
Pilot 10 unchanged. wordTransformation drafts from every-row Formation convention
left unapproved throughout batch 2.

PARKED (still pending stubs, 0 forms):
- calma: stored stub classification noun 0.96 but margin 0.09 (review) - gloss retry
  reproduced identical probabilities (stored verdict reused, authoritative per §3).
- camino: stored classification noun 0.125 top / margin 0.065 review - same reuse.
- espanol: stored classification review 0.58 / margin 0.146 - same reuse.
- favor: language_check target 0.04-0.05 (English-identical) even after gloss retry
  (noun prob rose 0.49 -> 0.86 but language check stayed native_suspected) - stopped_language.
Unparking requires an admin reclassification path for stored stubs (PROPOSED in evaluation).

## Variety rounds D-G (owner-directed, same evening)

Owner flagged that frames were identical across words (only the noun changed:
"es bueno hoy/mañana" everywhere). Added hash-parameterized variety rounds D-G
for all 44 completed nouns: seed(lemma|round|rule-family) picks adjective
(bueno/malo/nuevo/viejo/feo/bonito/dificil/normal...), structure (es/fue/sera,
Hay, Veo, demonstrative, negation) and timeframe (hoy, ayer, la semana pasada,
en un mes, el ano que viene, hace mucho tiempo, ultimamente, a veces...).
Each round sampled in a separate step (all grammatical; one capitalization flaw
in first D attempt for ano caught+regenerated), approved by kind filter
(sentenceGapChoice only). New stub tokens created along the way (semana, mes,
ultimamente, nuevo, etc.) as owner accepted. Approved noun-rule exercises:
505 -> 790 (sentenceGapChoice 198 -> 468). Plural ST sentences unchanged
(table-kind hash excludes sentence text, so rounds cannot variant them).

## Batch 3 — 100-lemma timing trial (owner assignment, same day)

Timing trial start: 2026-12-30T13:29+02:00 (local clock at first DB preflight).
Assignment: next 100 noun lemmas from `es-frequency-2026-nouns.tsv` in rank order
from the guide resume marker (`parte` 62), DB recompute wins over TSV.
DB pieces-done skip in range (14): tiempo 69, cosa 79, vida 81, persona 87,
trabajo 91, lugar 93, momento 105, amigo 119, casa 123, agua 191, chico 221,
idea 225, libro 227, noche 277.
Assigned list (100, parks count toward the 100): rank 62 `parte` … rank 362
`serie` (exact list emitted from DB recompute at session start; ranges
62–362). Previously parked AS_FORM lemmas (parte 62, forma 90, cuenta 107)
are retried this session under the F1 noun hint (hinted lookup returns
NOT_FOUND), per assignment.
Preflight partition (hinted `lookup_word`, noun category id, zero decider
spend): complete 0 / stub 3 (`mes` 166 stored noun confident margin 0.97,
`semana` 215 stored noun confident margin 0.98, `favor` 359 noun stub task) /
classifiable (NOT_FOUND) 97. Unhinted AS_FORM would have parked 27 of these.
Decider = paid project decider only (`decider=None`); no agent-suitability
exception. Generative data authored up front in one persistent scratch
script in the opencode temp dir (see §8 evaluation for path). One
`make_stub_classifier` instance for the whole batch.

Checkpoint at 50 assigned lemmas: pending (rows appended below as words finish).

### Batch 3 checkpoint 1 (first 50 assigned, ranks 62-235)

| lemma | file+rank | route | category (probability, status) | subtype/tags | translation | paradigms (rules, forms, missing) | exercises (drafts created, approved) | final state | notes |
|---|---|---|---|---|---|---|---|---|---|
| parte | rank 62 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:31:36.073963 end 2026-12-30T13:31:46.988584 stepA 8.4s total 10.9s cand {'accept': 7, 'review': 6, 'skip': 5} chosen 7 errs 0 |
| forma | rank 90 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:31:46.993838 end 2026-12-30T13:31:56.802346 stepA 7.4s total 9.8s cand {'accept': 11, 'review': 2, 'skip': 5} chosen 11 errs 0 |
| cuenta | rank 107 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:31:56.812478 end 2026-12-30T13:32:05.907749 stepA 6.5s total 9.1s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| país | rank 109 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:32:05.914117 end 2026-12-30T13:32:14.653572 stepA 6.8s total 8.7s cand {'accept': 6, 'review': 7, 'skip': 5} chosen 6 errs 0 |
| mundo | rank 110 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:32:14.663238 end 2026-12-30T13:32:24.392007 stepA 7.7s total 9.7s cand {'accept': 9, 'review': 5, 'skip': 4} chosen 9 errs 0 |
| caso | rank 111 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:32:24.397224 end 2026-12-30T13:32:33.714090 stepA 7.0s total 9.3s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| tipo | rank 120 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:32:33.718373 end 2026-12-30T13:32:42.791176 stepA 6.9s total 9.1s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| hora | rank 126 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:32:42.795884 end 2026-12-30T13:32:52.257391 stepA 6.9s total 9.5s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| hecho | rank 127 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:32:52.261273 end 2026-12-30T13:33:01.159637 stepA 6.8s total 8.9s cand {'accept': 7, 'review': 4, 'skip': 7} chosen 7 errs 0 |
| problema | rank 133 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 20, approved 19 (junk draft 1) | approved | start 2026-12-30T13:33:01.171687 end 2026-12-30T13:33:11.380114 stepA 7.9s total 10.2s cand {'accept': 7, 'review': 6, 'skip': 6} chosen 7 errs 0 |
| gente | rank 134 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 7, approved 6 (junk draft 1) | approved | start 2026-12-30T13:33:11.386395 end 2026-12-30T13:33:22.688834 stepA 10.1s total 11.3s cand {'accept': 3, 'review': 8, 'skip': 7} chosen 3 errs 0 |
| servicio | rank 135 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:33:22.694116 end 2026-12-30T13:33:31.923879 stepA 6.5s total 9.2s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| sistema | rank 139 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 14, approved 13 (junk draft 1) | approved | start 2026-12-30T13:33:31.941135 end 2026-12-30T13:33:41.321856 stepA 7.4s total 9.4s cand {'accept': 7, 'review': 6, 'skip': 5} chosen 7 errs 0 |
| verdad | rank 142 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:33:41.329488 end 2026-12-30T13:33:49.872007 stepA 6.2s total 8.5s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| punto | rank 143 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:33:49.879310 end 2026-12-30T13:33:58.030823 stepA 5.8s total 8.2s cand {'accept': 11, 'review': 2, 'skip': 5} chosen 11 errs 0 |
| primera | rank 144 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 13, approved 12 (junk draft 1) | approved | start 2026-12-30T13:33:58.034463 end 2026-12-30T13:34:07.331348 stepA 6.8s total 9.3s cand {'accept': 4, 'review': 4, 'skip': 10} chosen 4 errs 0 |
| ciudad | rank 145 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:34:07.346654 end 2026-12-30T13:34:17.516400 stepA 7.8s total 10.2s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| niño | rank 147 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:34:17.522394 end 2026-12-30T13:34:28.600557 stepA 6.9s total 11.1s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| mujer | rank 148 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:34:28.621841 end 2026-12-30T13:34:38.047172 stepA 7.6s total 9.4s cand {'accept': 8, 'review': 4, 'skip': 6} chosen 8 errs 0 |
| debe | rank 149 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 1 missing 0 | created 6, approved 5 (junk draft 1) | approved | start 2026-12-30T13:34:38.054230 end 2026-12-30T13:34:46.164904 stepA 7.2s total 8.1s cand {'accept': 2, 'review': 8, 'skip': 8} chosen 2 errs 0 |
| nombre | rank 153 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 9, approved 8 (junk draft 1) | approved | start 2026-12-30T13:34:46.170495 end 2026-12-30T13:34:56.167345 stepA 8.1s total 10.0s cand {'accept': 5, 'review': 7, 'skip': 6} chosen 5 errs 0 |
| equipo | rank 154 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:34:56.178228 end 2026-12-30T13:35:04.970430 stepA 6.5s total 8.8s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| medio | rank 155 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:35:04.976756 end 2026-12-30T13:35:15.188668 stepA 8.0s total 10.2s cand {'accept': 7, 'review': 4, 'skip': 8} chosen 7 errs 0 |
| historia | rank 156 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:35:15.195477 end 2026-12-30T13:35:24.318348 stepA 6.9s total 9.1s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| estado | rank 157 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 14, approved 13 (junk draft 1) | approved | start 2026-12-30T13:35:24.326526 end 2026-12-30T13:35:32.917130 stepA 6.5s total 8.6s cand {'accept': 6, 'review': 6, 'skip': 6} chosen 6 errs 0 |
| grupo | rank 158 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:35:32.925070 end 2026-12-30T13:35:41.387926 stepA 6.2s total 8.5s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| mes | rank 166 | full | noun (1.0, confident, margin 0.97; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 9, approved 8 (junk draft 1) | approved | start 2026-12-30T13:35:41.396461 end 2026-12-30T13:35:51.265949 stepA 7.0s total 9.9s cand {'accept': 7, 'review': 6, 'skip': 5} chosen 7 errs 1 |
| hijo | rank 170 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:35:51.272919 end 2026-12-30T13:36:00.169080 stepA 6.6s total 8.9s cand {'accept': 7, 'review': 5, 'skip': 6} chosen 7 errs 0 |
| manera | rank 173 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:36:00.175487 end 2026-12-30T13:36:09.602400 stepA 7.1s total 9.4s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| hombre | rank 182 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:36:09.607341 end 2026-12-30T13:36:18.969861 stepA 7.7s total 9.4s cand {'accept': 8, 'review': 6, 'skip': 4} chosen 8 errs 0 |
| fin | rank 185 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 6, approved 6 (junk draft 0) | approved | start 2026-12-30T13:36:18.976833 end 2026-12-30T13:36:27.301862 stepA 7.1s total 8.3s cand {'accept': 3, 'review': 9, 'skip': 6} chosen 3 errs 0 |
| familia | rank 189 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:36:27.312358 end 2026-12-30T13:36:36.542709 stepA 7.1s total 9.2s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| embargo | rank 190 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 6, approved 6 (junk draft 0) | approved | start 2026-12-30T13:36:36.550384 end 2026-12-30T13:36:44.483979 stepA 7.0s total 7.9s cand {'accept': 2, 'review': 11, 'skip': 5} chosen 2 errs 0 |
| tema | rank 192 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:36:44.492041 end 2026-12-30T13:36:54.550269 stepA 7.9s total 10.1s cand {'accept': 9, 'review': 4, 'skip': 6} chosen 9 errs 0 |
| gobierno | rank 196 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:36:54.556853 end 2026-12-30T13:37:03.838381 stepA 6.3s total 9.3s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| juego | rank 198 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:37:03.845197 end 2026-12-30T13:37:12.736615 stepA 6.5s total 8.9s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| lado | rank 200 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:37:12.744909 end 2026-12-30T13:37:21.371857 stepA 6.5s total 8.6s cand {'accept': 9, 'review': 4, 'skip': 5} chosen 9 errs 0 |
| política | rank 203 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:37:21.379619 end 2026-12-30T13:37:29.996678 stepA 6.3s total 8.6s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| final | rank 204 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 9, approved 8 (junk draft 1) | approved | start 2026-12-30T13:37:30.005982 end 2026-12-30T13:37:39.036074 stepA 7.4s total 9.0s cand {'accept': 6, 'review': 4, 'skip': 8} chosen 6 errs 0 |
| ejemplo | rank 206 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:37:39.042880 end 2026-12-30T13:37:48.123623 stepA 6.8s total 9.1s cand {'accept': 7, 'review': 6, 'skip': 5} chosen 7 errs 0 |
| mano | rank 207 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:37:48.131407 end 2026-12-30T13:37:57.061072 stepA 7.0s total 8.9s cand {'accept': 9, 'review': 5, 'skip': 4} chosen 9 errs 0 |
| semana | rank 215 | full | noun (1.0, confident, margin 0.98; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:37:57.067557 end 2026-12-30T13:38:06.883335 stepA 6.7s total 9.8s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| estudio | rank 218 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:38:06.890773 end 2026-12-30T13:38:16.570645 stepA 6.6s total 9.7s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| través | rank 220 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 1 missing 0 | created 1, approved 0 (junk draft 1) | approved | start 2026-12-30T13:38:16.579449 end 2026-12-30T13:38:25.179320 stepA 8.0s total 8.6s cand {'accept': 1, 'review': 9, 'skip': 10} chosen 1 errs 0 |
| información | rank 226 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 15, approved 14 (junk draft 1) | approved | start 2026-12-30T13:38:25.189005 end 2026-12-30T13:38:35.159186 stepA 7.5s total 10.0s cand {'accept': 7, 'review': 6, 'skip': 5} chosen 7 errs 0 |
| zona | rank 228 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:38:35.174191 end 2026-12-30T13:38:44.714275 stepA 7.2s total 9.5s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| pasado | rank 231 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 3 missing 0 | created 14, approved 13 (junk draft 1) | approved | start 2026-12-30T13:38:44.728592 end 2026-12-30T13:38:53.168853 stepA 6.8s total 8.4s cand {'accept': 5, 'review': 6, 'skip': 7} chosen 5 errs 0 |
| cambio | rank 232 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:38:53.188467 end 2026-12-30T13:39:01.905208 stepA 6.7s total 8.7s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| acuerdo | rank 233 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 4 missing 0 | created 16, approved 15 (junk draft 1) | approved | start 2026-12-30T13:39:01.918954 end 2026-12-30T13:39:11.272403 stepA 7.0s total 9.4s cand {'accept': 9, 'review': 2, 'skip': 7} chosen 9 errs 0 |
| nivel | rank 235 | full | noun (None, None, margin None; attempts 1) |  | (see DATA) | rules 2 missing 0 | created 10, approved 9 (junk draft 1) | approved | start 2026-12-30T13:39:11.285142 end 2026-12-30T13:39:21.648283 stepA 8.5s total 10.4s cand {'accept': 7, 'review': 5, 'skip': 6} chosen 7 errs 0 |

Checkpoint timing (first 50): sum per-word pipeline seconds = 465s (7.8 min); median per-word 9.2s. Session wall from first preflight (13:29) to checkpoint approval (~13:44) includes authoring/offline asserts. Parks so far: 0. Thin/junk-only: través (1 accept = Formation wordTransformation junk kind, 0 approved). SentenceGapChoice scalar rounds initially all failed (generator options missing) — fixed in scratch (options=[lemma, plural]) and repaired via sentrounds; ST bp2 rounds required row_label in seed (skeleton cap) — fixed. All other triples created.

### Batch 3 second half (assigned 51-100, ranks 237-362)

| lemma | file+rank | route | category (probability, status) | subtype/tags | translation | paradigms (rules, forms, missing) | exercises (drafts created, approved) | final state | notes |
|---|---|---|---|---|---|---|---|---|---|
| programa | rank 237 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:44:41.780397 end 2026-12-30T13:44:53.648956 stepA 7.6s total 11.9s cand {'accept': 9, 'review': 4, 'skip': 5} chosen 9 errs 0 |
| personal | rank 239 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 2 missing 0 | created 8, approved 7 (junk 1) | approved | start 2026-12-30T13:44:53.655420 end 2026-12-30T13:45:03.182602 stepA 7.2s total 9.5s cand {'accept': 4, 'review': 6, 'skip': 8} chosen 4 errs 0 |
| presidente | rank 241 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 9, approved 8 (junk 1) | approved | start 2026-12-30T13:45:03.188614 end 2026-12-30T13:45:12.623160 stepA 6.8s total 9.4s cand {'accept': 6, 'review': 5, 'skip': 7} chosen 6 errs 0 |
| obra | rank 243 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:45:12.629021 end 2026-12-30T13:45:23.372566 stepA 7.1s total 10.7s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| número | rank 245 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 10, approved 9 (junk 1) | approved | start 2026-12-30T13:45:23.376880 end 2026-12-30T13:45:33.339432 stepA 7.0s total 10.0s cand {'accept': 10, 'review': 1, 'skip': 7} chosen 10 errs 0 |
| pregunta | rank 249 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:45:33.344393 end 2026-12-30T13:45:43.610507 stepA 6.9s total 10.3s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| centro | rank 250 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:45:43.616376 end 2026-12-30T13:45:54.314601 stepA 7.5s total 10.7s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| paso | rank 252 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:45:54.321630 end 2026-12-30T13:46:05.465303 stepA 7.8s total 11.1s cand {'accept': 9, 'review': 4, 'skip': 5} chosen 9 errs 0 |
| dato | rank 255 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:46:05.474200 end 2026-12-30T13:46:15.859650 stepA 7.1s total 10.4s cand {'accept': 11, 'review': 1, 'skip': 6} chosen 11 errs 0 |
| padre | rank 258 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 2 missing 0 | created 9, approved 8 (junk 1) | approved | start 2026-12-30T13:46:15.864679 end 2026-12-30T13:46:25.581427 stepA 7.2s total 9.7s cand {'accept': 8, 'review': 2, 'skip': 8} chosen 8 errs 0 |
| uso | rank 263 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:46:25.587224 end 2026-12-30T13:46:35.687344 stepA 7.3s total 10.1s cand {'accept': 7, 'review': 4, 'skip': 7} chosen 7 errs 0 |
| experiencia | rank 264 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 10, approved 9 (junk 1) | approved | start 2026-12-30T13:46:35.692168 end 2026-12-30T13:46:45.892398 stepA 7.3s total 10.2s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| partido | rank 266 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:46:45.897435 end 2026-12-30T13:46:55.860516 stepA 6.7s total 10.0s cand {'accept': 8, 'review': 4, 'skip': 6} chosen 8 errs 0 |
| empresa | rank 270 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:46:55.866773 end 2026-12-30T13:47:05.881803 stepA 6.9s total 10.0s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| producto | rank 279 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:47:05.899733 end 2026-12-30T13:47:16.736953 stepA 7.6s total 10.8s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| palabra | rank 280 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:47:16.741504 end 2026-12-30T13:47:25.838134 stepA 6.1s total 9.1s cand {'accept': 11, 'review': 2, 'skip': 5} chosen 11 errs 0 |
| minuto | rank 282 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:47:25.842630 end 2026-12-30T13:47:35.477718 stepA 6.5s total 9.6s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| resultado | rank 286 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:47:35.482614 end 2026-12-30T13:47:44.884016 stepA 6.3s total 9.4s cand {'accept': 11, 'review': 0, 'skip': 7} chosen 11 errs 0 |
| pasa | rank 287 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:47:44.888893 end 2026-12-30T13:47:54.619662 stepA 6.9s total 9.7s cand {'accept': 7, 'review': 7, 'skip': 4} chosen 7 errs 0 |
| precio | rank 290 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:47:54.625180 end 2026-12-30T13:48:04.467911 stepA 6.8s total 9.8s cand {'accept': 10, 'review': 2, 'skip': 6} chosen 10 errs 0 |
| proyecto | rank 291 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:48:04.473427 end 2026-12-30T13:48:16.495007 stepA 7.7s total 12.0s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| calidad | rank 292 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:48:16.501969 end 2026-12-30T13:48:28.104289 stepA 8.2s total 11.6s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| color | rank 293 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:48:28.113465 end 2026-12-30T13:48:38.489468 stepA 7.4s total 10.4s cand {'accept': 10, 'review': 5, 'skip': 3} chosen 10 errs 0 |
| desarrollo | rank 295 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:48:38.494763 end 2026-12-30T13:48:48.591285 stepA 7.1s total 10.1s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| imagen | rank 300 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 2 missing 0 | created 9, approved 8 (junk 1) | approved | start 2026-12-30T13:48:48.600029 end 2026-12-30T13:48:58.332121 stepA 7.4s total 9.7s cand {'accept': 7, 'review': 7, 'skip': 4} chosen 7 errs 0 |
| amor | rank 302 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:48:58.338887 end 2026-12-30T13:49:08.468229 stepA 6.9s total 10.1s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| frente | rank 310 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 2 missing 0 | created 8, approved 7 (junk 1) | approved | start 2026-12-30T13:49:08.474870 end 2026-12-30T13:49:18.525669 stepA 7.7s total 10.1s cand {'accept': 5, 'review': 7, 'skip': 7} chosen 5 errs 0 |
| sitio | rank 311 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:49:18.531665 end 2026-12-30T13:49:29.956350 stepA 7.6s total 11.4s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| actividad | rank 312 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:49:29.963170 end 2026-12-30T13:49:39.647457 stepA 6.6s total 9.7s cand {'accept': 10, 'review': 5, 'skip': 3} chosen 10 errs 0 |
| base | rank 313 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 10, approved 9 (junk 1) | approved | start 2026-12-30T13:49:39.652919 end 2026-12-30T13:49:49.323582 stepA 6.9s total 9.7s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| proceso | rank 320 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:49:49.328928 end 2026-12-30T13:49:58.648201 stepA 6.5s total 9.3s cand {'accept': 9, 'review': 5, 'skip': 4} chosen 9 errs 0 |
| cuerpo | rank 324 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:49:58.653828 end 2026-12-30T13:50:07.875823 stepA 6.0s total 9.2s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| usuario | rank 327 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 9, approved 8 (junk 1) | approved | start 2026-12-30T13:50:07.882351 end 2026-12-30T13:50:19.093480 stepA 8.8s total 11.2s cand {'accept': 6, 'review': 7, 'skip': 5} chosen 6 errs 0 |
| pueblo | rank 333 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:50:19.104155 end 2026-12-30T13:50:28.140435 stepA 6.3s total 9.0s cand {'accept': 10, 'review': 4, 'skip': 4} chosen 10 errs 0 |
| ayuda | rank 334 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:50:28.146123 end 2026-12-30T13:50:37.174323 stepA 6.1s total 9.0s cand {'accept': 11, 'review': 2, 'skip': 5} chosen 11 errs 0 |
| modelo | rank 335 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:50:37.180124 end 2026-12-30T13:50:48.222608 stepA 6.2s total 11.0s cand {'accept': 10, 'review': 2, 'skip': 6} chosen 10 errs 0 |
| dicho | rank 338 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 11, approved 10 (junk 1) | approved | start 2026-12-30T13:50:48.228866 end 2026-12-30T13:50:58.386222 stepA 7.6s total 10.2s cand {'accept': 5, 'review': 6, 'skip': 7} chosen 5 errs 0 |
| organización | rank 339 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:50:58.395425 end 2026-12-30T13:51:07.729223 stepA 6.6s total 9.3s cand {'accept': 8, 'review': 6, 'skip': 4} chosen 8 errs 0 |
| joven | rank 341 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 1 missing 0 | created 4, approved 3 (junk 1) | approved | start 2026-12-30T13:51:07.734219 end 2026-12-30T13:51:16.909751 stepA 8.2s total 9.2s cand {'accept': 2, 'review': 9, 'skip': 7} chosen 2 errs 0 |
| tarde | rank 342 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 2 missing 0 | created 9, approved 8 (junk 1) | approved | start 2026-12-30T13:51:16.915241 end 2026-12-30T13:51:26.240771 stepA 6.6s total 9.3s cand {'accept': 9, 'review': 4, 'skip': 5} chosen 9 errs 0 |
| línea | rank 344 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:51:26.251712 end 2026-12-30T13:51:36.001950 stepA 6.3s total 9.8s cand {'accept': 11, 'review': 2, 'skip': 5} chosen 11 errs 0 |
| fuerza | rank 346 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:51:36.008540 end 2026-12-30T13:51:46.533202 stepA 6.9s total 10.5s cand {'accept': 11, 'review': 3, 'skip': 4} chosen 11 errs 0 |
| realidad | rank 349 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:51:46.541181 end 2026-12-30T13:51:57.550329 stepA 7.4s total 11.0s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| comentario | rank 350 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:51:57.564137 end 2026-12-30T13:52:08.190529 stepA 7.8s total 10.6s cand {'accept': 10, 'review': 3, 'skip': 5} chosen 10 errs 0 |
| área | rank 354 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 1 missing 0 | created 7, approved 6 (junk 1) | approved | start 2026-12-30T13:52:08.197778 end 2026-12-30T13:52:18.538059 stepA 8.4s total 10.3s cand {'accept': 3, 'review': 11, 'skip': 4} chosen 3 errs 0 |
| principio | rank 355 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 3 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:52:18.545748 end 2026-12-30T13:52:27.717274 stepA 6.2s total 9.2s cand {'accept': 10, 'review': 2, 'skip': 6} chosen 10 errs 0 |
| opción | rank 356 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 12, approved 11 (junk 1) | approved | start 2026-12-30T13:52:27.723560 end 2026-12-30T13:52:38.180195 stepA 7.1s total 10.5s cand {'accept': 8, 'review': 5, 'skip': 5} chosen 8 errs 0 |
| modo | rank 357 | full | noun (None, None, margin None; attempts 1, lang None) |  |  | rules 4 missing 0 | created 13, approved 12 (junk 1) | approved | start 2026-12-30T13:52:38.234091 end 2026-12-30T13:52:49.969131 stepA 7.2s total 11.7s cand {'accept': 11, 'review': 0, 'skip': 7} chosen 11 errs 0 |
| favor | rank 359 | PARKED | noun (0.5, review, margin 0.16999999999999998; attempts 2, lang native_suspected) |  |  | rules None missing None | created 0, approved None (junk 0) | parked | start 2026-12-30T13:52:49.975803 end 2026-12-30T13:53:09.246483 stepA 19.3s total 19.3s gloss_retry:stopped_language |
| serie | rank 362 | PARKED | noun (None, None, margin None; attempts 1, lang None) |  |  | rules None missing None | created 0, approved None (junk 0) | parked | start 2026-12-30T13:53:09.266250 end 2026-12-30T13:53:15.483739 stepA 6.2s total 6.2s no_accepts |

Batch 3 totals: 100 assigned, 98 completed (drafts created + approved; través approved-0 junk-only and embargo 0-forms are inside this count as completed-with-gaps, see checkpoint note), parks 2 (favor stopped_language after gloss retry; serie no_accepts). Median per-word pipeline time (completed) 9.7s = 0.16 min/noun machine time; session wall 13:29-13:54 (~25 min) incl. authoring, preflight, samples, approvals = ~0.25 min/noun wall. Exercises created 1224, approved 1128 (Formation wordTransformation bp0 junk drafts left draft: 1/word).

Variety audit (DB, this session's created ids): 98 approved words, median 22 distinct sentence skeletons/word, min 0 (través, junk-only), max count of any single skeleton_hash = 2 (cap respected; 0 words >2). Thin-sentence words: joven 3 distinct, gente/debe/fin/embargo 5 each (few sentence triples accepted by bands).

Post-session improvements (owner-approved, same day): Formation bp0
excluded from suitability (template script applied, idempotent);
confirm `completion_gaps` warnings + test; `recompute_resume_markers.py`
(verified nouns 137 / marker embargo 190); sentence-generator options
contract documented in `sentence_generation.py`; noun pattern guidance
enriched in profile JSON + dev DB. Full suite: 1090 passed. Details in
the evaluation addendum. Nothing committed.
