# Gradient 2026, Statement 5 (Logistics): team plan

Written Sun 6 Dec (Day 2). Sources: Handbook, Statement 5, `notes/CONTEXT.md`, and the 15-challenge course repo (`~/15-days-AI-Challenges`).
If this file disagrees with the Handbook or Statement 5, they win.

## 0. Read this first

| Point | Detail |
|---|---|
| Real schedule | Handbook: **7 days, 5 to 11 Dec**, hand-in = tag `final` by the 11 Dec cut-off. (The "10 days / 5-13 Dec" in the invite text does not match the handbook.) |
| We are on Day 2 | Day 1 items (read docs, run sample, `SCHEMA.md` agreed, `make data` works) must be confirmed done today. |
| Team repo | Does not exist yet in this workspace (`CLAUDE.md` expects `team-repo/`). The Bitbucket starter repo asks for credentials, so I could not clone it. One member must clone, then `git remote set-url origin <team repo>`, `git push -u origin main`. |
| What wins points | Reusable blocks 30, Research 25, Agentic engineering 20, Result 15, Demo and team 10. Reuse and research are 55 of 100: do not spend the week on the agent alone. |
| Gate (fail = no score) | `make check` green; `make eval` and `make demo` run end to end; all 6 required techniques; at least 2 optional techniques proven with and without; made-up data only. |

## 1. What the problem really is

A 3PL does extra work (relabel, restack, rush cross-dock, storage past free days, dock time past free time, after-hours receiving). It is in task logs and notes but not on invoices, because the contract terms are in documents. Our system must find it, price it from the right clause, and add invoice lines automatically only when safe.

**Pass test, and what each line forces on the design**

| Pass-test line | Design consequence |
|---|---|
| Lines recover at least 85% of planted value (a line only counts if service, clause and charge within 1% match) | Pricing must be deterministic code, not a model. The model only decides *which clause*. |
| Auto-added lines recover at least 60% | At least 75% of planted value is at or below ₹25,000, so most lines can go auto. Do not route everything to the analyst. |
| At least 95% of auto lines right | Auto only when the match is certain: one clause, rule-confirmed. Doubt goes to the analyst. |
| At most 5% of all lines not billable (150 look-alikes planted) | Analyst-route lines still count here. Reject look-alikes with a reason; do not emit a line for them. |
| Zero double billing | `already_billed` check on every `source_ref`, plus one line per event (dedupe task + note). |
| Every line cites a real clause and event | `verify_evidence` block before output. |

Judges run **fresh seeds from both teams' generators**. Hard-coding anything to our own data is the main risk.

## 2. What the course gives us, mapped to the handbook

The course built "Desk" (`~/15-days-AI-Challenges/desk/`). Reuse the ideas and logic. Do **not** import it into blocks: the contract forbids model/DB/HTTP clients and agent frameworks inside blocks, and the model must come in through the repo's `contract/` interface.

| Handbook requirement | Course challenge | Reusable piece (course path) | Where it goes for us |
|---|---|---|---|
| Structured output, validated, repaired (required) | Ch03 | `desk/extract.py` (schema, validation error fed back, 3 tries, `needs_review`) | `contract_to_rules` block |
| Labelled set, 2+ methods compared (required) | Ch05, Ch13 | `desk/rag/golden.py`, eval `evals/` layout | `research/eval.py`, notes comparison |
| Agent loop with tools and stop conditions (required) | Ch06, Ch07 | `desk/agent/loop.py`, `limits.py` (steps, cost, repeat guard, wrap-up) | `billing_judge_agent`; use the repo's loop helper, port logic only if needed |
| Knowledge graph used by the agent through a tool (required) | Ch08 (tools), Ch06 | tool definitions pattern in `desk/tools/` | `build_graph` block + graph tool for the agent |
| Limits and exception queue (required, Process Automation) | Ch10, Ch11 | permissions and approval ideas (`desk/harness/`, `desk/workflow/approvals.py`) | `route_by_limits` (limits, no approval step) |
| Scorecard from `make eval` (required) | Ch13 | `desk/eval/` scorecard layout, trials, pass rates | `research/scorecard.md` writer |
| Hybrid search + rerank (optional) | Ch05 | `desk/rag/bm25.py` (BM25 + RRF), `rerank.py`, structure-aware chunks | clause search tool, chunk per `§n.m` |
| Injection tests + guardrails (optional) | Ch14 | `evals/ch14_attacks.jsonl` format, `desk/guard/checks.py`, redteam before/after | 30+ injection notes, with and without guard |
| Small model for easy steps, large for hard (optional) | Ch15 | model routing and per-step cost | note triage small model, agent large model |
| Tracing with cost/latency per step (optional) | Ch13 | `desk/obs/tracing.py` | per-block run record, find the slow step |
| Durable workflow (backup) | Ch11 | `desk/workflow/engine.py` | only if time remains |

Course lessons to keep: measure one technique at a time (Ch05 ablation); judge calibration against human labels (Ch13); a deliberately injected failure proves a gate works.

## 3. Block design (agree today, Day 2)

One reusable job per block. Blocks never import each other; `usecase/usecase.yaml` links them. Names are a proposal.

| # | Block | Job | Model? | Notes |
|---|---|---|---|---|
| 1 | `load_tables` | Raw CSV to clean tables (types, tz-aware timestamps) | No | Data store handed in, never reads `_key/` |
| 2 | `business_hours_clock` | Minutes in business hours between two timestamps, tz, holidays, midnight | No | Used by dock, after-hours. Pure function, heavily tested |
| 3 | `compute_kpis` | Labour minutes per task, dock time, storage days | No | KPI layer |
| 4 | `contract_to_rules` | Contract `.md` to validated rule objects (service, unit, rate, free allowance, minimum, exclusions, clause, effective date) | Yes (validated, repaired) | Handles varied formats and dated rate changes |
| 5 | `build_graph` | Client, warehouse, contract, clause, service graph from files | No | Built from the files, not a shipped `graph.json` |
| 6 | `find_log_events` | Candidate events from task codes, dock overrun, storage overrun | No | Uses blocks 2 and 3 outputs |
| 7 | `read_notes` | Candidate events from supervisor notes. **Three methods behind one setting**: keyword rules / model / model given the client's clauses | Switchable | This is the research question |
| 8 | `link_and_dedupe` | Merge note and task for the same work (`same_event_twice`), mark already billed, merge `source_refs` | No | |
| 9 | `price_event` | Clause match, conditions, exclusions, rate in force at event start, `max(qty x rate, minimum)`, round up partial units | No | Deterministic. All money goes through here |
| 10 | `billing_judge_agent` | Decide unclear events only (capped), tools: clause search, event logs, invoice lines, graph | Yes | Stop: billed, rejected with reason, or analyst. Rule fallback on failure |
| 11 | `verify_evidence` | Every line cites an existing clause and event; quotes present | No | Self-check (the 4 "checks its own work" points) |
| 12 | `route_by_limits` | Auto if charge at most 25,000 **and** exactly one clause, else analyst queue | No | Limit comes from settings (`meta.json`), never hard-coded |
| 13 | `write_invoice_lines` | Draft invoice lines to outbox (dry run: record only) | No | Idempotent per `source_ref` |
| 14 | `recovery_report` | Recovered revenue by client and clause | No | |

Rule: do not use the agent where rules decide. Rules settle clear cases (log-based events are nearly all rule-priced). The agent takes notes that rules cannot settle, ambiguous clause matches and warehouse-fault judgement, with a per-run cap.

## 4. Techniques to claim (with and without, each counts once)

| Technique | Number to show | Note |
|---|---|---|
| Hybrid search + rerank on clauses | Clause-match accuracy: dense only vs BM25+RRF vs +rerank | Required clause search alone does not count; the comparison does |
| Injection guardrails | Attacks succeeding out of 30+ notes, guard off vs on | The statement already plants injection cases, so we must go beyond with our own attack set |
| Small/large model split | Cost and accuracy: small triage + large agent vs large only | Notes are ~3,000, so cost matters |
| Tracing per step | One cost or speed problem found and fixed, number after | Cheap: run record already required |
| Backup: durable workflow | Steps repeated after a forced crash, with and without | Only if ahead |

Report results honestly even if a technique made things worse; that still counts.

## 5. Research question and hand-labelled set

Question: find billable events in notes with (A) keyword rules, (B) a model, (C) a model given the client's relevant clauses. Report precision, recall and cost for each, on the same test set, then decide.

- Label **100 notes blind**: billable or not, and which service. A person who has not seen the generator's label does this. Record both labels, report disagreement rate, fix the generator or template where it was wrong.
- Make the set hard: typos, abbreviations, injection notes, `same_event_twice` notes, warehouse-fault notes, notes that name a client by name vs id.
- Run the model methods 2 to 3 times and report the spread (Sonnet 5.5 temperature is fixed).

## 6. Agree in `data/SCHEMA.md` with the other Logistics team (today)

Layout only, never data, keys or seeds. Open items from the handbook and statement:

- `task_code` to `service_code` mapping and the list of routine codes
- How a note names the client and states the pallet count
- Pallet and trailer id formats; `§n.m` numbering; rate-change wording; exclusion and excluded-client wording; free-allowance wording per unit
- Business hours across midnight and holidays; abbreviation vocabulary; injection note style
- Extra columns and value lists. Anything else open: agree it and tell the mentor to sign it off.

## 7. Day-by-day plan (today = Day 2)

| Day | Handbook milestone | Our focus |
|---|---|---|
| Sat 5 (done?) | Docs read, sample run, `SCHEMA.md`, `make data` | **Confirm today**: repo exists, everyone cloned, `make sample-*` ran, `SCHEMA.md` signed with the other team, a first `make data` |
| **Sun 6 (today)** | Contracts and docs generated, 100 notes labelled, blocks agreed, simplest version of every stage | Generator complete (contracts, notes, planted 400 + 150, tags), block design signed off (section 3), skeleton block per stage that runs, labelling started |
| Mon 7 | `make eval` writes `results.json` + scorecard; `make demo` end to end; one block passes contract test; mid-point; run on other team's data | Rule-only pipeline end to end; `eval.py` computing the pass test; mentor check of generator (sizes, planted counts, under 10 min, docs change with seed) |
| Tue 8 | Agent, limits, techniques in place | Agent + tools + graph tool, routing limits, hybrid search, guard, model split wired in |
| Wed 9 | Each technique measured with and without; tagged cases handled | Ablations, research comparison on the labelled set, all 6 tagged cases (2+ each) |
| Thu 10 | Final eval on fresh seeds; decision note and spec drafted | Run on several unseen seeds and the other team's data; fix what breaks; write `decision_note.md` |
| Fri 11 | Decision note, video, fresh-copy run, tag `final` | Fresh clone, `make check/data/eval/demo` with only `.env.example` variables, record 5-min video, tag by cut-off. **Nothing changes after tag.** |

## 8. Roles (8 people, everyone writes at least one block, test or eval change)

| Role | Owns |
|---|---|
| 1 Generator + SCHEMA | `data/generate.py`, planted cases, answer key, `SCHEMA.md` |
| 2 Contracts | Contract templates (varied formats, rate changes), `contract_to_rules`, repair loop |
| 3 Time and KPIs | `load_tables`, `business_hours_clock`, `compute_kpis`, `find_log_events` |
| 4 Notes + research | `read_notes` (3 methods), the research comparison |
| 5 Labelling + eval | Hand labels, `research/eval.py` (same pass test as judges), scorecard |
| 6 Pricing + routing | `link_and_dedupe`, `price_event`, `route_by_limits`, `write_invoice_lines` |
| 7 Agent + graph | `build_graph`, clause search tool, `billing_judge_agent`, `verify_evidence` |
| 8 Techniques + demo | Rerank, guard, model split, tracing; `make demo`; video; decision note owner |

Labeller (role 5) must not see the generator's note labels. Role 1 and role 5 should not share notes about answers.

## 9. Risks and how we handle them

| Risk | Handling |
|---|---|
| Overfit to our generator | Contracts parsed from text by `contract_to_rules`, never hard-coded; test on the other team's folder at mid-point and on 3+ fresh seeds |
| Model reads 150k task rows (cost, time) | Rules for log events; model only for notes (~3,000) and unclear cases; cap per run; `make eval` under 30 min |
| Agent failure or timeout | Fall back to rules or analyst route; report capped cases in the scorecard |
| Charge off by more than 1% | Price in code only; unit tests for rounding, minimums, rate-in-force, business hours |
| Double billing | One line per event; check `source_refs`, including merged note + task, against `invoice_lines` |
| Injection note changes behaviour | Notes handled as data; guard tests with and without |
| Model variance | Margin above each threshold; repeat model runs 2-3 times |
| Time (we start on Day 2) | Keep the chain running end to end first; the agent finishes second. A working chain with honest numbers beats a broken agent (handbook section 13) |
| Secrets in repo | `.env` only, git-ignored |

## 10. Working rules

- `make check` stays green on `main`; branch per task from an up-to-date `main`.
- Never change `contract/`; never read `_key/`; no model call in `make data`.
- Every block ships with `block.py`, `manifest.yaml` (when to use, when not, needs, changes), behaviour tests with the fake model.
- Claude does not commit, push or tag; it gives the commands.

## 11. Needs a decision or confirmation today

1. Team repo created and everyone cloned? (starter needs Bitbucket access; I could not reach it.)
2. Other Logistics team contacted and `SCHEMA.md` agreed? Who is the mentor contact?
3. Cloud ops model credentials (Sonnet 5.5 on Bedrock, GPT-6.2-Sol on Azure) received and in `.env`?
4. CONTEXT.md says the team may *choose* a statement while handbook says *assigned*: confirm Statement 5 in the channel.
5. Role assignments in section 8.
