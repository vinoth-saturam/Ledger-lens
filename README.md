# Ledger-lens

**Gradient 2026, Statement 3 (CPG): dispute promotion deductions that were not earned.**

Retailers short-pay a brand's invoices and cite promotion fees: end-cap displays, shelf placement, price cuts. Finance teams match each deduction to the signed agreement and to the field visits by hand, which takes weeks, so most invalid deductions are written off. Ledger-lens reads the agreements and their amendments, matches each deduction to its agreement, checks the proof that the promotion ran, and files a dispute with an evidence pack automatically when the limits allow. Everything else goes to the deductions analyst.

| | |
|---|---|
| Use case type | Process Automation: limits plus an analyst (exception) queue, no approval step |
| Auto-file limit | A dispute is filed automatically only if the `disputable_amount` is at most **₹2,00,000** and the finding is **invalid or partial** |
| Users | Deductions analyst in commercial finance, the key account manager |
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
raw CSV + agreements/*.md (+ amendments)
  │
  ├─ load_tables ──► clean.*
  │
  ├─ read_agreements  (model + schema + repair) ──► agreement terms      ─┐
  ├─ apply_amendments  highest-numbered amendment wins, per term          │
  ├─ build_graph  (retailer, store, cluster, product, agreement)          │ knowledge
  │                                                                       ┘
  ├─ compute_kpis ──► kpi.*   (weekly sales in each promotion, visits per store per month)
  │
  ├─ match_deductions   exact keys | fuzzy | model                  (the research question)
  │                     ──► agreement_ids per deduction (empty = no agreement)
  │
  ├─ read_rep_notes     do the notes say the display or price was not there?   (keyword | model)
  ├─ compute_compliance per agreement and month: visited stores, complying stores, compliance_rate   (code)
  ├─ apply_finding_rules  the 7 rules in order ──► finding, reason, disputable_amount             (code)
  ├─ dispute_judge_agent  unclear or undecidable cases only, capped, rule fallback
  ├─ verify_evidence    cited ids exist and support the finding
  ├─ route_by_limits    invalid or partial and ≤ ₹2,00,000 → auto_filed; else → analyst; valid → none
  ├─ write_dispute_packs  evidence packs to the outbox (never sent)
  └─ track_outcomes     ledger of disputes filed, amounts, status
        └──► research/results.json  (record type: deductions)
```

### Finding rules the code must follow (from the statement)

Check in this order. The first rule that applies decides the finding. If none applies, the deduction is valid.

| # | Rule | Finding, reason | Disputable amount | Route |
|---|---|---|---|---|
| 1 | No agreement matches the deduction | `no_agreement` | 0 | analyst |
| 2 | Repeats an earlier deduction with the same set of matched agreements and the same period (earlier = earlier `date`, then lower `deduction_id`; the later one is the duplicate) | `invalid`, `duplicate` | full amount | auto_filed if within limit |
| 3 | The period is outside the agreement's dates, as amended | `invalid`, `outside_dates` | full amount | auto_filed if within limit |
| 4 | It cites stores that are not in the agreement | `invalid`, `wrong_stores` | full amount | auto_filed if within limit |
| 5 | Fewer than half the agreement's stores were visited during the period | `insufficient_evidence` | 0 | analyst |
| 6 | The period's `compliance_rate` is below the agreed threshold | `invalid`, `below_compliance` | full amount | auto_filed if within limit |
| 7 | The deduction is more than the monthly fee | `partial`, `over_fee` | deduction minus fee | auto_filed if within limit |
| – | None of the above | `valid` | 0 | none |

### Other rules the code must follow

| Rule | Detail |
|---|---|
| Periods | Agreement dates, and amended dates, start on the 1st of a month and end on the last day of a month. Each deduction covers one calendar month, so a period is entirely inside or entirely outside an agreement's dates |
| Amendments | An amendment replaces the terms it states (dates, stores, fee or threshold) for every period of the agreement. Where several amendments change the same term, the highest-numbered one wins |
| Matching | A deduction matches every agreement its `reference_text` names, by agreement id or promo code. When it names none, it matches the agreement of the same retailer whose stores include every cited store and whose dates, as amended, contain the period |
| Compliance | Measured per deduction period. Only visits in that month to the agreement's stores count. A store complies only if more than half of its visits show the agreed mechanic and no more than half show `out_of_stock`. Exactly half is not more than half |
| Showing the mechanic | `display_present` for display; `shelf_share_pct` at or above the agreed share for shelf placement; `promo_price_seen` for price cut. An empty value does not show it |
| Rep notes | When the notes say the display or price was not there ("no end-cap set up", "regular price on shelf"), the notes win over the checkbox. One way only: notes can turn a true checkbox into false, never the reverse, and shelf share is never overridden |
| Compliance rate | `compliance_rate` = complying stores ÷ visited stores. Sales lift is supporting evidence only and never decides the finding |
| Two agreements in one deduction | The fee is the sum of both monthly fees, and the cited stores are checked against their stores combined. Dates, evidence and compliance are checked for each agreement; the first rule that fails for either decides |
| Evidence ids | `source` is `deductions`, `visits`, `stores` or `agreements`; `id` is the row id, or the file name without `.md` (`A001`, `A001_amend_1`) |
| An automatic filing supports its finding when | it cites every matched agreement and: for `duplicate`, the earlier deduction; for `outside_dates`, `wrong_stores` and `over_fee`, the agreement or amendment file whose term decides; for `below_compliance`, at least one visit in the period to a store that did not comply |

### Pass test (judges run it on data we have not seen)

| Line | Threshold |
|---|---|
| Deductions with an agreement get exactly the right `agreement_ids` | ≥ 90% |
| The 120 planted invalid and partial deductions get the right finding and reason, amount within 1% | ≥ 85% |
| The 120 planted invalid and partial deductions are filed automatically with the right finding, reason and amount within 1% | ≥ 60% |
| Valid deductions filed automatically | zero |
| Every automatic filing cites ids that exist and support its finding | 100% |

## 3. Repository layout

| Path | What goes there | Owner rule |
|---|---|---|
| `contract/` | Block interface, manifest, model adapters, store, graph, agent loop, run record, scoring | **Never change.** Tell the mentor if you think it is wrong |
| `blocks/` | One folder per block: `block.py`, `manifest.yaml`, `test_block.py` | Our code |
| `data/` | `generate.py` (our generator), `SCHEMA.md` (agreed with the other CPG team), `templates/` (committed text pool). Generated data goes to `data/out/` and is not committed | Our code |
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
| 1 | `load_tables` | Raw CSV to clean tables, typed | no | planned |
| 2 | `compute_kpis` | Weekly sales during each promotion, visits per store per month | no | planned |
| 3 | `read_agreements` | Agreement text to validated terms (retailer, stores or cluster, products, mechanic, dates, monthly fee, compliance threshold, agreed shelf share, promo code) | yes, validated and repaired | planned |
| 4 | `apply_amendments` | Apply amendments to the terms; the highest-numbered one wins per term | no | planned |
| 5 | `build_graph` | Retailer, store, cluster, product, agreement graph from the files | no | planned |
| 6 | `match_deductions` | Deduction to `agreement_ids`, three switchable methods | switchable | planned |
| 7 | `read_rep_notes` | Do the rep's notes say the display or price was not there? | switchable | planned |
| 8 | `compute_compliance` | Per agreement and month: visited stores, complying stores, `compliance_rate` | no | planned |
| 9 | `apply_finding_rules` | The 7 finding rules in order: finding, reason, disputable amount | no | planned |
| 10 | `dispute_judge_agent` | Decide unclear cases with tools (agreements, ledger, visits, sales, graph) | agent | planned |
| 11 | `verify_evidence` | Check every citation exists and supports the finding | no | planned |
| 12 | `route_by_limits` | Auto-file or analyst queue, using the limit from `meta.json` | no | planned |
| 13 | `write_dispute_packs` | Evidence packs to the outbox, idempotent per deduction | no | planned |
| 14 | `track_outcomes` | Ledger of disputes filed, amounts and status | no | planned |

Blocks never import each other. The use case spec links them. Shared helpers are copied into each block that needs them, or the two stages become one block with the reason in the decision note.

## 5. Data, evaluation and results

**Data.** `make data SEED=n OUT=dir` builds every table and the answer key from the seed. No hand-edited files, no model calls, documents come from the committed `data/templates/` pool and change with the seed. Under 10 minutes.

| File | Size |
|---|---|
| `retailers.csv` | 8 |
| `stores.csv` | 400 |
| `products.csv` | 150 |
| `agreements/<agreement_id>.md` | 120 agreements, plus amendments (`<agreement_id>_amend_<n>.md`) |
| `deductions.csv` | 600 lines (at least 30% carry no promo code in `reference_text`) |
| `visits.csv` | at least 3,000 |
| `sales_weekly.csv` | store × product × week |

`meta.json` params hold `auto_file_limit_inr` = 200000. At least 80% of the planted invalid and partial deductions have a disputable amount within the automatic filing limit.

Planted: **80 invalid** (20 each of `duplicate`, `outside_dates`, `wrong_stores`, `below_compliance`); **40 partial**; **15** with no matching agreement; **10** with insufficient evidence. All other deductions are valid. Tagged cases (at least 2 each): `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended`. A tagged case that is also a finding counts inside its planted group; a tagged case that is valid is extra.

**Layout agreement.** `data/SCHEMA.md` is the same file in both CPG teams' repos. We share the layout only, never data, answer keys or seeds.

**The answer key.** `DATA_DIR/_key/answer_key.json` is read only by `research/eval.py`. The system never reads it; the store refuses the folder. Record type `deductions` (all 600): `deduction_id`, `agreement_ids`, `finding`, `reason`, `disputable_amount`, `tags`.

**Results.** `make eval` writes `research/results.json` (record type `deductions`: all 600, with `deduction_id`, `agreement_ids`, `finding`, `reason`, `disputable_amount`, `route`, `evidence`) and `research/scorecard.md`. `route` is `auto_filed`, `analyst` or `none`. `eval.py` computes the same pass test as the judges. If the judges' numbers differ, theirs count.

**Research question.** How should deductions be matched to agreements: exact keys, fuzzy scoring, or a model that reads the reference text? We report matching accuracy on all 600, cost, and how matching errors flow through to wrong findings. Hand-labelled set: match 100 deductions to agreements by hand, blind, and record any rep notes that contradict their checkbox; report how often we disagree with the generator and fix it where it was wrong. The decision goes in `research/decision_note.md`.

## 6. Techniques we prove

Required (gate): validated and repaired structured output; labelled set with at least two methods compared; agent loop with tools and stop conditions; knowledge graph used by the agent through a tool plus raw, clean and KPI layers; limits plus analyst queue; scorecard written by `make eval`.

Optional, each measured **with and without** (4 points each, up to four count). Candidates, to be confirmed by the team:

| Technique | Number we report |
|---|---|
| Hybrid search with reranking on agreement text | agreement-search accuracy: dense only vs BM25 + RRF vs + rerank |
| Prompt-injection guardrails | attacks that succeed out of a test set we write (instructions hidden in `rep_notes` and `reference_text`; the statement plants none), guard off vs on |
| Small model for simple steps, large for hard | cost and accuracy for each split |
| Tracing with cost and latency per step | one cost or speed problem found and the number after fixing |

Spare: permissions guard on agent tool calls. Backup: durable workflow.

## 7. Team workflow

**Branches.** `main` always passes `make check`. Work on a branch per task, from an up-to-date `main`:

```bash
git checkout main && git pull
git checkout -b <area>/<short-name>      # e.g. blocks/match-deductions, data/generator, research/eval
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
| Lead | `SCHEMA.md` sign-off, the other CPG team, the mentor, decision note, hand-in |
| Generator, part 1 | `data/generate.py` world and agreements: retailers, stores, products, agreement templates, amendments, `sales_weekly.csv` |
| Generator, part 2 | Deductions, visits and rep notes, planted cases and tags, answer key |
| Loading and agreements | `load_tables`, `compute_kpis`, `read_agreements`, `apply_amendments` |
| Matching and research | `match_deductions` (3 methods), the matching comparison |
| Rules and compliance | `read_rep_notes`, `compute_compliance`, `apply_finding_rules`, their tests |
| Agent and graph | `build_graph`, agreement search, `dispute_judge_agent`, `verify_evidence`, techniques |
| Eval, routing and demo | `research/eval.py`, scorecard, `route_by_limits`, `write_dispute_packs`, `track_outcomes`, blind labels, `demo/`, video |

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
| Data | `data/SCHEMA.md` agreed with the other team; `make data` produces every table, agreements, amendments, visits and the answer key with the planted counts |
| Core chain | Rules-only chain runs end to end; `make eval` writes `results.json` and `scorecard.md`; one block (aim: all) passes the contract test |
| Mentor check | Generator, answer key, hand-labelled set with disagreement rate, first scorecard, run on the other team's data folder |
| Agent and techniques | Agent with caps and fallback; each chosen technique measured with and without |
| Hardening | Five tagged cases handled; fresh seeds and the other team's data above target |
| Application | The analyst workbench in `demo/`: run view, analyst queue and decisions, audit of auto-filed disputes, recovered-amount dashboard |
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

**Demo (10 minutes plus 5 for questions), run from the `final` tag:** the problem in one minute; the use case end to end with `--no-dry-run --approve ask`, showing one dispute filed automatically and one deduction sent to the analyst queue, and why; the research result; one case where it failed and what we did about it.

## 10. Rules that cannot be broken

- Never push to or change the organisers' starter repo; never change `contract/`.
- Made-up data only. No customer, client, patient or employee data, no real people, nothing copied from copyrighted sources.
- Never read or feed `_key/answer_key.json` to the system. Do not share data, keys or seeds with the other team.
- No model call in `make data`.
- No secrets in the repo: keys go in `.env`, which git ignores.
- No agent frameworks, database, network or model clients inside blocks (frameworks are allowed in `demo/`).
- Actions never leave the machine: dispute packs are written to the outbox, never sent. `make eval` and `make demo` are dry runs.
- Zero valid deductions may be filed automatically.
- Use the agent only where rules cannot decide, with a cap and a fallback; report how many cases hit the cap.
- Tests pass with no model key.

## 11. Where to read more

| What | Where |
|---|---|
| Block contract, `ctx`, runner flags, approvals, `.env` settings | `docs/starter-readme.md` |
| Writing a block | `blocks/README.md` |
| Data format and generator rules | `data/README.md`, `data/SCHEMA.md` |
| The worked sample | `examples/sample_reviews/` |
| Handbook and Statement 3 | the shared Drive folder from the organisers |
| Full team plan (techniques, research, risks) | the team playbook page shared in the team channel |

Questions about rules go to the team's mentor.
