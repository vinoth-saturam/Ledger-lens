# CLAUDE.md: Ledger-lens (ShelfGuard), Gradient 2026, Statement 3

Gradient 2026 hackathon (Sat 5 Dec 2026 to the hand-in cut-off, **Tue 15 Dec 2026, 11:59 PM**; the handbook's 11 Dec date was moved). Our team builds **Statement 3, CPG: dispute promotion deductions that were not earned** ("ShelfGuard") as tested blocks on the ROIzor block contract.

**Use case type: Process Automation.** Limits and an analyst (exception) queue; **no approval step**. Users: the deductions analyst in commercial finance and the key account manager.

## Context (loaded every session)

@problem-statement/Gradient_Handbook.md
@problem-statement/Statement_3_CPG.md
@problem-statement/agentic-ai-15-challenges.md

Source of truth, in order: the statement, then the handbook, then the 15-challenge course for how a technique is built. If a doc in this repo disagrees with them, follow them and point out the difference.

## Workspace layout

This folder is the git repository (`origin`: github.com/vinoth-saturam/Ledger-lens), made from the starter repo (handbook §3). The full tree is in `docs/PROJECT_STRUCTURE.md`.

| Path | What |
|---|---|
| `problem-statement/` | Reading copies of the handbook, Statement 3 and the 15-challenge course |
| `README.md`, `docs/` | Team README and the planning docs (below) |
| `contract/` | Block contract. Never change |
| `frontend/`, `service/` | Web app: screens, FastAPI service, PostgreSQL schema. Runs the use case; holds no dispute logic. See `service/README.md` |
| `blocks/`, `data/`, `graph/`, `usecase/`, `research/`, `demo/` | Our code, following the starter repo's folders |
| `examples/sample_reviews/`, `tests/` | The worked sample and the contract tests |

## Where to look

| For | Read |
|---|---|
| Product, the blocks (17 built for the findings, 14 more for report, insight and flow steps), techniques, tasks in dependency order | `docs/BUILD_PLAN.md` |
| Shared data shapes, value lists, store tables, how the 26 steps connect | `docs/INTERFACES.md` |
| The data layout, issued by the organisers (version 1, binding as written) | `data/SCHEMA.md` |
| Every statement rule → block, task and check | `docs/STATEMENT_ALIGNMENT.md` |
| Every handbook requirement → task and status | `docs/HANDBOOK_ALIGNMENT.md` |
| How the blocks map to the ROIzor platform | `docs/ROIZOR_ALIGNMENT.md` |
| How to write a block; `ctx` | `blocks/README.md`, `docs/starter-readme.md`, `examples/sample_reviews/` |

## Statement 3 rules that must never break

These decide the pass test. Full wording is in the statement.

| Rule | In code |
|---|---|
| File automatically only if the finding is `invalid` or `partial` **and** `disputable_amount ≤ auto_file_limit_inr` | `route_by_limits`; the limit comes from `ctx.store.meta["params"]["auto_file_limit_inr"]`, never a constant |
| A `valid` deduction is never `auto_filed` | checked in `route_by_limits` and again in `file_disputes` |
| Finding rules in the statement's order, the first that applies decides: no_agreement, duplicate, outside_dates, wrong_stores, insufficient_evidence, below_compliance, over_fee; else valid | `apply_finding_rules` |
| Matching: every named agreement; fit by retailer, all cited stores and amended dates **only** when nothing is named; a name found in no agreement of the retailer = no agreement | `match_deductions`; only the naming forms in `data/SCHEMA.md` §6 count as naming an agreement |
| Amendments: the highest-numbered wins per term, for every period; keep the file that set each term | `consolidate_amendments` |
| A store complies only if **more than half** its visits that month show the mechanic and **no more than half** are out of stock; exactly half is not more than half; empty never shows | `compute_compliance_kpis` |
| Notes turn a true checkbox false, never the reverse; shelf share is never overridden | `classify_rep_notes` |
| Two agreements: fees summed, stores combined; dates, evidence and compliance per agreement | `apply_finding_rules` |
| Money in `decimal.Decimal`, stored as a float with 2 dp; no model ever computes an amount | `apply_finding_rules` |
| For valid, no_agreement and insufficient_evidence: `reason` is `""` and `disputable_amount` is 0 | `apply_finding_rules` |
| `results.json` holds all 600 deductions, each with `route` and `evidence`; evidence `source` is `deductions`, `visits`, `stores` or `agreements`; `id` is the row id or the agreement file name without `.md` | `results: deductions: $cap.records`; `verify_evidence` |
| An auto filing cites every matched agreement plus the deciding item: the earlier deduction, the deciding agreement or amendment file, or a visit to a non-complying store | `verify_evidence` |
| Sales lift is supporting evidence only; it never decides | – |

## How we build it

- **Rules first, agent second.** Code settles clear cases. The agent (`review_unclear_cases`) takes only unclear ones, capped (`max_agent_cases`, default 40: the handbook puts an agent case at 25 to 60 s, so 40 cases is 17 to 40 minutes at worst; we measured about 10 s on gpt-6.2-sol), and only proposes corrected inputs; the rules re-run on them. Over the cap or on a model error the case goes to the analyst, keeping the rule finding, and is never auto-filed.
- **Thin chain first.** Task B0: every block in its simplest version, wired end to end, so `make eval` writes a scorecard; then deepen one block at a time against its tests.
- **Exception reasons are a closed list** (`docs/INTERFACES.md` §2). A guard holds a case and the run goes on.
- `cap_filings_per_run` is off in `make eval` and `make demo`.
- `dispute_history.csv` is an optional production input: never generated, never in judged data, and the system must behave exactly as scored without it.
- Every technique we claim has a with-and-without number in the scorecard: injection guardrails (T1), permissions and hooks (T2), context management (T3), tracing (T4).

## Block contract (handbook §4)

- One job per block: `block.py`, `manifest.yaml`, `test_block.py`. Write the manifest for a ROIzor engineer who will not read the code.
- Typed input, output and settings; every threshold, cap and phrase list is a setting.
- Everything through `ctx` (store, model, outbox, settings). No database, HTTP or model clients, no agent frameworks, no environment variables, no imports between blocks.
- Copy the shared models from `docs/INTERFACES.md` §3 into each block; never import them. Use `ConfigDict(extra="forbid")` on input models.
- A field named `date` clashes with the type under mypy: `import datetime as dt`, then `date: dt.date`.
- The graph reaches the agent as the `GraphFile` output of `build_graph`; nothing reads `ctx.graph` (the judges' data has no graph file).
- Model calls only in the `model` and `agent` blocks (`extract_agreement_terms`, `read_deduction_references`, `review_unclear_cases`), each with a `prompt.md` and a fallback on `ModelError`. Four more call the model but are outside the findings: `build_semantic_layer`, `propose_kpis` and `recommend_actions_agent` (app-only insight steps; a recommendation is shown only if every number and id in it is in the facts it cites) and `rank_revenue_opportunities`, whose model writes the report headline from figures the block already worked out; a reply is used only if every number in it was in what the model was given, otherwise a template is. No model ever ranks or computes an amount.
- Behaviour tests that pass with no model key, using `FakeModel`.
- Create a block folder only when starting its task: the contract test checks every folder under `blocks/`, so an empty one fails `make check`.

## Changing shared things

- `docs/INTERFACES.md`: one pull request that changes the file and every block using the changed model; bump the version; every affected block owner approves.
- `data/SCHEMA.md`: the organisers' file, committed unchanged; switch a "Choice made for you" (§12) only with the other Statement 3 team by Tue 8 Dec 12:00. Share only the layout, never data, answer keys or seeds.

## Rules for working here

- Only made-up data. No block, test or tool reads `_key/`; only `research/eval.py` scores against it.
- `make data` never calls a model; the same seed gives the same files.
- Nothing leaves the machine: dispute packs go to the outbox. `make eval` and `make demo` are dry runs.
- Tests never need a model key: use the repo's fake model.
- Secrets only in `.env`; never in code, data, notes or traces.
- Never change `contract/`. Never push to the starter repo; take announced starter fixes with `git pull https://bitbucket.org/saturam/gradient_starter_repo.git main` on a branch.
- Use `uv` and `make`: `make check`, `make data SEED=n OUT=dir`, `make eval DATA_DIR=dir`, `make demo DATA_DIR=dir`.
- Every change ends with copy-paste manual test commands and the expected output.

## Git

- Claude does not commit, push, merge or tag: give the user the exact commands.
- No Claude attribution, co-author lines or mentions in commits, pushes or PR text.
- Branches with `git checkout -b <name>` from an up-to-date `main`; `git checkout main` to switch back (not `git switch`).
- `make check` must pass on `main`. Final hand-in is the tag `final`, pushed by **Tue 15 Dec 2026, 11:59 PM**; nothing changes after it.

## Style

Simple, structured explanations: short sections, tables, and a mapping from statement or handbook rule to repo location.
