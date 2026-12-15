# Ledger-lens: ShelfGuard

**Gradient 2026, Statement 3 (CPG): dispute promotion deductions that were not earned.**

Retailers short-pay invoices and cite promotion fees: end-cap displays, shelf placement, price cuts. Checking each one against the signed agreement and the field proof takes weeks, so many invalid deductions are written off. ShelfGuard checks every deduction, files a dispute with an evidence pack when it was not earned, and sends what it cannot settle to the analyst.

| | |
|---|---|
| Use case type | Process Automation: limits plus an analyst (exception) queue, no approval step |
| Automatic filing | Only if the finding is invalid or partial and the disputable amount is at most **₹2,00,000** |
| Users | Deductions analyst (commercial finance), key account manager |
| Built as | Tested blocks on the ROIzor block contract (`contract/`) |
| Hand-in | Tag `final`, by **Tue 15 Dec 2026, 11:59 PM** |

**Status:** the generator, the 30 blocks (25 in the `make eval` chain, 3 insight-only, 2 flow helpers) and the evaluation are built and run offline. Results are in `research/scorecard.md`, the research decision in `research/decision_note.md`.

## Quick start

**New here? Follow [docs/RUN_GUIDE.md](docs/RUN_GUIDE.md): settings, running locally, deploying to Azure, other clouds, and fixes for common problems.**

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/). With `MODEL_PROVIDER` empty everything runs offline.

**One-command setup** (installs uv if missing, makes `.env`, generates data; the full version also starts PostgreSQL in Docker, builds the web app and makes an admin user):

| System | Set up (once) | Start |
|---|---|---|
| Ubuntu, Debian, macOS, WSL | `bash scripts/setup.sh` | `bash scripts/start.sh` |
| Windows (PowerShell) | `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1` | `powershell -ExecutionPolicy Bypass -File scripts\start.ps1` |

Add `--pipeline-only` (`-PipelineOnly` on Windows) to skip Docker, Node and the database; `start` takes `--pipeline` / `-Pipeline` to run eval and demo, and `--dev` / `-Dev` for hot reload.

```bash
git clone git@github.com:vinoth-saturam/Ledger-lens.git
cd Ledger-lens
make setup
cp .env.example .env
make check
make sample-data && make sample-demo && make sample-eval   # the organisers' worked sample
```

| Command | What it does |
|---|---|
| `make check` | format, lint, types, tests, contract checks |
| `make data SEED=n OUT=dir` | generator; the answer key goes to `OUT/_key/` |
| `make eval DATA_DIR=dir` | unattended run, `results.json` and scorecard |
| `make demo DATA_DIR=dir` | dry run of `usecase/usecase.yaml` |

The live demo commands are in `demo/README.md`.

## Web app

The same use case in ROIzor Studio's screens, with sign-in, held cases to decide and a dispute ledger. It needs PostgreSQL; nothing else in this repo does. Setup is in [`service/README.md`](service/README.md).

```bash
bash service/setup_db.sh      # once
make app-user EMAIL=you@company.com ROLE=admin
make app                      # http://127.0.0.1:8000
```

## How it works

Code decides what it can and computes all money. A model only reads text. The agent only takes unclear cases, with a cap, and anything it cannot settle goes to the analyst.

The run follows the statement's six stages. Step numbers are those in `docs/INTERFACES.md` §5.

| Statement stage | Steps (blocks) | Hands on |
|---|---|---|
| 1 Load | 1 `load_tables` | clean tables |
| 2 Read agreements | 2 `parse_agreement_terms` · 3 `extract_agreement_terms` (model) · 4 `consolidate_amendments` · 5 `build_graph` | final terms per agreement; the graph |
| 1 Load, KPI layer (runs after stage 2: compliance needs the agreed terms) | 6 `classify_rep_notes` · 7 `compute_compliance_kpis` | compliance per agreement and month; sales lift |
| 3 Match | 8 `match_deductions` · 9 `read_deduction_references` (model) | `agreement_ids` |
| 4 Check the proof | 10 `apply_finding_rules` · 11 `review_unclear_cases` (agent) · 10b rules again · 12 `verify_evidence` | finding, reason, amount, evidence |
| 5 File within limits | 13 `route_by_limits` · 14 `cap_filings_per_run` · 15 `file_disputes` · 16 `record_dispute_rollback` | `auto_filed`, `analyst` or `none` |
| 6 Track outcomes | 17 `record_dispute_outcomes` | ledger and summary |

### Finding rules, in the statement's order (first that applies decides)

| # | Rule | Result |
|---|---|---|
| 1 | No agreement matches | to the analyst |
| 2 | Repeats an earlier deduction (same agreements, same period) | invalid, full amount |
| 3 | Period outside the agreement's dates, as amended | invalid, full amount |
| 4 | Cites stores not in the agreement | invalid, full amount |
| 5 | Fewer than half the agreement's stores visited that month | to the analyst |
| 6 | Compliance below the agreed threshold | invalid, full amount |
| 7 | More than the monthly fee | partial: amount minus fee |
| – | None applies | valid |

### Pass test (run by the judges on unseen data)

| Line | Threshold |
|---|---|
| Deductions with an agreement that get exactly the right `agreement_ids` | at least 90% |
| Planted invalid and partial with the right finding, reason and amount (within 1%) | at least 85% |
| Correct automatic filings out of all 120 planted invalid and partial | at least 60% |
| Valid deductions filed automatically | zero |
| Automatic filings citing existing, supporting ids | all |

## Documents

| Read | For |
|---|---|
| [docs/STATEMENT_ALIGNMENT.md](docs/STATEMENT_ALIGNMENT.md) | every statement rule, and where we handle it |
| [docs/HANDBOOK_ALIGNMENT.md](docs/HANDBOOK_ALIGNMENT.md) | every handbook requirement: gate, techniques, mid-point, hand-in, scoring |
| [docs/PROCESS_CHECKLIST.md](docs/PROCESS_CHECKLIST.md) | the organisers' "are you heading in the right direction?" list: nine boxes and ten steps mapped to the repo |
| [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) | product, blocks, techniques, tasks |
| [docs/INTERFACES.md](docs/INTERFACES.md) | shared data shapes and wiring |
| [docs/PROJECT_STRUCTURE.md](docs/PROJECT_STRUCTURE.md) | what goes where |
| [docs/ROIZOR_ALIGNMENT.md](docs/ROIZOR_ALIGNMENT.md) | how the blocks map to the platform |
| [blocks/README.md](blocks/README.md), [docs/starter-readme.md](docs/starter-readme.md) | how to write a block |
| [problem-statement/](problem-statement/) | handbook and Statement 3 |

## Team workflow

`main` always passes `make check`. One branch per task from an up-to-date `main`, reviewed through a pull request.

```bash
git checkout main && git pull
git checkout -b <area>/<short-name>
make format && make check
git add <files> && git commit -m "<what changed and why>"
git push -u origin <area>/<short-name>
```

A block is done when its folder holds `block.py`, `manifest.yaml` and `test_block.py`, its behaviour tests pass with `FakeModel`, the contract test passes and the manifest says when to use it and when not to.

## Rules that cannot be broken

- Never change `contract/` or push to the starter repo.
- Made-up data only. The system never reads `_key/`. Share only the data layout with the other team.
- No model call in `make data`. Secrets only in `.env`.
- No database, network or model clients and no agent frameworks inside blocks.
- Nothing is sent: dispute packs are written to the local outbox.
- Tests pass with no model key.
