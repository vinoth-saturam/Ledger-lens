# Handbook alignment: every requirement, where the plan meets it, and its status

Source: `problem-statement/Gradient_Handbook.md`, which wins if anything here differs. Statement 3's own rules are in `docs/STATEMENT_ALIGNMENT.md`. Task ids are from `docs/BUILD_PLAN.md` §11.

**Status on 13 Dec 2026:** the generator, the 30 blocks, `results.json`, the scorecard, the hand labels and the techniques T1 to T5 are built; `make check` passes (723 tests). The hand-in cut-off moved from the handbook's Fri 11 Dec to **Tue 15 Dec 2026, 11:59 PM**; the handbook copy in `problem-statement/` still says 11 Dec and is a reading copy, so this file and `CLAUDE.md` carry the new date. **Done 14 and 15 Dec:** the trial on the other team's data folder (`research/other_team_seed6000.md`). **Open:** the video, the fresh-copy run of every `make` command and the `final` tag. The step-by-step list is `docs/SUBMISSION_CHECKLIST.md`.

## 1. Gate (pass or fail before scoring)

| Gate item | Where | Status |
|---|---|---|
| `make check` passes | CI (`.github/workflows/check.yml`); every block's tests and the contract test | built |
| `make eval` and `make demo` run end to end | thin chain B0, then B17; R1 | pass offline |
| Every required technique present (section 2) | see section 2 | built |
| At least two listed techniques proven with and without | T1–T4, each with a scorecard section | measured |
| Only made-up data in the repo | generator only; `data/out/` git-ignored | holds |

## 2. Required techniques

| Handbook requirement | Challenge | Our block or task |
|---|---|---|
| Structured output, validated and repaired when it fails | 3 | `extract_agreement_terms`, `read_deduction_references`, the agent's answer (B3, B9, A3) |
| A labelled test set with at least two methods compared: the research question | 5 | 100 hand-matched deductions (D8); exact vs fuzzy vs model matching (R2) |
| An agent loop with tools and stop conditions, used for the "where judgement is needed" stage | 6, 7 | `review_unclear_cases` with `contract.agent.Agent`, cap, repeat guard, fallback (A3) |
| The knowledge graph, used by the agent through a tool | 4, 9 | `build_graph` → agent graph tools (B5, A2) |
| Raw, clean and KPI layers | – | `raw.*` loaded by the runner; `clean.*` (B1); `kpi.*` (B7, B16) |
| What Process Automation must have: the limits on the statement page and a queue for exceptions | 11 | `route_by_limits`, `file_disputes` analyst queue (B12, B14) |
| A scorecard that `make eval` writes | 13 | `research/eval.py` → `research/scorecard.md` (R1) |

## 3. Optional techniques (4 points each, up to four)

A technique counts only with a measured result with and without it, reported honestly even if it went the wrong way. The research comparison does not count.

| Technique (handbook list) | Ch. | Handbook's example number | Ours | Task |
|---|---|---|---|---|
| Prompt-injection tests and guardrails | 14 | injection attempts that succeed, with and without guardrails | 30+ attacks in notes, references and agreement text; success rate and the benign pass-test drop | T1 |
| Permissions and hooks around tool calls | 10 | unsafe or out-of-limit calls blocked, out of a set of attempts | the agent's read tools limited to the case's retailer, month and agreements; answers with unknown ids or stated amounts rejected | T2 |
| Context management and long-term memory | 9 | accuracy or cost on long inputs | compact case brief, clauses fetched on demand; tokens, cost, accuracy per hard case | T3 |
| Tracing with cost and latency per step | 13 | a cost or speed problem found through traces, and the number after fixing it | spans from the run record; one problem fixed, before and after | T4 |
| Hybrid search with reranking (backup) | 5 | accuracy of a step that searches text | right clause found, with and without | T5 |
| Tools served over MCP (backup) | 8 | the same tools reused by a second client with no code change | agent tools in `demo/` | T6 |
| Durable workflow; small/large model split | 11, 15 | – | not planned: the starter discards the store, has a write-only outbox and gives every step one model | – |

Statement 3 plants no injection case, so T1 is our own addition and counts as a technique.

## 4. Block contract (§4)

| Rule | How we follow it |
|---|---|
| One function per block; typed input, output and settings; a manifest with when to use and when not to, data needed, what it changes, approval | 30 blocks, 25 of them in the `make eval` chain; manifest checklist in BUILD_PLAN §3.4 |
| A block never connects to anything; store, graph, model and outbox are handed in | everything through `ctx`; the graph as a `GraphFile` input |
| Settings come in as input, never hard-coded; blocks do not import each other | limit from `meta.json`; thresholds, caps and phrase lists as settings; shared models copied (INTERFACES §3) |
| Dry run, and a record of reads, writes, model calls, cost, decisions | `ctx.decide` for every finding; outbox only with `--no-dry-run` |
| Behaviour tests that pass with no model key | `FakeModel` tests per block; R6 end-to-end test |
| Libraries: anything except agent frameworks and database, network or model clients | `rapidfuzz`, `re`, `decimal`; frameworks only in `demo/` |

## 5. Data and results (§5)

| Rule | Where |
|---|---|
| CSV format, dates, weeks, months, pipe lists, booleans, empty cells; documents as `.md` | generator (D1–D6) |
| `meta.json` with statement, seed, `as_of_date`, params | D7 |
| `make data SEED=n OUT=dir` recreates everything; no hand-edited files | D1–D7 |
| Sizes are minimums, planted counts exact; non-planted rows need no action, checked by the generator | D4, D7 oracle |
| Documents from a committed pool; a different seed gives different documents; no model at `make data`; documents checked against the terms | D3 |
| `data/SCHEMA.md` agreed with the other team, same file in both repos; share only the layout | P3: the organisers' v1 is committed; §13 sign-off empty |
| `answer_key.json` format; the system never reads `_key/` | D7; blocks read only through `ctx.store`, which refuses `_key/` |
| `results.json` from the `results:` entry, with cost, runtime, model calls, `complete`, `errors`; evidence on every record | runner + `results: deductions: $cap.records` (B17) |
| `ID_FIELDS` in `research/eval.py` | R1 |
| Hand-labelled set: blind, both labels recorded, disagreements fixed, rate in the decision note; research reported on both the hand set and the key | D8, R2, R5 |

## 6. How results are judged (§6)

| Rule | Where |
|---|---|
| Our `eval.py` computes the same pass-test numbers as the judges | R1 |
| The judges run both teams' generators with fresh seeds | R3 (other team's folder: done, `research/other_team_seed6000.md`), R4 (fresh seeds); model fallback for unseen agreement wording (B3) |
| Generator checked at the mid-point: sizes, counts, no-action rows, documents change with the seed, under 10 minutes | D7 |
| `make eval` needs no input, writes nothing to the outbox, and still writes `results.json` without `_key/`; a folder where no deduction loads fails the run (`load_tables` `required_tables`) | R1 |
| Leave margin above each threshold; run model comparisons 2 to 3 times and report the spread | targets in BUILD_PLAN §12; R2, A5 |
| A full `make eval` under 30 minutes | agent cap 40 cases (`max_agent_cases`, BUILD_PLAN §3.2); measured 54 s for a full run on clean data |
| Agent only for unclear cases, capped; on a model failure fall back or route to a person; report how many cases hit a cap | A1, A3; scorecard |
| A suspected wrong label in the judges' data goes to the mentor within 24 hours, with the record ids | team process (owner: whoever reads the judges' results) |

## 7. General rules (§8)

| Rule | How |
|---|---|
| Actions never leave the machine; `make eval` and `make demo` are dry runs | outbox only; dry run by default |
| Models only through the repo's model interface; set the model price; report cost per run | `ctx.model`; `MODEL_PRICE_PER_MTOK=2,10` in `.env` (GPT-6.2 Sol, short context, Global); tokens, price and cost in the scorecard ("Model usage and price"), in `runs/spend.csv` and in the app; retries and a daily cap in `usecase/model_guard.py` |
| No agent frameworks in blocks | `contract.agent.Agent` only |
| Typed Python, lint, type checks, tests, contract and manifest checks in `make check`, passing on `main` | CI (P6) |
| Every member can explain the code they merge, AI-written included | pull request review rule (README) |
| Everyone builds: each member writes at least one block, test or evaluation change | 8 lanes in BUILD_PLAN §11 |
| No secrets in the repo | `.env` only |

## 8. Starter repo (§3)

| Rule | Status |
|---|---|
| Don't fork or push to the starter repo; one member clones it and pushes to the team's repository | done: `origin` is the team's GitHub repo; no remote points at the starter |
| Take starter fixes announced in the channel with `git pull https://bitbucket.org/saturam/gradient_starter_repo.git main` | team process, on a branch, then `make check` |
| Don't change `contract/` | **one exception:** `Store.write_query` (25 lines in `contract/store.py`, commit 8448a78, 5 Dec) was added for the fast clean and KPI layers; documented in `docs/INTERFACES.md` §4. Tell the mentor, and check the judges' runner has it |

## 9. Mid-point check (§9)

| The mentor asks for | Task | Status |
|---|---|---|
| The generator, checked as in §6 | D1–D7 | built; self-checks pass |
| The answer key | D7 | built |
| The hand-labelled set with its disagreement rate | D8 | 100 labelled, 0 disagreements |
| A first `results.json` and scorecard, and the result on the other team's data folder | B0, R1, R3 | scorecard built; other team's seed 6000 folder passes all five lines (`research/other_team_seed6000.md`) |
| One block passing the contract test | B0 | all 30 pass |

The check is not scored; it exists to catch teams that are stuck. Show the plan and these items honestly.

## 10. Hand-in and live demo (§10)

| Item | Task |
|---|---|
| Repo tagged `final` by **Tue 15 Dec 2026, 11:59 PM**; `make check`, `make data`, `make eval`, `make demo` on a fresh copy with only `.env.example` variables | W4 (`docs/SUBMISSION_CHECKLIST.md`) |
| Decision note, 1–2 pages: question, methods, measured results, decision, what failed | R5 |
| Use case spec `usecase/usecase.yaml` | B17 |
| Scorecard with the with-and-without numbers for each technique | R1, T1–T4 |
| Five-minute video | W3. Recorded 15 Dec: `demo/video/Demo_Walkthrough.mp4` (13 MB) with subtitles `demo/video/Demo_walkthrough.srt`. It shows the web app (Playground, assistant, Deployments, Monitor); the dispute run itself (one filed, one to the analyst, with reasons) is in the live demo |
| Live demo: the problem in a minute; the chain with `--no-dry-run --approve ask`, one case filed automatically and one sent to the analyst queue, and why; the research numbers; one failure and what we did | W3 |

## 11. Scoring (§11) and how we aim for the strong band

| Criterion | Points | Strong band asks for | Our plan |
|---|---|---|---|
| Reusable in ROIzor | 30 | one reusable job per block; contract followed; a block chosen from its manifest alone; nothing hard-wired; behaviour tests | 30 single-job blocks, generic names where the job is generic, manifest checklist, settings for every threshold |
| Research | 25 | realistic hard test set; fair comparison on the same data; decision follows the numbers; failures reported | hand set with hard cases; three methods on the same 600 and on both teams' data; error flow; spread |
| Agentic engineering | 20 | four techniques proven (16) + the agent checks its own work and knows when to stop or ask (4) | T1–T4; `verify_evidence` after the agent; caps and handoffs counted |
| Result | 15 | every pass-test line on the judges' data; most tagged cases | margins above thresholds; R3, R4 |
| Demo and team | 10 | clear live run; every member can answer | W3; one owner per piece |

Awards: best research goes to the highest Research score; the most reusable block is chosen by a ROIzor engineer from manifests and tests only. Candidates to polish: `verify_evidence`, `route_by_limits`, `consolidate_amendments`, `classify_rep_notes`.

## 12. Gaps this check found, and the fix

| Gap | Fix |
|---|---|
| `make eval` could only run after all the blocks were finished, but the handbook expects a first scorecard at the mid-point | B0 thin chain: every block in its simplest version, wired end to end, then deepened |
| Nobody owned running the sample, which the handbook expects of everyone | P5 |
| Nothing enforced "`make check` passes on `main`" | P6 CI |
| Extra libraries were not in `pyproject.toml` | P7 |
| The last step had no `summary`, which `make demo` prints | `summary` added to `record_dispute_outcomes` (INTERFACES §5) |
| The decision note did not list the disagreement rate, cost per run or cap hits | R5 updated |
| No rule for what to cut when time runs short | BUILD_PLAN §11 "When work has to be cut" |
