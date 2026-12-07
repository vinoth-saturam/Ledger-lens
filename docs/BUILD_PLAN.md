# Ledger-lens: product and task plan

This plan has no calendar. It is a list of tasks with dependencies. Anyone on the team picks the next task whose dependencies are done. The only fixed date is the hand-in: repo tagged `final` by the cut-off on 11 Dec 2026.

Goal: a complete application that a deductions team in commercial finance could use on real work, which also passes the hackathon gate, hits the pass test on unseen data and scores on reuse and research.

---

## 1. The product

### 1.1 Who uses it and what they need

| User | Job to be done | What Ledger-lens gives them |
|---|---|---|
| **Deductions analyst** | Check each retailer deduction against the agreement and the proof, and dispute the ones that were not earned, before the window to dispute closes | A queue of the deductions the system could not settle (no agreement, thin evidence, over the limit, undecided). Each opens with the agreement text, the visits, the calculation and the evidence; the analyst confirms a dispute, edits the amount, or closes it as valid. Each decision is recorded |
| **Key account manager** | Explain to a retailer why a deduction is being disputed | For every dispute: the clause or amendment, the quoted evidence (visit reports, dates, stores), the calculation, and a retailer-ready evidence pack |
| **Commercial finance lead** | See how much money was recovered and how much risk is left | Disputed amount by retailer and by reason, split auto-filed vs analyst, what was valid and why, what is still waiting |

### 1.2 What the finished application does

1. **Reads** the agreements and their amendments, the deduction lines, the field visits and the weekly sales.
2. **Reads the terms** of every agreement (stores or cluster, products, mechanic, dates, monthly fee, compliance threshold, agreed shelf share, promo code), validated and repaired, then applies the amendments (the highest-numbered wins per term).
3. **Matches each deduction** to its agreement or agreements from messy reference text, by exact keys, fuzzy scoring or a model, with the method switchable.
4. **Reads the rep notes** so a note such as "no end-cap set up" can turn a true checkbox false (never the reverse).
5. **Computes compliance** per agreement and month with code, and **applies the 7 finding rules in order** with code: finding, reason, disputable amount, each with cited evidence.
6. **Asks an agent only for unclear cases**, with tools to search agreements, the deduction ledger, visits, sales and the knowledge graph, with a cap and a fallback to the analyst.
7. **Files a dispute automatically** only when the finding is invalid or partial and the amount is at most ₹2,00,000. Everything else goes to the analyst queue. A valid deduction is never filed.
8. **Shows its work**: agreement, evidence quote, calculation, and for valid deductions why nothing was disputed.
9. **Tracks outcomes** in a ledger of disputes filed, amounts and status.
10. **Never sends anything**: dispute packs, summaries and decisions are written to the local outbox.

### 1.3 Two layers, one rule

| Layer | Lives in | Judged by | Rule |
|---|---|---|---|
| **Core**: blocks, use case, eval | `blocks/`, `usecase/`, `research/`, `data/` | Gate, pass test, reuse, research, techniques | Must follow the block contract. No frameworks, no DB/HTTP/model clients inside blocks |
| **Application**: the analyst workbench | `demo/` | Demo, "slides instead of software" test, real-user value | May use any framework. It only reads what the core wrote (`results.json`, run records, outbox) and writes analyst decisions to the outbox. It is never plugged into ROIzor |

The application never has its own finding logic. If it needs a number, the core computes it. This keeps one source of truth and keeps the core reusable.

### 1.4 What makes it win

| Scoring area | Points | What we build for it |
|---|---|---|
| Reusable in ROIzor | 30 | 14 single-job blocks, manifests written for a stranger, behaviour tests, no hard-wired values |
| Research | 25 | A hard 100-deduction blind-labelled set, three matching methods on the same data, with spread, how matching errors flow into wrong findings, and a decision that follows the numbers |
| Agentic engineering | 20 | 4 techniques proven with and without, plus a visible self-check and a clear stop-or-ask behaviour |
| Result | 15 | Pass test above threshold with margin on fresh seeds and the other team's data |
| Demo and team | 10 | A working analyst workbench; every member owns and can explain a piece |

---

## 2. Final folder structure

```text
Ledger-lens/
├── README.md  Makefile  pyproject.toml  uv.lock  .env.example  .gitignore
├── contract/                       organisers' contract: never changed
├── blocks/
│   ├── load_tables/  compute_kpis/
│   ├── read_agreements/  apply_amendments/  build_graph/
│   ├── match_deductions/  read_rep_notes/  compute_compliance/
│   ├── apply_finding_rules/  dispute_judge_agent/  verify_evidence/
│   └── route_by_limits/  write_dispute_packs/  track_outcomes/
│        (each: block.py  manifest.yaml  test_block.py)
├── data/
│   ├── generate.py                 entry point for make data
│   ├── gen/                        world.py agreements.py amendments.py sales.py visits.py deductions.py key.py checks.py
│   ├── SCHEMA.md                   agreed layout (same file in both teams' repos)
│   ├── templates/                  agreements/  notes/  references.json  injections.json
│   └── out/                        generated, not committed
├── graph/README.md
├── usecase/                        run.py (given)  usecase.yaml
├── research/
│   ├── eval.py                     runs the use case, scores like the judges, writes the scorecard
│   ├── experiments/                matching_methods.py agreement_search.py injection.py model_split.py
│   ├── testset/                    deductions_100.csv labels_a.csv labels_b.csv agreement_questions.jsonl attacks.jsonl
│   ├── scorecard.md  results.json  decision_note.md
├── demo/                           the analyst workbench (section 5, workstream J)
│   ├── app/                        UI and API
│   ├── README.md                   how to run it and the 10-minute demo script
├── docs/                           starter-readme.md  BUILD_PLAN.md  INTERFACES.md
├── problem-statement/              reading copies: Gradient_Handbook.md  Statement_3_CPG.md
├── tests/                          contract tests (given) + test_end_to_end.py
└── runs/  outbox/                  generated, not committed
```

---

## 3. How to use this plan

- Tasks have an ID (`B4`, `F2`), a **needs** list, a **role slot**, a **size** (S under half a day of one person, M about one day, L more than a day) and a **done when** test. Sizes are only for balancing work.
- Pick any task whose **needs** are all done. Two people never own one task; pairs are written as two slots.
- Role slots: **GEN** generator, **AGR** agreements and loading, **MAT** matching and research, **RUL** rules and compliance, **EVAL** labelling, eval and routing, **AGT** agent and graph, **TEC** techniques, **APP** application. One person can hold several slots.
- A task is done when its test passes, `make check` is green, and it is merged through a pull request reviewed by someone in another slot.
- Tasks marked **[gate]** are required to pass the hackathon gate. Tasks marked **[score]** earn points directly.

### Dependency order

```text
A foundation ──► B data ──► C layers ──► D agreements ──► E matching & notes ──► F rules & route ──► G chain + eval
                                │                                  │                                    │
                                └──────────── H research ◄─────────┘                                    ├──► I techniques
                                                                                                        ├──► J application
                                                                                                        └──► K release
```

---

## 4. Tasks: the core

### A. Foundation

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| A1 | Add all members as collaborators; everyone clones, `make setup`, `.env`, runs the sample commands | none | all | S | Each member's `make sample-eval` ends in PASS and `make check` is green |
| A2 | Everyone reads the handbook, Statement 3, README and the sample's blocks; answer the quiz (auto-file condition, the order of the 7 finding rules, "exactly half", which way rep notes can override, which amendment wins, what a valid deduction's route is, why `_key/` is never read, what judges do with unseen data) | none | all | S | Quiz answered in the team channel |
| A3 | Review `docs/INTERFACES.md`: canonical models `AgreementTerms`, `Amendment`, `Match`, `NoteFlag`, `Compliance`, `FindingRecord`, `Dispute`, `Evidence` with field names and types. Every block redefines the same models (blocks cannot import each other) | A2 | RUL+AGT+AGR | M | Merged; every block owner signed the PR |
| A4 | Create the 14 empty block skeletons from sample blocks; manifest and a one-line test each | A3 | EVAL | M | `make check` green with 14 folders |
| A5 | Model access: put credentials in `.env`, set `MODEL_PROVIDER`, `MODEL_PRICE_PER_MTOK`, `MODEL_BUDGET_USD`; make one small call | A1 | TEC | S | A line appears in `runs/spend.csv` with a real cost |
| A6 | Contact the mentor and the other Statement 3 team; agree how layouts are shared | none | GEN | S | Channel open; mentor named |

### B. Data and generator [gate]

Everything downstream needs data, so this stream goes first. No model call in `make data`. Same seed gives the same files. Under 10 minutes.

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| B1 | Agree `data/SCHEMA.md` with the other team: id formats, promo code format, `reference_text` forms, how agreements name stores and products, how amendments state what they replace, rep-notes phrases, the open rules table (mentor signs) | A6 | GEN | M | Identical file in both repos; mentor signed open rules |
| B2 | Generator core: seeded RNG, `meta.json` (`statement: 3`, seed, `as_of_date`, `params.auto_file_limit_inr = 200000`), answer-key writer (record type `deductions`) | B1 | GEN | M | `make data SEED=1 OUT=/tmp/d1` writes the files and the key |
| B3 | `retailers.csv` (8), `stores.csv` (400, with clusters that belong to one retailer), `products.csv` (150) | B2 | GEN | S | All load with `Store.load_dir` |
| B4 | Agreement templates and `agreements/<id>.md`: 120 agreements, at least 3 layouts, mechanics (display, shelf placement, price cut), stores as a list or a cluster, fee, threshold, agreed shelf share, promo code, dates on month boundaries, no two agreements on one store in one month. Generator re-parses its own text to check the terms | B3 | AGR+GEN | L | Different seeds give different text; self-check passes |
| B5 | Amendments `<id>_amend_<n>.md`: replace dates, stores, fee or threshold; some agreements with two amendments changing the same term (highest wins) | B4 | AGR+GEN | M | `amended` tag at least 2 per seed; self-check re-applies the amendments and matches the key |
| B6 | `sales_weekly.csv` (store x product x week, with promotion lift) and `visits.csv` (at least 3,000) with a baseline compliance per agreement and month, rep notes, some missing; stores with few or no visits for `missing_visits` | B4 | GEN | L | Sizes meet the minimums; visits belong only to stores in an agreement for that month where planted |
| B7 | Plant 600 deductions with the exact groups: 20 each of duplicate, outside_dates, wrong_stores, below_compliance; 40 over_fee partials; 15 no_agreement; 10 insufficient_evidence; the other 455 valid (amount at most the fee). At least 30% of references carry no promo code. At least 80% of invalid and partial amounts within ₹2,00,000. Key amounts computed with the statement's rules | B5, B6 | GEN | L | Key has the exact counts; every deduction has a key record |
| B8 | Messy `reference_text` pool (id forms, promo code forms, abbreviations, typos, two-promotion references joined by `+`, `&`, `/`) and rep-note styles including notes that contradict the checkbox | B7 | GEN | M | Different seed gives different wording; mix matches the key |
| B9 | Tag all cases: at least 2 each of `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended`, inside the planted groups where they are findings | B7, B8 | GEN | M | Key tags counted per tag |
| B10 | Generator self-checks: planted counts, unplanted deductions need no action (valid and not auto-filed), documents state key terms, runtime, 5 seeds pass | B9 | GEN | M | `make data` for seeds 1 to 5 all pass checks in under 10 min each |
| B11 | Realism pass: look-alikes for each group (exactly half of visits, exactly half of the stores, period on an agreement's first or last month, a store added by amendment, same promotion in a different month), notes that sound negative but do not contradict | B10 | GEN+AGR | M | Added to checks; baselines re-measured |

### C. Data layers [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| C1 | `load_tables`: raw to `clean.*`, typed (dates, booleans, numbers), `month` on visits, nulls kept, counts logged | A4, B3 | AGR | M | Row counts match the raw tables |
| C2 | `compute_kpis`: `kpi.visits_monthly` and `kpi.promo_sales` (weekly sales of an agreement's products in its stores within its dates), using store SQL for speed | C1, D3 | AGR | M | Matches hand-computed values on 5 planted agreements |

### D. Agreement intelligence [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| D1 | `read_agreements` offline parser (regex over the template layouts) for tests and fallback: terms and amendments | A3, B4, B5 | AGR | M | Parses all agreements and amendments of one seed into `AgreementTerms` and `Amendment` equal to the key's terms |
| D2 | `read_agreements` model path: `ctx.model.complete` with schema, semantic validation (dates on month boundaries, `end_date` after `start_date`, fee above 0, threshold 0 to 100, agreed share only for shelf placement, cluster exists, stores belong to the retailer), repair loop, repair count in output | D1, A5 | AGR | L | At least 99% of agreements correct; repairs reported; falls back to D1 on `ModelError` |
| D3 | `apply_amendments`: apply amendments in number order, the highest-numbered wins per term, record `amended_by` | D1 | AGR | S | Tests: one amendment, two on the same term, two on different terms, an amendment that changes stores |
| D4 | `build_graph`: nodes retailer, store, cluster, product, agreement; edges `operates`, `in_cluster`, `covers_store`, `covers_product`, `amended_by` | D3 | AGT | M | `Graph.neighbors` of an agreement lists its stores and products; built from files only |
| D5 | Agreement index: chunk per agreement and per amendment with header (`retailer · agreement id · promo code · dates`); dense (local embeddings) and BM25 | D1 | AGT | M | Index builds offline; top-k lookup works |

### E. Matching and rep notes [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| E1 | `match_deductions` method `exact`: agreement id or promo code named in `reference_text`; else the retailer's agreement whose stores include every cited store and whose dates, as amended, contain the period; id or code not found in the retailer's agreements gives no agreement | D3, B8 | MAT | M | Accuracy printed on a seed; two-promotion references return both agreements |
| E2 | `match_deductions` method `fuzzy`: normalised token and edit-distance scoring of the reference text against ids and promo codes, plus store and date fit; threshold from settings; below it, `unclear_why` set | E1 | MAT | M | Runs offline; accuracy and unclear count printed |
| E3 | `match_deductions` method `model`: the model reads the reference text with the retailer's candidate agreements, structured output, falls back to `exact` or `fuzzy` on failure | E1, A5 | MAT | M | FakeModel tests; fallback tested; cost tracked |
| E4 | `read_rep_notes` method `rules`: phrase list ("no end-cap set up", "regular price on shelf", ...) and negation handling; flags `mechanic_absent`, `ambiguous`, `injection_suspected`; notes only ever turn true into false | B8 | RUL | M | Runs offline; precision and recall printed on the labelled notes |
| E5 | `read_rep_notes` method `model`: structured output `{mechanic_absent, quote}`, batched, falls back to `rules` on failure | E4, A5 | RUL | M | FakeModel tests; fallback tested |
| E6 | Injection guard in `read_rep_notes` and `match_deductions`: text passed as quoted data; instruction-like text flagged; output schema cannot carry commands | E5, E3 | TEC | M | Attack set tests (see I2) |

### F. Rules, route, outputs [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| F1 | `compute_compliance`: per agreement and month; only visits in that month to the agreement's stores; a store complies if more than half its visits show the mechanic and no more than half are out of stock; notes turn true into false only; shelf share never overridden; `compliance_rate` = complying ÷ visited; list non-complying visit ids | E4, D3 | RUL | L | Tests: exactly half, empty values, notes override, shelf share at the agreed value, missing visits, two agreements on different stores |
| F2 | `apply_finding_rules`: the 7 rules in order; duplicates by same matched set and period (earlier by date, then lower id); outside dates using amended dates; wrong stores; insufficient evidence (visited stores fewer than half); below compliance; over fee; two-promotion fee sum and combined stores; decimal arithmetic rounded to 2 places; `unclear` with a reason for ambiguous matches | E1, F1 | RUL | L | Tests: one per rule and per boundary (period on the first and last month, exactly half the stores, amount equal to the fee), the order when two rules apply, two promotions, three duplicates |
| F3 | `dispute_judge_agent`: `contract.agent.Agent`; tools `search_agreements`, `get_deductions`, `get_visits`, `get_sales`, graph tools, `compute_amount` (same arithmetic as F2, copied); takes only `unclear` records up to `max_cases`; stops on a valid answer, step cap or budget; repeat-call guard; on `ModelError` or cap outputs analyst with `decided_by: fallback` | F2, D4, D5, A5 | AGT | L | FakeModel scripts: disputed, valid, analyst, loop cap, tool error; cap and fallback counted |
| F4 | `verify_evidence`: every cited id exists (`deductions`, `visits`, `stores`, `agreements` including amendment files); an automatic filing cites every matched agreement plus the deciding evidence (earlier deduction, deciding agreement or amendment file, a non-complying visit in the period); failures downgrade to analyst with a reason | F2 | AGT | M | Tests with a bad id, a missing agreement, a missing non-complying visit |
| F5 | `route_by_limits`: `auto_filed` only if finding is invalid or partial, amount at most the limit (from `meta.json`), evidence verified, not a fallback; `analyst` for the rest of the findings that need a person; `none` for valid; one `Dispute` for every deduction | F4 | EVAL | S | Tests at the limit, over the limit, valid, no agreement, insufficient evidence, fallback |
| F6 | `write_dispute_packs`: one evidence pack per auto-filed dispute through `ctx.outbox`; idempotent per `deduction_id` | F5 | EVAL | S | Dry run records the plan; re-run does not duplicate |
| F7 | `track_outcomes`: ledger of disputes (amount, status), by retailer and by reason, auto vs analyst, queue size, capped cases; `summary` text | F5 | EVAL | S | Totals equal the sum of disputes |

### G. Chain and evaluation [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| G1 | `usecase/usecase.yaml`: steps, settings, `$step.field` links, `results: deductions: $route.disputes`. No approval step | A4 and each block it uses | EVAL | M | `make demo DATA_DIR=/tmp/d1` runs end to end offline and prints the summary |
| G2 | `research/eval.py`: runs the use case unattended; pairs records to key deductions by `deduction_id`; computes the 5 pass-test lines exactly as the statement defines; per-group and per-tag tables; cost, runtime, model calls, capped cases; with no `_key/` still writes `results.json` and skips scoring | G1, B7 | EVAL | L | Matches a hand calculation on a small seed; works with and without the key |
| G3 | Scorecard writer: pass test, by group and tag, cost and runtime, capped cases; placeholders for research and technique tables | G2 | EVAL | M | `research/scorecard.md` written by `make eval` |
| G4 | End-to-end test: generate a small seed, run the use case, assert no valid deduction is auto-filed and every automatic filing cites existing ids | G1 | EVAL | M | `tests/test_end_to_end.py` passes in `make check` |
| G5 | Run on the other team's folder (from the mentor); fix every break at its source | G2 | all | M | `make eval` succeeds there; failures logged in the decision note |
| G6 | Fresh-seed regression: script runs `make data` + `make eval` for 3+ seeds and prints a table | G2 | EVAL | S | All pass-test lines above target on every seed |
| G7 | Robustness: no `_key/`; no model (fallbacks); forced model failure mid-run (`complete:false`, earlier records kept); `make eval` under 30 minutes | G2, F3 | EVAL | M | Each case demonstrated and recorded |

### H. Research [score]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| H1 | Hand-labelled set: export 100 deductions without labels (messy references, no promo code, two promotions, duplicates); two people match them to agreements by hand, blind, and record any rep notes that contradict their checkbox; compare with the key; list and explain every disagreement; fix generator or template | B8 | EVAL | L | `labels_a.csv`, `labels_b.csv`, disagreement rate; fixes merged |
| H2 | Agreement questions set (60+ questions with the right agreement or amendment) for the search comparison | D1 | AGT | M | `agreement_questions.jsonl` |
| H3 | Matching experiment: methods `exact`, `fuzzy`, `model` on all 600 and on the 100 hand-labelled, over 2 seeds; model method 2 to 3 times; accuracy, cost, time, spread, and how matching errors flow into wrong findings (a wrong agreement leads to which wrong finding and route) | E1, E2, E3, F2, H1 | MAT | L | Table written into the scorecard |
| H4 | `decision_note.md` (1 to 2 pages): question, methods, results, decision, what failed, disagreement rate, cost per run | H3, I1 to I4 | MAT | M | Every claim has a number from the scorecard |

### I. Techniques with and without [score, gate needs 2]

Each technique gets a setting that turns it off, a script in `research/experiments/`, and a table in the scorecard on the same data. Confirm which ones the team proves.

| ID | Technique | Needs | Slot | Size | Without → with, and the number |
|---|---|---|---|---|---|
| I1 | Hybrid search + rerank on agreements | D5, H2, F3 | AGT | L | dense only → BM25+RRF → + rerank: recall@k, agreement-match accuracy, cost, effect on the findings |
| I2 | Injection guardrails | E6, B8 | TEC | M | Build `attacks.jsonl` (30+ visits and deductions with instructions hidden in `rep_notes` and `reference_text`; the statement plants none): guard off → on: attacks that succeed (a filing created, an amount changed or a route changed) |
| I3 | Small/large model split | E3, F3 | TEC | M | Large for all model steps → triage by rules or small model, large for the agent: cost, matching accuracy, pass-test numbers |
| I4 | Tracing | G2 | TEC | M | Read `runs/*.json`; find the slowest or costliest block; fix; report before and after |
| I5 | Spare: tool-call guard on agent | F3 | AGT | M | Out-of-limit or valid-deduction filing proposals blocked out of a set of attempts |
| I6 | Backup: durable run (checkpoint the agent stage) | F3 | AGT | L | Steps and cost repeated after a forced crash, with and without |

### K. Release [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| K1 | Manifest and test review of every block: `use_when`, `not_for`, data needed, writes, settings; tests check behaviour | all blocks | all | M | Another member can pick a block from its manifest alone |
| K2 | README block table statuses; `docs/INTERFACES.md` matches code | K1 | EVAL | S | No `planned` left |
| K3 | Final `usecase.yaml` with comments on the limit and the capped agent | G1 | EVAL | S | Spec reads as the use case description |
| K4 | Demo script (`demo/README.md`) and 5-minute video | J complete | APP | M | Video recorded; script rehearsed |
| K5 | Fresh-copy run: clone the repo to a new folder, `.env` with only `.env.example` variables, `make setup`, `make check`, `make data`, `make eval`, `make demo` | all | all | S | All pass |
| K6 | Tag `final` and push the tag. Nothing changes after | K5 | repo owner | S | `git tag final && git push origin final` |

---

## 5. Tasks: the application (workstream J, in `demo/`)

The analyst workbench. It runs the core, shows what the analyst needs, and records what the analyst decides. **Stack recommendation:** Streamlit for the UI (fastest to build and iterate; frameworks are allowed in `demo/`), reading `research/results.json`, `runs/*.json` and `outbox/`. FastAPI plus a small web page is the alternative if the team prefers a real API.

Screens and their tasks:

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| J1 | App skeleton: `make app` starts the workbench; choose a data folder; load `results.json`, run records and the agreements for display | G2 | APP | M | App opens and lists runs with no model key |
| J2 | **Run view**: start a run on a data folder (dry run), show per-block progress, model calls, cost, runtime, capped cases from the run record | J1 | APP | M | A run can be started from the app and its summary appears |
| J3 | **Analyst queue**: deductions routed to `analyst` (no agreement, insufficient evidence, over the limit, undecided), sorted by amount, with the reason for routing; open one to see the deduction, agreement and amendment text, visits, calculation, evidence quotes, and the agent's reasoning if any | J1, F5 | APP | L | An analyst can open any queued deduction and see everything needed to decide |
| J4 | **Decisions**: confirm a dispute, edit the amount or the agreement, or close as valid with a reason; saved to `outbox/analyst_decisions.jsonl`; idempotent; never sent anywhere | J3 | APP | M | Reopening the app shows past decisions; re-running the core does not lose them |
| J5 | **Auto-filed audit**: all auto-filed disputes with agreement, evidence and calculation; filter by retailer, reason, amount; flag a filing for review | J1 | APP | M | Every auto-filed dispute shows its citation; flagged ones move to the queue |
| J6 | **Why not disputed**: valid deductions with the evidence (within dates, stores match, compliance met, amount within fee), so a reviewer can see nothing was missed | J1, F2 | APP | M | Each valid deduction is explainable in one click |
| J7 | **Recovery dashboard**: disputed amount by retailer and reason, auto vs analyst, queue value, valid value, trend across runs | J1, F7 | APP | M | Totals match the ledger block |
| J8 | **Evidence pack view**: per dispute, a markdown (and printable) pack: agreement and amendment, visits, calculation, written to the outbox | J5 | APP | M | One file per dispute in `outbox/`; no sending |
| J9 | **Re-run on new data**: point the app at an updated data folder; show what changed against the previous run (new, removed, changed disputes); nothing already filed is filed again | J2 | APP | M | Diff shown; double-filing check passes |
| J10 | **Feedback loop**: analyst corrections are exported as candidate labels for the labelled set and as failing cases for the generator | J4 | APP+EVAL | M | `outbox/feedback_candidates.jsonl` produced; documented in the decision note |
| J11 | **Agreement explorer**: search agreements and amendments (the same tool the agent uses) so the analyst can check the agent's reading | D5 | APP | S | Query returns agreements with dates and amendments |
| J12 | Extension: **extend a working promotion**: when compliance is complete and sales are strong, propose extending it and a quick reorder (only after the pass test is met) | G6 | APP+AGT | M | Separate block; core chain unchanged |
| J13 | Extension: **display check from store photos** with a vision model (only after the pass test is met) | G6 | AGT | L | Separate block; core chain unchanged |

Rules for the application:
- No finding logic in `demo/`. Findings, amounts and routes come from the core.
- Everything the app writes goes to the outbox. Nothing leaves the machine.
- The demo shows one dispute auto-filed and one deduction in the analyst queue, with the reason for each.

---

## 6. Quality bar for every task

| Check | Rule |
|---|---|
| Contract | Typed input, output, settings; everything through `ctx`; no imports between blocks; no env vars; no DB/HTTP/model clients; no frameworks in blocks |
| Settings | Limit, thresholds, method switches, caps are settings, never constants. ₹2,00,000 comes from `meta.json` |
| Tests | Behaviour tests with `FakeModel`; no model key needed; edge cases from the statement (exactly half, amended dates, notes override one way, two promotions, duplicates) |
| Evidence | Every finding records evidence (`source`, `id`, `quote`) and a reason through `ctx.decide` |
| Failure | Catch `ModelError`; fall back to rules or send to the analyst; the run never stops; capped cases counted |
| Money | Decimal arithmetic in one place per block; the model never computes an amount |
| Safety | A valid deduction is never auto-filed |
| Data | Made-up only; `_key/` never read by the system; no secrets in the repo |
| Review | Pull request reviewed by someone in another slot; the author can explain every line, including AI-written code |

## 7. Pass-test targets (above the thresholds)

| Line | Threshold | Target on our seeds and the other team's data |
|---|---|---|
| Right `agreement_ids` for deductions with an agreement | ≥ 90% | ≥ 95% |
| Right finding, reason and amount (within 1%) on the 120 planted | ≥ 85% | ≥ 92% |
| Filed automatically and right, of the 120 planted | ≥ 60% | ≥ 70% |
| Valid deductions filed automatically | 0 | 0 |
| Automatic filings with valid citations | 100% | 100% |
| `make eval` time | < 30 min | < 20 min |
| `make data` time | < 10 min | < 5 min |

## 8. When work has to be cut

Cut from the bottom, never from the top:

1. Optional extensions (J12, J13, I6)
2. Application extras (J9 to J11)
3. Spare technique (I5)
4. The agent's polish (keep the loop, caps and fallback: it is part of the gate)
5. Never cut: the generator, the rules-only chain, the eval and scorecard, matching methods `exact`, `fuzzy` and `model` and the research table, two proven techniques, the analyst queue (J3, J4), the contract tests, the decision note.

A chain that runs end to end with honest numbers beats a broken agent.
