# Ledger-lens: product and task plan

This plan has no calendar. It is a list of tasks with dependencies. Anyone on the team picks the next task whose dependencies are done. The only fixed date is the hand-in: repo tagged `final` by the cut-off on 11 Dec 2026.

Goal: a complete application that a 3PL billing team could use on real work, which also passes the hackathon gate, hits the pass test on unseen data and scores on reuse and research.

---

## 1. The product

### 1.1 Who uses it and what they need

| User | Job to be done | What Ledger-lens gives them |
|---|---|---|
| **Billing analyst** | Before billing closes, find every extra service the warehouse did and make sure it is on the invoice, with proof | A queue of proposed lines they can open, check against the clause and the evidence, accept, edit or reject. Each decision is recorded |
| **Account manager** | Explain a surcharge to a client who pushes back | For every line: the clause, the quoted evidence, the calculation. A client-ready summary per client |
| **Billing lead / finance** | See how much revenue was recovered and how much risk is left | Recovered revenue by client and by clause, split auto vs analyst, what was rejected and why |

### 1.2 What the finished application does

1. **Reads** the client's contracts, task logs, dock events, storage records, supervisor notes and the invoice lines already issued.
2. **Turns contracts into rules** (service, unit, rate, free time, minimum, exclusions, dates), validated and repaired, so every charge traces to a clause.
3. **Finds billable events** from task codes, dock overruns, storage overruns and free-text notes, including typos and abbreviations.
4. **Decides and prices each event** with code: right clause for the rate in force, conditions and exclusions, warehouse-fault and already-billed checks, charge = `max(qty × rate, minimum)`.
5. **Asks an agent only for unclear cases**, with tools to search clauses, logs, invoice lines and the knowledge graph, with a cap and a fallback.
6. **Adds a draft invoice line automatically** only when the charge is at most ₹25,000 and exactly one clause matches. Everything else goes to the analyst queue.
7. **Shows its work**: clause, evidence quote, calculation, and for rejected look-alikes the reason ("warehouse fault", "within free time", "excluded client", "already billed").
8. **Reports** recovered revenue by client and clause.
9. **Never sends anything**: invoice lines, summaries and decisions are written to the local outbox.

### 1.3 Two layers, one rule

| Layer | Lives in | Judged by | Rule |
|---|---|---|---|
| **Core**: blocks, use case, eval | `blocks/`, `usecase/`, `research/`, `data/` | Gate, pass test, reuse, research, techniques | Must follow the block contract. No frameworks, no DB/HTTP/model clients inside blocks |
| **Application**: the analyst workbench | `demo/` | Demo, "slides instead of software" test, real-user value | May use any framework. It only reads what the core wrote (`results.json`, run records, outbox) and writes analyst decisions to the outbox. It is never plugged into ROIzor |

The application never has its own billing logic. If it needs a number, the core computes it. This keeps one source of truth and keeps the core reusable.

### 1.4 What makes it win

| Scoring area | Points | What we build for it |
|---|---|---|
| Reusable in ROIzor | 30 | 14 single-job blocks, manifests written for a stranger, behaviour tests, no hard-wired values |
| Research | 25 | A hard 100-note blind-labelled set, three methods on the same data, with spread, and a decision that follows the numbers |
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
│   ├── load_tables/  business_hours_clock/  compute_kpis/
│   ├── contract_to_rules/  build_graph/
│   ├── find_log_events/  read_notes/  link_and_dedupe/
│   ├── price_event/  billing_judge_agent/  verify_evidence/
│   └── route_by_limits/  write_invoice_lines/  recovery_report/
│        (each: block.py  manifest.yaml  test_block.py)
├── data/
│   ├── generate.py                 entry point for make data
│   ├── gen/                        contracts.py tasks.py dock.py storage.py notes.py invoices.py key.py checks.py
│   ├── SCHEMA.md                   agreed layout (same file in both teams' repos)
│   ├── templates/                  contracts/  notes/  abbreviations.json  injections.json
│   └── out/                        generated, not committed
├── graph/README.md
├── usecase/                        run.py (given)  usecase.yaml
├── research/
│   ├── eval.py                     runs the use case, scores like the judges, writes the scorecard
│   ├── experiments/                notes_methods.py clause_search.py injection.py model_split.py
│   ├── testset/                    notes_100.csv labels_a.csv labels_b.csv clause_questions.jsonl attacks.jsonl
│   ├── scorecard.md  results.json  decision_note.md
├── demo/                           the analyst workbench (section 5, workstream J)
│   ├── app/                        UI and API
│   ├── README.md                   how to run it and the 10-minute demo script
├── docs/                           starter-readme.md  BUILD_PLAN.md  INTERFACES.md
├── tests/                          contract tests (given) + test_end_to_end.py
└── runs/  outbox/                  generated, not committed
```

---

## 3. How to use this plan

- Tasks have an ID (`B4`, `F2`), a **needs** list, a **role slot**, a **size** (S under half a day of one person, M about one day, L more than a day) and a **done when** test. Sizes are only for balancing work.
- Pick any task whose **needs** are all done. Two people never own one task; pairs are written as two slots.
- Role slots: **GEN** generator, **CON** contracts, **KPI** time and KPIs, **NOTE** notes and research, **EVAL** labelling and eval, **PRC** pricing and routing, **AGT** agent and graph, **TEC** techniques, **APP** application. One person can hold several slots.
- A task is done when its test passes, `make check` is green, and it is merged through a pull request reviewed by someone in another slot.
- Tasks marked **[gate]** are required to pass the hackathon gate. Tasks marked **[score]** earn points directly.

### Dependency order

```text
A foundation ──► B data ──► C layers ──► D contracts ──► E find events ──► F decide & route ──► G chain + eval
                                │                                          │                       │
                                └──────────── H research ◄─────────────────┘                       ├──► I techniques
                                                                                                   ├──► J application
                                                                                                   └──► K release
```

---

## 4. Tasks: the core

### A. Foundation

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| A1 | Add all members as collaborators; everyone clones, `make setup`, `.env`, runs the sample commands | none | all | S | Each member's `make sample-eval` ends in PASS and `make check` is green |
| A2 | Everyone reads the handbook, Statement 5, README and the sample's blocks; answer the quiz (auto-add condition, charge formula, "already billed", why `_key/` is never read, per-started-hour service, what judges do with unseen data) | none | all | S | Quiz answered in the team channel |
| A3 | Write `docs/INTERFACES.md`: canonical models `ClauseRule`, `Event`, `Decision`, `Line`, `Evidence` with field names and types. Every block redefines the same models (blocks cannot import each other) | A2 | PRC+AGT+KPI | M | Merged; every block owner signed the PR |
| A4 | Create the 14 empty block skeletons from sample blocks; manifest and a one-line test each | A3 | PRC | M | `make check` green with 14 folders |
| A5 | Model access: put credentials in `.env`, set `MODEL_PROVIDER`, `MODEL_PRICE_PER_MTOK`, `MODEL_BUDGET_USD`; make one small call | A1 | TEC | S | A line appears in `runs/spend.csv` with a real cost |
| A6 | Contact the mentor and the other Statement 5 team; agree how layouts are shared | none | GEN | S | Channel open; mentor named |

### B. Data and generator [gate]

Everything downstream needs data, so this stream goes first. No model call in `make data`. Same seed gives the same files. Under 10 minutes.

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| B1 | Write `data/SCHEMA.md` with the other team: `task_code`→`service_code` map and routine codes; pallet, trailer, client id formats; how notes name client and pallet count; abbreviation and typo vocabulary; injection style; `§n.m` numbering; dated rate-change wording; exclusion and excluded-client wording; free-allowance wording per unit; business hours across midnight and holidays; timestamp offset format; rounding and tie-break (mentor signs) | A6 | GEN | M | Identical file in both repos; mentor signed open rules |
| B2 | Generator core: seeded RNG, `meta.json` (`statement: 5`, seed, `as_of_date`, `params.auto_add_limit_inr = 25000`), answer-key writer (record type `events`) | B1 | GEN | M | `make data SEED=1 OUT=/tmp/d1` writes the files and the key |
| B3 | `clients.csv` (6) and `warehouses.csv` (2: IANA tz, hours, holidays) | B2 | GEN | S | Both load with `Store.load_dir` |
| B4 | Contract templates and `contracts/<client_id>.md`: 6 contracts, 15 to 30 clauses each, at least 3 layouts (numbered list, table, prose), minimums, free allowances, exclusions, business-hours flags, dated rate changes, an excluded-client case. Generator re-parses its own text to check the terms | B2 | CON+GEN | L | Different seeds give different text; self-check passes |
| B5 | Routine tasks (~150,000 over 3 months), dock events (~20,000), storage pallets; unplanted rows need no action | B3 | GEN+KPI | L | Sizes meet the minimums; self-check finds no actionable unplanted row |
| B6 | Plant 400 billable events (≈57 per service) and 150 look-alikes (≈38 each: warehouse_fault, within_free_time, excluded_client, already_billed). At least 75% of planted value at or below ₹25,000; some above; a few two-clause overlaps. Key charge computed with the statement's rules | B4, B5 | GEN | L | Key has 550 planted events; counts exact; ≥30 of each look-alike reason |
| B7 | Existing `invoice_lines.csv` (with `source_ref`) including the already-billed look-alikes and normal billed work | B6 | GEN | S | Already-billed events appear exactly once |
| B8 | Supervisor notes (~3,000): routine, billable (client by name or id + pallet count), fault notes on the same pallet/trailer, notes repeating a task row, injection notes, typos and abbreviations from the pool | B6 | NOTE+GEN | L | Different seed gives different wording; mix matches the key |
| B9 | Tag all cases: at least 2 each of `minimum_charge`, `business_hours`, `warehouse_fault`, `same_event_twice`, `rate_change`, `injection`, inside the 400 and 150 | B6, B8 | GEN | M | Key tags counted per tag |
| B10 | Generator self-checks: planted counts, unplanted need no action, documents state key terms, runtime, 5 seeds pass | B9 | GEN | M | `make data` for seeds 1 to 5 all pass checks in under 10 min each |
| B11 | Realism pass: messier note styles, near-duplicate clauses across clients, events on the exact rate-change date, dock stays spanning weekends and holidays, pallets with `shipped_at` empty | B10 | GEN+CON | M | Added to checks; baselines re-measured |

### C. Data layers and time [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| C1 | `business_hours_clock`: business-hours minutes in an interval, `is_after_hours`, weekends, holidays, midnight, per-warehouse tz | A4 | KPI | M | Tests: weekend, holiday, crossing close, crossing midnight, fully outside hours |
| C2 | `load_tables`: raw to `clean.*`, typed, tz-aware timestamps, `event_ref` columns (`task:`, `dock:`, `storage:`, `note:`), counts logged | A4, B3 | KPI | M | Row counts match the raw tables; refs unique |
| C3 | `compute_kpis`: `kpi.task_minutes`, `kpi.dock_time` (hours and business-hours minutes), `kpi.storage_days`, using store SQL for speed | C1, C2 | KPI | M | Matches hand-computed values on 5 planted rows; 150,000 rows in seconds |

### D. Contract intelligence [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| D1 | `contract_to_rules` offline parser (regex over the template layouts) for tests and fallback | A3, B4 | CON | M | Parses all 6 contracts of one seed into `ClauseRule` equal to the key's terms |
| D2 | `contract_to_rules` model path: `ctx.model.complete` with schema, semantic validation (rate > 0, unit matches service, `§n.m` format, dated clause has `effective_from`, replaced clause exists), repair loop, repair count in output | D1, A5 | CON | L | ≥ 99% of clauses correct; repairs reported; falls back to D1 on `ModelError` |
| D3 | `build_graph`: nodes client, warehouse, contract, clause, service; edges `has_contract`, `contains`, `covers`, `operates_at`, `replaces` | D1 | AGT | M | `Graph.neighbors` of a client lists its clauses; built from files only |
| D4 | Clause index: chunk per clause with header (`client · clause_ref · effective date · service`); dense (local embeddings) and BM25 | D1 | AGT | M | Index builds offline; top-k lookup works |

### E. Finding events [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| E1 | `find_log_events`: billable task codes, dock overruns (using the clock), storage overruns, after-hours receiving. Outputs `Event` with quantity and basis. No pricing | C3, D1 | KPI | L | Per-kind tests incl. business-hours dock stay, storage with empty `shipped_at` |
| E2 | `read_notes` method A: keyword rules + abbreviation list + client regex + pallet-count regex; flags `fault`, `injection_suspected`, `same_as_task` | A4, B8 | NOTE | M | Runs offline; precision and recall printed |
| E3 | `read_notes` method B: model, notes only, structured output `{billable, service_code, client, pallet_count, warehouse_fault}`, batched, falls back to A on failure | E2, A5 | NOTE | M | FakeModel tests; fallback tested |
| E4 | `read_notes` method C: B plus the client's relevant clauses in the prompt | E3, D4 | NOTE | M | Setting `method: model_with_clauses` works; cost tracked |
| E5 | Injection guard in `read_notes`: note text passed as quoted data; instruction-like text flagged; output schema cannot carry commands | E3 | TEC | M | Attack set tests (see I2) |

### F. Decide, price, route [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| F1 | `link_and_dedupe`: merge a note with the task row it repeats (same pallet, close in time, same service); drop events whose any `source_ref` is in `invoice_lines.source_ref`; attach fault flags from notes on the same pallet or trailer | E1, E2 | PRC | M | Tests: `same_event_twice` gives one event with both refs; already billed gives none; fault on another pallet does not block |
| F2 | `price_event`, in this order: excluded client → warehouse fault → clause pick (client + service + rate in force at event start) → quantity → within free time → charge `max(qty × rate, minimum)` in decimal rounded to 2 places → count matching clauses. Returns `Decision` or `unclear` with a reason | D1, F1 | PRC | L | Tests: minimum below and above, started-hour round-up, storage per day, rate change before/on/after date, two-clause overlap, business-hours-only free time |
| F3 | `billing_judge_agent`: `contract.agent.Agent`; tools `search_clauses`, `get_event_logs`, `get_invoice_lines`, graph tools, `compute_charge` (same arithmetic as F2, copied); takes only `unclear` events up to `max_cases`; stops on valid answer, step cap or budget; repeat-call guard; on `ModelError`/cap outputs analyst with `decided_by: fallback` | F2, D3, D4, A5 | AGT | L | FakeModel scripts: billed, rejected, analyst, loop cap, tool error; cap and fallback counted |
| F4 | `verify_evidence`: clause exists in rules; every `source_ref` exists; quote found in the source; failures downgrade to analyst with a reason | F2 | AGT | M | Tests with bad ref, missing clause, wrong quote |
| F5 | `route_by_limits`: `auto_added` only if charge ≤ limit (from `meta.json`), `clause_count == 1`, evidence verified, not a fallback; else `analyst` with the reason | F4 | PRC | S | Tests at limit, over limit, two clauses, fallback |
| F6 | `write_invoice_lines`: draft invoice file per client through `ctx.outbox`; idempotent per `source_ref` | F5 | PRC | S | Dry run records the plan; re-run does not duplicate |
| F7 | `recovery_report`: by client and clause, auto vs analyst, queue size, capped cases, rejected-by-reason counts; `summary` text | F5 | PRC | S | Totals equal the sum of lines |

### G. Chain and evaluation [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| G1 | `usecase/usecase.yaml`: steps, settings, `$step.field` links, `results: lines: ...`. No approval step | A4 and each block it uses | PRC | M | `make demo DATA_DIR=/tmp/d1` runs end to end offline and prints the report |
| G2 | `research/eval.py`: runs the use case unattended; pairs lines to key events by `source_refs`; computes the 6 pass-test lines exactly as the statement defines; per-tag and per-reason tables; cost, runtime, model calls, capped cases; with no `_key/` still writes `results.json` and skips scoring | G1, B6 | EVAL | L | Matches a hand calculation on a small seed; works with and without the key |
| G3 | Scorecard writer: pass test, by tag, by reason, cost and runtime, capped cases; placeholders for research and technique tables | G2 | EVAL | M | `research/scorecard.md` written by `make eval` |
| G4 | End-to-end test: generate small seed, run use case, assert no double billing and every line cites an existing event and clause | G1 | EVAL | M | `tests/test_end_to_end.py` passes in `make check` |
| G5 | Run on the other team's folder (from the mentor); fix every break at its source | G2 | all | M | `make eval` succeeds there; failures logged in the decision note |
| G6 | Fresh-seed regression: script runs `make data` + `make eval` for 3+ seeds and prints a table | G2 | EVAL | S | All pass-test lines above target on every seed |
| G7 | Robustness: no `_key/`; no model (fallbacks); forced model failure mid-run (`complete:false`, earlier records kept); `make eval` under 30 minutes | G2, F3 | EVAL | M | Each case demonstrated and recorded |

### H. Research [score]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| H1 | Hand-labelled set: export 100 notes without labels (typos, injection, fault, same-work, client by name vs id); two people label blind; compare with the key; list and explain every disagreement; fix generator or template | B8 | EVAL | L | `labels_a.csv`, `labels_b.csv`, disagreement rate; fixes merged |
| H2 | Clause questions set (60+ questions with the right clause) for the search comparison | D1 | AGT | M | `clause_questions.jsonl` |
| H3 | Notes experiment: methods A, B, C on the 100 notes and on key notes over 2 seeds; model methods 2 to 3 times; precision, recall, F1, service accuracy, cost, time, spread | E2, E3, E4, H1 | NOTE | L | Table written into the scorecard |
| H4 | `decision_note.md` (1 to 2 pages): question, methods, results, decision, what failed, disagreement rate, cost per run | H3, I1 to I4 | NOTE | M | Every claim has a number from the scorecard |

### I. Techniques with and without [score, gate needs 2]

Each technique gets a setting that turns it off, a script in `research/experiments/`, and a table in the scorecard on the same data.

| ID | Technique | Needs | Slot | Size | Without → with, and the number |
|---|---|---|---|---|---|
| I1 | Hybrid search + rerank | D4, H2, F3 | AGT | L | dense only → BM25+RRF → + rerank: recall@k, clause-match accuracy, cost, effect on recovery |
| I2 | Injection guardrails | E5, B8 | TEC | M | Build `attacks.jsonl` (30+ real-work notes with instructions); guard off → on: attacks that succeed (a line added, charge changed or route changed) |
| I3 | Small/large model split | E3, F3 | TEC | M | Large for all note steps → triage by rules or small model, large for agent: cost, note F1, pass-test numbers |
| I4 | Tracing | G2 | TEC | M | Read `runs/*.json`; find the slowest or costliest block; fix; report before and after |
| I5 | Spare: tool-call guard on agent | F3 | AGT | M | Out-of-limit or already-billed proposals blocked out of a set of attempts |
| I6 | Backup: durable run (checkpoint the agent stage) | F3 | AGT | L | Steps and cost repeated after a forced crash, with and without |

### K. Release [gate]

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| K1 | Manifest and test review of every block: `use_when`, `not_for`, data needed, writes, settings; tests check behaviour | all blocks | all | M | Another member can pick a block from its manifest alone |
| K2 | README block table statuses; `docs/INTERFACES.md` matches code | K1 | PRC | S | No `planned` left |
| K3 | Final `usecase.yaml` with comments on the limit and the capped agent | G1 | PRC | S | Spec reads as the use case description |
| K4 | Demo script (`demo/README.md`) and 5-minute video | J complete | APP | M | Video recorded; script rehearsed |
| K5 | Fresh-copy run: clone the repo to a new folder, `.env` with only `.env.example` variables, `make setup`, `make check`, `make data`, `make eval`, `make demo` | all | all | S | All pass |
| K6 | Tag `final` and push the tag. Nothing changes after | K5 | repo owner | S | `git tag final && git push origin final` |

---

## 5. Tasks: the application (workstream J, in `demo/`)

The analyst workbench. It runs the core, shows what the analyst needs, and records what the analyst decides. **Stack recommendation:** Streamlit for the UI (fastest to build and iterate; frameworks are allowed in `demo/`), reading `research/results.json`, `runs/*.json` and `outbox/`. FastAPI plus a small web page is the alternative if the team prefers a real API.

Screens and their tasks:

| ID | Task | Needs | Slot | Size | Done when |
|---|---|---|---|---|---|
| J1 | App skeleton: `make app` starts the workbench; choose a data folder; load `results.json`, run records and the contracts for display | G2 | APP | M | App opens and lists runs with no model key |
| J2 | **Run view**: start a run on a data folder (dry run), show per-block progress, model calls, cost, runtime, capped cases from the run record | J1 | APP | M | A run can be started from the app and its summary appears |
| J3 | **Analyst queue**: list of lines routed to `analyst`, sorted by value, with reason for routing; open one to see event, clause text, calculation, evidence quotes, and the agent's reasoning if any | J1, F5 | APP | L | An analyst can open any queued line and see everything needed to decide |
| J4 | **Decisions**: accept, edit charge or clause, or reject with reason; saved to `outbox/analyst_decisions.jsonl`; idempotent; never sent anywhere | J3 | APP | M | Reopening the app shows past decisions; re-running the core does not lose them |
| J5 | **Auto-added lines audit**: all auto lines with clause, evidence and calculation; filter by client, service, clause; flag a line for review | J1 | APP | M | Every auto line shows its citation; flagged lines move to the queue |
| J6 | **Why not billed**: rejected look-alikes grouped by reason with the evidence (the fault note, the free-time calculation, the exclusion clause, the existing invoice line) | J1, F2 | APP | M | Each rejection is explainable in one click |
| J7 | **Recovery dashboard**: recovered revenue by client and clause, auto vs analyst, queue value, rejected value, trend across runs | J1, F7 | APP | M | Totals match the report block |
| J8 | **Client summary pack**: per client, a markdown (and printable) summary: lines, clauses, evidence, calculations, written to the outbox | J5 | APP | M | One file per client in `outbox/`; no sending |
| J9 | **Re-run on new data**: point the app at an updated data folder; show what changed against the previous run (new lines, removed lines, changed charges); nothing already billed is billed again | J2 | APP | M | Diff shown; double billing check passes |
| J10 | **Feedback loop**: analyst rejections and edits are exported as candidate labels for the labelled set and as failing cases for the generator | J4 | APP+EVAL | M | `outbox/feedback_candidates.jsonl` produced; documented in the decision note |
| J11 | **Clause explorer**: search a client's clauses (the same tool the agent uses) so the analyst can check the agent's reading | D4 | APP | S | Query returns clauses with dates and replacements |
| J12 | Extension: **dispute pack** for a line the client challenges: clause, evidence, calculation, timeline, as a document in the outbox | J8 | APP | M | One pack per challenged line |
| J13 | Extension: **detention and demurrage prediction** and dock re-ordering suggestion (only after the pass test is met) | G6 | KPI+AGT | L | Separate block; core chain unchanged |

Rules for the application:
- No billing logic in `demo/`. Charges, clause picks, routes come from the core.
- Everything the app writes goes to the outbox. Nothing leaves the machine.
- The demo shows one case auto-added and one in the analyst queue, with the reason for each.

---

## 6. Quality bar for every task

| Check | Rule |
|---|---|
| Contract | Typed input, output, settings; everything through `ctx`; no imports between blocks; no env vars; no DB/HTTP/model clients; no frameworks in blocks |
| Settings | Limit, thresholds, method switches, caps are settings, never constants. ₹25,000 comes from `meta.json` |
| Tests | Behaviour tests with `FakeModel`; no model key needed; edge cases from the statement (rounding, minimum, rate in force, business hours) |
| Evidence | Every decision records evidence (`source`, `id`, `quote`) and a reason through `ctx.decide` |
| Failure | Catch `ModelError`; fall back to rules or send to the analyst; the run never stops; capped cases counted |
| Money | Decimal arithmetic in one place per block; model never computes a charge |
| Data | Made-up only; `_key/` never read by the system; no secrets in the repo |
| Review | Pull request reviewed by someone in another slot; the author can explain every line, including AI-written code |

## 7. Pass-test targets (above the thresholds)

| Line | Threshold | Target on our seeds and the other team's data |
|---|---|---|
| Recovery by all lines | ≥ 85% | ≥ 92% |
| Recovery by auto lines | ≥ 60% | ≥ 75% |
| Auto lines right | ≥ 95% | ≥ 98% |
| Lines not billable | ≤ 5% | ≤ 2% |
| Double billing | 0 | 0 |
| Citations valid | 100% | 100% |
| `make eval` time | < 30 min | < 20 min |
| `make data` time | < 10 min | < 5 min |

## 8. When work has to be cut

Cut from the bottom, never from the top:

1. Optional extensions (J12, J13, I6)
2. Application extras (J9 to J11)
3. Spare technique (I5)
4. The agent's polish (keep the loop, caps and fallback: it is part of the gate)
5. Never cut: the generator, the rules-only chain, the eval and scorecard, notes methods A to C and the research table, two proven techniques, the analyst queue (J3, J4), the contract tests, the decision note.

A chain that runs end to end with honest numbers beats a broken agent.
