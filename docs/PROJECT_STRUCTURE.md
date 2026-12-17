# Project structure: what goes where

The target layout of the repo for Statement 3 (ShelfGuard). The architecture it serves is the six-stage flow in the README (§How it works) and the Flow Map artifact. Every folder and file, the task that created it (`docs/BUILD_PLAN.md` §11), and its status on 13 Dec 2026. Block names, kinds and wiring come from `docs/BUILD_PLAN.md` §3 and `docs/INTERFACES.md` §5; the ROIzor mapping is in `docs/ROIZOR_ALIGNMENT.md`.

**Status:** `exists` = in the repo now · `stub` = folder with a README saying what goes there · `planned` = created by the task named.

## 1. The tree

```text
Gradient-2026/
├── README.md                    team README: problem, users, flow, commands          P1   exists
├── CLAUDE.md                    workspace instructions for Claude Code                     exists
├── Makefile                     setup · check · data · eval · demo                          exists (organisers)
├── pyproject.toml  uv.lock      dependencies (uv); P7 adds rapidfuzz and a `demo` group      exists
├── .env.example                 model variables only; real keys in .env (git-ignored)        exists
├── .github/workflows/check.yml  CI: make check offline on every pull request            P6   exists
│
├── contract/                    organisers' block contract: NEVER changed                    exists
│
├── problem-statement/           handbook, Statement 3, 15-challenge course (reading copies)  exists
├── docs/
│   ├── BUILD_PLAN.md            product, blocks, techniques, tasks                           exists
│   ├── INTERFACES.md            shared models, value lists, tables, wiring                   exists (v2)
│   ├── STATEMENT_ALIGNMENT.md   every statement rule → block, task and check                 exists
│   ├── HANDBOOK_ALIGNMENT.md    every handbook requirement → task and status                 exists
│   ├── PROCESS_CHECKLIST.md     organisers' process note: nine boxes, ten steps → repo      exists
│   ├── ROIZOR_ALIGNMENT.md      how our blocks map to the ROIzor platform                    exists
│   ├── PROJECT_STRUCTURE.md     this file                                                    exists
│   └── starter-readme.md        organisers' original README                                  exists
│
├── data/
│   ├── generate.py              entry point: make data SEED=n OUT=dir                   D1–D7 exists
│   ├── SCHEMA.md                layout agreed with the other team, mentor-signed         P3   organisers v1 (unchanged)
│   ├── README.md                how the generator works                                       exists
│   ├── gen/                     generator helpers (not blocks)                                exists
│   │   ├── masters.py           retailers, stores, clusters, products                    D1   exists
│   │   ├── agreements.py        terms, amendments, no store overlap per month            D2   exists
│   │   ├── render.py            agreement and amendment text from the template pool      D3   exists
│   │   ├── deductions.py        planted groups, tags, messy references                   D4   exists
│   │   ├── visits.py            compliance control, notes, missing visits                D5   exists
│   │   ├── sales.py             weekly sales with lift                                   D6   exists
│   │   ├── oracle.py            independent re-derivation of every finding               D7   exists
│   │   └── checks.py            sizes, exact counts, no-action rows, seeds differ        D7   exists
│   ├── templates/               committed text pools (no model at make data)             D3   exists
│   │   ├── agreements.json      agreement and amendment sentences                        D3   exists
│   │   ├── notes.json           rep-note phrases: neutral, deny display, deny price      D5   exists
│   │   └── references.json      reference_text words                                     D4   exists
│   └── out/                     generated data, git-ignored                                   created by make data
│
├── blocks/                      32 blocks, one folder each (section 2)                  B1–B16, A3, Y1–Y12
│   ├── layers.yaml              which layer each block belongs to, for the Studio library      exists
│   └── README.md                how to write a block; the list                                exists
│
├── scripts/                     setup.sh, start.sh (Ubuntu, macOS, WSL), setup.ps1, start.ps1 (Windows)  exists
│
├── graph/
│   ├── README.md                                                                               exists
│   └── ontology.yaml            entities and relations (retailer, store, cluster,        B5   exists
│                                product, agreement) and the KPI definitions (name,
│                                formula, grain, source tables); tests keep it in step
│                                with what the blocks compute. No separate kpis.yaml
│
├── usecase/
│   ├── run.py                   organisers' runner; writes the spend line with tokens and price  exists
│   ├── model_guard.py           model retries, daily spend cap, log redaction (runner and app only)  exists
│   └── usecase.yaml             the chain of 27 steps, settings, results: mapping        B17  exists
│
├── research/
│   ├── eval.py                  runs the chain, scores, writes the scorecard; we add     R1   exists (organisers' frame)
│   │                            the pass-test lines, per-tag table, ID_FIELDS
│   ├── scorecard.md             written by make eval                                     R1   exists
│   ├── results.json             written by make eval (git-ignored)                       R1   exists
│   ├── decision_note.md         question, methods, numbers, decision, what failed        R5   exists
│   ├── hand_labels.py           picks the 100 deductions and compares labels with the key D8  exists
│   ├── hand_labels.csv          the 100 hand labels and the generator's labels           D8   exists
│   ├── testset/                 small fixed hard cases for block tests (optional)             exists (README)
│   ├── attacks/                 injection attack set (T1) and unsafe tool calls (T2)     T1, T2 exists
│   └── experiments/             matching/ injection/ permissions/ context/ tracing/      R2, T1–T5 exists
│                                search/ : one per comparison, each writes a table
│
├── demo/                        command-line demo notes; `video/` holds the demo video and subtitles   W3
│   └── README.md                how to run it                                                 exists
│
├── service/                     web app API (FastAPI) and the app database; README.md         exists
│   ├── api.py, main.py          routes, sign-in, roles
│   ├── runner.py, catalog.py    runs the use case; reads the flow, manifests and datasets
│   ├── cases.py, readiness.py   analyst queue and ledger rules; lifecycle checks
│   ├── quality.py               checks on a dataset before a run, and on the tables after it
│   ├── lineage.py               the tables behind each report, from usecase.yaml and the manifests
│   ├── models.py, migrations/   PostgreSQL schema (Alembic)
│   ├── usage.py                 tokens, price and cost of the app's own model calls
│   └── setup_db.sh, manage.py   one-time database and user setup
├── frontend/                    web screens (React, affectUI): Optimization studio            exists
│
├── tests/                       organisers' contract tests + our end-to-end smoke test (R6)   exists
├── examples/sample_reviews/     organisers' worked sample (read its blocks first)             exists
├── runs/                        run records and spend.csv, written by the runner              exists (git-ignored)
├── outbox/                      dispute packs, analyst queue, ledger (live runs only)         created by a live run
└── notes/                       personal notes, git-ignored                                   optional, per person
```

## 2. The 30 block folders

Every folder under `blocks/` is checked by the contract test (`find_block_dirs` in `contract/manifest.py`): it must hold a working `block.py`, `manifest.yaml` and `test_block.py`. So a block folder is created **by its owner when the task starts**, by copying a sample block from `examples/sample_reviews/blocks/` and renaming it. An empty placeholder folder would fail `make check`.

Each folder holds `block.py`, `manifest.yaml`, `test_block.py`, plus the extras listed. Rows 1 to 17 are the blocks the statement's six stages need. Rows 18 to 25 run after the findings and change none of them (the Studio's report steps). Rows 26 to 28 are app-only insight steps (`usecase/insights.yaml`), and rows 29 and 30 are flow helpers the Studio canvas uses. Rows 31 and 32 were added after the hand-in: an app-only insight step and a report step. `make eval` and `make demo` run 26 different blocks in 27 steps (`apply_finding_rules` runs twice).

| # | Folder `blocks/<name>/` | Statement stage | ROIzor kind | Extra files | Task | Lane |
|---|---|---|---|---|---|---|
| 1 | `load_tables` | 1 Load | executor | none | B1 | PIPE |
| 2 | `parse_agreement_terms` | 2 Read agreements | branch | `patterns.py` | B2 | AGR |
| 3 | `extract_agreement_terms` | 2 Read agreements | model | `prompt.md`, `schema.py` | B3 | AGR |
| 4 | `consolidate_amendments` | 2 Read agreements | executor | none | B4 | AGR |
| 5 | `build_graph` | 2 Read agreements | executor | none | B5 | AGR |
| 6 | `classify_rep_notes` | 1 KPI layer | executor | none | B6 | PROOF |
| 7 | `compute_compliance_kpis` | 1 KPI layer | executor | none | B7 | PROOF |
| 8 | `match_deductions` | 3 Match | branch | `normalise.py` | B8 | MATCH |
| 9 | `read_deduction_references` | 3 Match | model | `prompt.md`, `schema.py` | B9 | MATCH |
| 10 | `apply_finding_rules` | 4 Check the proof | branch | `rules.py` | B10 | PROOF |
| 11 | `review_unclear_cases` | 4 Check the proof | agent | `prompt.md`, `tools.py`, `hooks.py`, `guardrails.py` | A3 | AGT |
| 12 | `verify_evidence` | 4 Check the proof | branch | none | B11 | PROOF |
| 13 | `route_by_limits` | 5 File | branch | none | B12 | PIPE |
| 14 | `cap_filings_per_run` | 5 File | branch | none | B13 | PIPE |
| 15 | `file_disputes` | 5 File | executor | `pack_template.md` | B14 | PIPE |
| 16 | `record_dispute_rollback` | 5 File | executor | none | B15 | PIPE |
| 17 | `record_dispute_outcomes` | 6 Track outcomes | executor | none | B16 | PIPE |
| 18 | `self_check_findings` | 4 Check the proof (second opinion before filing) | branch | none | Y1 | PROOF |
| 19 | `forecast_recovery` | 6 Track outcomes (what held cases may recover) | executor | none | Y2 | PIPE |
| 20 | `estimate_promo_roi` | report: did the promotion earn its fee | executor | none | Y3 | REPORT |
| 21 | `detect_deduction_anomalies` | report: retailers whose deductions turned unusual | executor | none | Y4 | REPORT |
| 22 | `plan_store_visits` | report: which stores to visit next month | executor | none | Y5 | REPORT |
| 23 | `score_recovery` | report: win rate and worth of open disputes | executor | none | Y6 | REPORT |
| 24 | `rank_revenue_opportunities` | report: one ranked list of what is worth acting on | model (headline only) | `prompt.md` | Y7 | REPORT |
| 25 | `propose_promo_reorder` | report: how much to reorder for a promotion proposed for extension (extension X1) | executor | none | X1 | REPORT |
| 26 | `build_semantic_layer` | app only: vocabulary over the clean and KPI tables | model | `prompt.md`, `sqlguard.py` | Y8 | APP |
| 27 | `propose_kpis` | app only: KPIs worth tracking, for a person to approve | model | `prompt.md`, `sqlguard.py` | Y9 | APP |
| 28 | `compute_approved_kpis` | app only: computes only the KPIs a person approved | executor | `sqlguard.py` | Y10 | APP |
| 29 | `check_condition` | flow helper: yes or no on a number or a list, so a flow can branch | branch | none | Y11 | APP |
| 30 | `notify_email` | flow helper: writes an .eml to the outbox, never sends | executor | none | Y12 | APP |
| 31 | `recommend_actions_agent` | app only: what to do next in each Subject Area, citing the run's figures, plus labelled general good practice | agent | `prompt.md`, `facts.py`, `terms.py`, `sqlguard.py` | added after hand-in | APP |
| 32 | `estimate_promo_pass_through` | report: how much of a price-cut fee reached shoppers, and what to ask for in the next contract | executor | none | added after hand-in | REPORT |

`prompt.md` follows ROIzor's 8-section skill shape (header, identity, inputs, phases, rules, output, worked example, refusal and uncertainty).

## 3. Rules for where things go

| Thing | Goes in | Never in |
|---|---|---|
| Logic that decides a finding, amount or route | a block | `demo/`, `research/`, `data/` |
| Code two blocks both need | copied into each block folder | a shared module (blocks never import each other) |
| A model call | a `model` or `agent` block, through `ctx.model` | any other block; any client library |
| Generator code and text pools | `data/gen/`, `data/templates/` | `blocks/` |
| Generated data | `data/out/` (git-ignored) | anywhere committed |
| The answer key | `data/out/<seed>/_key/` | read by any block or any front end |
| Experiments and with/without runs | `research/experiments/` | `blocks/` |
| The web app | `frontend/`, `service/` | `blocks/`; it holds no finding, amount or route logic |
| Demo notes, frameworks, MCP server | `demo/` | `blocks/` |
| A database client | `service/` only | `blocks/`, `usecase/`, `research/` |
| Secrets | `.env` | code, data, notes, docs |
