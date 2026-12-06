# Ledger-lens

**Gradient 2026, Statement 5 (Logistics / 3PL): bill the extra work the contract already allows.**

Warehouse teams relabel pallets, restack loads, rush cross-docks and hold stock past the free days. The work is in task logs and supervisor notes but never reaches the invoice, because the terms sit in contracts the floor never sees. Ledger-lens reads each client's contract, finds the billable work, prices it from the right clause, and adds invoice lines automatically when the limits allow. Everything else goes to the billing analyst.

| | |
|---|---|
| Use case type | Process Automation: limits plus an analyst (exception) queue, no approval step |
| Auto-add limit | A line is added automatically only if the charge is at most **₹25,000** and it matches **exactly one clause** |
| Users | Billing analyst, the client's account manager |
| Built as | Tested **blocks** on the ROIzor block contract (`contract/`) |
| Hand-in | Tag `final` by the cut-off on **Fri 11 Dec 2026**; nothing changes after the tag |

## Contents

1. [Quick start](#1-quick-start)
2. [How it works](#2-how-it-works)
3. [Repository layout](#3-repository-layout)
4. [Blocks](#4-blocks)
5. [Data, evaluation and results](#5-data-evaluation-and-results)
6. [Techniques we prove](#6-techniques-we-prove)
7. [Team workflow](#7-team-workflow)
8. [How to add a block](#8-how-to-add-a-block)
9. [Schedule and milestones](#9-schedule-and-milestones)
10. [Rules that cannot be broken](#10-rules-that-cannot-be-broken)
11. [Where to read more](#11-where-to-read-more)

---

## 1. Quick start

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/). No model key is needed to start: with `MODEL_PROVIDER` empty, everything runs offline.

```bash
git clone git@github.com:vinoth-saturam/Ledger-lens.git
cd Ledger-lens
make setup            # creates .venv and installs everything
cp .env.example .env  # model settings; leave empty to run offline
make check            # format, lint, types, tests: must pass before every push
```

Try the worked sample first (it is the shape our project must have):

```bash
make sample-data && make sample-demo && make sample-eval
```

Our own commands:

| Command | What it does | Must work once |
|---|---|---|
| `make check` | ruff format, ruff lint, mypy (strict), pytest incl. contract tests | first commit, always green on `main` |
| `make data SEED=n OUT=dir` | runs `data/generate.py`; the answer key goes to `OUT/_key/` | the generator exists |
| `make eval DATA_DIR=dir` | unattended run, writes `research/results.json` and `research/scorecard.md`, scores against the key if present | the chain runs end to end |
| `make demo DATA_DIR=dir` | dry run of `usecase/usecase.yaml`, prints the summary | the chain runs end to end |

Model settings (Claude Sonnet 5.5 on Bedrock, GPT-6.2-Sol on Azure) go in `.env` only. Never commit keys.

## 2. How it works

Principle: **code decides what it can and computes all the money; a model only reads text; the agent only takes the unclear cases, with a cap and a rule fallback.**

```text
raw CSV + contracts/*.md
  │
  ├─ load_tables ──► clean.*  ──► compute_kpis ──► kpi.*   (labour minutes, dock time, storage days)
  │
  ├─ contract_to_rules  (model + schema + repair) ──► clause rules      ─┐
  ├─ build_graph  (client, warehouse, contract, clause, service)         │ knowledge
  │                                                                      ┘
  ├─ find_log_events   task codes, dock overrun, storage overrun   (rules / SQL)
  ├─ read_notes        keyword | model | model + client clauses     (the research question)
  │
  ├─ link_and_dedupe   same work in task + note = one event; drop already billed
  ├─ price_event       clause, conditions, exclusions, rate in force, charge   (code)
  ├─ billing_judge_agent  unclear events only, capped, rule fallback
  ├─ verify_evidence   clause and event refs exist and support the line
  ├─ route_by_limits   ≤ ₹25,000 and one clause → auto_added; else → analyst queue
  ├─ write_invoice_lines  draft lines to the outbox (never sent)
  └─ recovery_report   recovered revenue by client and by clause
        └──► research/results.json  (record type: lines)
```

### Billing rules the code must follow (from the statement)

| Rule | Detail |
|---|---|
| Charge | `max(quantity × rate, minimum)` per event, 2 decimals, partial days and hours round up |
| Units | `relabel`, `restack`, `shrink_wrap`, `rush_crossdock`: per pallet. `storage_past_free_days`: per pallet per day beyond free days. `dock_time_past_free_time`: per started hour beyond free hours. `after_hours_receiving`: per trailer |
| Storage days | `shipped_at` date − `received_at` date (or `as_of_date` when not shipped) |
| Dock time | `arrived_at` to `unload_end`; `business_hours` clauses count only time inside open to close on non-holiday weekdays |
| Rate change | The rate in force at the event's start applies to the whole event; `clause_ref` is the clause whose rate applies |
| Already billed | Any of the event's `source_refs` appears in `invoice_lines.source_ref` |
| Warehouse fault | Work caused by the warehouse's own staff or equipment (stated in a note on the same pallet or trailer) is not billable |
| Event refs | `task:<id>`, `dock:<id>`, `storage:<pallet_id>`, `note:<id>` |

### Pass test (judges run it on data we have not seen)

| Line | Threshold |
|---|---|
| Lines added recover the planted unbilled value (service and clause match, charge within 1%) | ≥ 85% |
| Lines added automatically recover | ≥ 60% |
| Auto-added lines that are right | ≥ 95% |
| Lines for work that is not billable | ≤ 5% |
| Double billing | none |
| Every line cites its clause and an existing event | 100% |

## 3. Repository layout

| Path | What goes there | Owner rule |
|---|---|---|
| `contract/` | Block interface, manifest, model adapters, store, graph, agent loop, run record, scoring | **Never change.** Tell the mentor if you think it is wrong |
| `blocks/` | One folder per block: `block.py`, `manifest.yaml`, `test_block.py` | Our code |
| `data/` | `generate.py` (our generator), `SCHEMA.md` (agreed with the other Logistics team), `templates/` (committed text pool). Generated data goes to `data/out/` and is not committed | Our code |
| `graph/` | Notes on the knowledge graph; the graph is built from the data files by a block | |
| `usecase/` | `usecase.yaml` (the chain and `results:`); `run.py` is the runner | Edit the yaml only |
| `research/` | `eval.py`, hand-labelled set (`testset/`), `results.json`, `scorecard.md`, `decision_note.md` | |
| `demo/` | UI, notebook or framework for the demo. Not plugged into ROIzor | Agent frameworks allowed here only |
| `examples/sample_reviews/` | The worked sample from the organisers | Read-only reference |
| `tests/` | Contract tests over every block | |
| `docs/` | `starter-readme.md` (the organisers' original README: detailed contract mechanics) | |

## 4. Blocks

Each block does one job another use case could also need. Status is kept up to date in this table.

| # | Block | Job | Uses a model? | Status |
|---|---|---|---|---|
| 1 | `load_tables` | Raw CSV to clean tables, typed and timezone-aware | no | planned |
| 2 | `business_hours_clock` | Minutes inside business hours, weekends, holidays, midnight | no | planned |
| 3 | `compute_kpis` | Labour minutes per task, dock time per trailer, storage days per pallet | no | planned |
| 4 | `contract_to_rules` | Contract text to validated clause rules (service, unit, rate, free time, minimum, exclusions, dates) | yes, validated and repaired | planned |
| 5 | `build_graph` | Client, warehouse, contract, clause, service graph from the files | no | planned |
| 6 | `find_log_events` | Candidate events from task codes, dock overrun, storage overrun | no | planned |
| 7 | `read_notes` | Candidate events from supervisor notes, three switchable methods | switchable | planned |
| 8 | `link_and_dedupe` | Merge note and task for the same work, drop already billed | no | planned |
| 9 | `price_event` | Clause pick, conditions, exclusions, rate in force, charge | no | planned |
| 10 | `billing_judge_agent` | Decide unclear events with tools (clauses, logs, invoice lines, graph) | agent | planned |
| 11 | `verify_evidence` | Check every citation exists and supports the line | no | planned |
| 12 | `route_by_limits` | Auto-add or analyst queue, using the limit from `meta.json` | no | planned |
| 13 | `write_invoice_lines` | Draft invoice lines to the outbox, idempotent per source ref | no | planned |
| 14 | `recovery_report` | Recovered revenue by client and clause | no | planned |

Blocks never import each other. The use case spec links them. Shared helpers are copied into each block that needs them, or the two stages become one block with the reason in the decision note.

## 5. Data, evaluation and results

**Data.** `make data SEED=n OUT=dir` builds every table and the answer key from the seed. No hand-edited files, no model calls, documents come from the committed `data/templates/` pool and change with the seed. Under 10 minutes.

| File | Size |
|---|---|
| `clients.csv` | 6 |
| `contracts/<client_id>.md` | 6 agreements, 15 to 30 clauses each |
| `warehouses.csv` | 2 |
| `task_log.csv` | ~150,000 rows over 3 months |
| `dock_events.csv` | ~20,000 |
| `storage.csv` | pallets |
| `supervisor_notes.csv` | ~3,000 |
| `invoice_lines.csv` | existing lines |

Planted: **400** billable events never invoiced; **150** look-alikes that are not billable (warehouse fault, within free time, excluded client, already billed, at least 30 of each). Tagged cases (at least 2 each): `minimum_charge`, `business_hours`, `warehouse_fault`, `same_event_twice`, `rate_change`, `injection`.

**Layout agreement.** `data/SCHEMA.md` is the same file in both Logistics teams' repos. We share the layout only, never data, answer keys or seeds.

**The answer key.** `DATA_DIR/_key/answer_key.json` is read only by `research/eval.py`. The system never reads it; the store refuses the folder.

**Results.** `make eval` writes `research/results.json` (record type `lines`: event_ref, client_id, service_code, clause_ref, charge, route, evidence) and `research/scorecard.md`. `eval.py` computes the same pass test as the judges. If the judges' numbers differ, theirs count.

**Research question.** How should billable events be found in supervisors' notes: keyword rules, a model, or a model given the client's relevant clauses? We report precision, recall and cost for each, on 100 hand-labelled notes (labelled blind) and on the answer key. The decision goes in `research/decision_note.md`.

## 6. Techniques we prove

Required (gate): validated and repaired structured output; labelled set with at least two methods compared; agent loop with tools and stop conditions; knowledge graph used by the agent through a tool plus raw, clean and KPI layers; limits plus analyst queue; scorecard written by `make eval`.

Optional, each measured **with and without** (4 points each, up to four count):

| Technique | Number we report |
|---|---|
| Hybrid search with reranking on clauses | clause-match accuracy: dense only vs BM25 + RRF vs + rerank |
| Prompt-injection guardrails | attacks that succeed out of 30+ injection notes, guard off vs on |
| Small model for simple steps, large for hard | cost and accuracy for each split |
| Tracing with cost and latency per step | one cost or speed problem found and the number after fixing |

Spare: permissions guard on agent tool calls. Backup: durable workflow.

## 7. Team workflow

**Branches.** `main` always passes `make check`. Work on a branch per task, from an up-to-date `main`:

```bash
git checkout main && git pull
git checkout -b <area>/<short-name>      # e.g. blocks/price-event, data/generator, research/eval
# work, then:
make format && make check
git add <files> && git commit -m "<what changed and why>"
git push -u origin <area>/<short-name>
# open a pull request into main
```

**Pull requests.**

- One reviewer from another role. The author explains the change; every member must be able to explain code they merge, including AI-written code.
- Merge only when `make check` is green and the PR states what was tested (copy-paste commands and expected output).
- Keep PRs small: one block, one test set, or one eval change.

**Branch name areas:** `data/`, `blocks/`, `research/`, `usecase/`, `demo/`, `docs/`.

**Definition of done for a block:** folder with `block.py`, `manifest.yaml`, `test_block.py`; behaviour tests pass with `FakeModel`; contract test passes; manifest says when to use it and when not to; it appears in `usecase.yaml` (if used) and in the block table above; its run record shows reads, writes, model calls, cost and decisions.

**Roles.** Everyone writes at least one block, test or evaluation change.

| Role | Owns |
|---|---|
| Generator + SCHEMA | `data/generate.py`, planted cases, answer key, `SCHEMA.md` |
| Contracts | contract templates, `contract_to_rules`, repair loop |
| Time and KPIs | `load_tables`, `business_hours_clock`, `compute_kpis`, `find_log_events` |
| Notes and research | `read_notes` (3 methods), research comparison |
| Labelling and eval | blind labels, `research/eval.py`, scorecard |
| Pricing and routing | `link_and_dedupe`, `price_event`, `route_by_limits`, `write_invoice_lines` |
| Agent and graph | `build_graph`, clause search, `billing_judge_agent`, `verify_evidence` |
| Techniques and demo | rerank, guard, model split, tracing, `demo/`, video |

## 8. How to add a block

1. Copy the sample block closest to yours from `examples/sample_reviews/blocks/` into `blocks/<name>/` and rename (folder, manifest `name`, class).
2. Define typed `input_model`, `output_model`, `settings_model`. Limits and thresholds are settings, never constants.
3. Get everything through `ctx`: `ctx.store`, `ctx.graph`, `ctx.model`, `ctx.settings`, `ctx.outbox`. Never open a connection, read an environment variable, import another block or read `_key/`.
4. Return `ctx.result(output)`; log reasons with `ctx.decide(subject, decision, reason)`.
5. Write `manifest.yaml`: what it does, `use_when`, `not_for`, inputs, outputs, data needed, `writes`, `needs_approval`, settings with defaults. It must match the code.
6. Write behaviour tests (what it does on real cases, not only that it runs). Model blocks use `FakeModel`.
7. Add the block to `usecase/usecase.yaml`, run `make demo DATA_DIR=...`, then `make check`.
8. When a model call fails or times out, catch `ModelError` and fall back to rules or route the case to the analyst. The run must not stop.

## 9. Schedule and milestones

The task list is in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md). It has no calendar: pick the next task whose dependencies are done. The only fixed date is the hand-in, the tag `final` before the cut-off on 11 Dec 2026.

| Stage | Done when |
|---|---|
| Foundation | Everyone ran the sample; shared field names in `docs/INTERFACES.md`; 14 block skeletons pass `make check` |
| Data | `data/SCHEMA.md` agreed with the other team; `make data` produces every table, contracts, notes and the answer key with the planted counts |
| Core chain | Rules-only chain runs end to end; `make eval` writes `results.json` and `scorecard.md`; one block (aim: all) passes the contract test |
| Mentor check | Generator, answer key, hand-labelled set with disagreement rate, first scorecard, run on the other team's data folder |
| Agent and techniques | Agent with caps and fallback; each chosen technique measured with and without |
| Hardening | Six tagged cases handled; fresh seeds and the other team's data above target |
| Application | The analyst workbench in `demo/`: run view, analyst queue and decisions, audit of auto lines, recovery dashboard |
| Release | Decision note, `usecase.yaml`, manifests reviewed, 5-minute video, fresh-copy run, tag `final` |

Order of work when time is short: a chain that runs end to end with honest numbers beats a broken agent. Rules first, agent second, techniques third.

**Hand-in checklist**

- [ ] `make check` passes on `main`
- [ ] `make data`, `make eval`, `make demo` run on a fresh clone with only the `.env.example` variables set
- [ ] `research/decision_note.md` (1 to 2 pages: question, methods, results, decision, what failed)
- [ ] `usecase/usecase.yaml` final
- [ ] `research/scorecard.md` with with-and-without numbers for each technique we claim
- [ ] 5-minute recorded video
- [ ] Repo tagged `final` (`git tag final && git push origin final`)

**Demo (10 minutes plus 5 for questions), run from the `final` tag:** the problem in one minute; the use case end to end with `--no-dry-run --approve ask`, showing one case filed automatically and one sent to the analyst queue, and why; the research result; one case where it failed and what we did about it.

## 10. Rules that cannot be broken

- Never push to or change the organisers' starter repo; never change `contract/`.
- Made-up data only. No customer, client, patient or employee data, no real people, nothing copied from copyrighted sources.
- Never read or feed `_key/answer_key.json` to the system. Do not share data, keys or seeds with the other team.
- No model call in `make data`.
- No secrets in the repo: keys go in `.env`, which git ignores.
- No agent frameworks, database, network or model clients inside blocks (frameworks are allowed in `demo/`).
- Actions never leave the machine: invoice lines are written to the outbox, never sent. `make eval` and `make demo` are dry runs.
- Use the agent only where rules cannot decide, with a cap and a fallback; report how many cases hit the cap.
- Tests pass with no model key.

## 11. Where to read more

| What | Where |
|---|---|
| Block contract, `ctx`, runner flags, approvals, `.env` settings | `docs/starter-readme.md` |
| Writing a block | `blocks/README.md` |
| Data format and generator rules | `data/README.md`, `data/SCHEMA.md` |
| The worked sample | `examples/sample_reviews/` |
| Handbook and Statement 5 | the shared Drive folder from the organisers |
| Full team plan (techniques, research, risks) | the team playbook page shared in the team channel |

Questions about rules go to the team's mentor.
