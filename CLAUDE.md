# CLAUDE.md: Gradient 2026 workspace

Gradient 2026 hackathon (Sat 5 – Fri 11 Dec 2026). Our team builds **Statement 3, CPG: dispute promotion deductions that were not earned**, as tested blocks on the ROIzor block contract.

## Context (loaded every session)

@notes/CONTEXT.md
@problem-statement/Gradient_Handbook.md
@problem-statement/Statement_3_CPG.md

The handbook and statement are the source of truth. If notes/CONTEXT.md disagrees with them, follow the handbook and statement and point out the difference.

## Workspace layout

This folder is the git repository (`origin`: github.com/vinoth-saturam/Ledger-lens), made from the starter repo (handbook §3).

| Path | What |
|---|---|
| `CLAUDE.md`, `notes/`, `problem-statement/` | Workspace notes and reading copies of the handbook and Statement 3 |
| `README.md`, `docs/` | Team README, build plan, shared interfaces, organisers' starter README |
| `contract/` | Block contract. Never change |
| `blocks/`, `data/`, `graph/`, `usecase/`, `research/`, `demo/` | Our code, following the starter repo's folders |
| `examples/sample_reviews/`, `tests/` | The worked sample and the contract tests |

## Rules for working here

- Follow the handbook's block contract: one job per block, typed input/output/settings, manifest, dry run with a record, behaviour tests, no imports between blocks, no DB/HTTP/model clients or agent frameworks inside blocks, settings never hard-coded.
- Rules and code settle clear cases; the agent only takes unclear ones, with a cap and a rule fallback.
- Limits: a dispute is filed automatically only if `disputable_amount` is at most `auto_file_limit_inr` (200000, from `meta.json`) and the finding is invalid or partial. Never file a valid deduction.
- Finding rules run in the statement's order; the first that applies decides. Rep notes can turn a true checkbox false, never the reverse.
- Tests never need a model key: use the repo's fake model.
- Only made-up data. Never read or feed `_key/answer_key.json` to the system.
- Secrets only in `.env`; never in code, data or notes.
- Use `uv` and the `make` commands (`make check`, `make data`, `make eval`, `make demo`).
- Every change ends with copy-paste manual test commands and the expected output.

## Git

- Claude does not commit, push, merge or tag: give the user the exact commands.
- No Claude attribution, co-author lines or mentions in commits, pushes or PR text.
- Branches with `git checkout -b <name>` from an up-to-date `main`; `git checkout main` to switch back (not `git switch`).
- `make check` must pass on `main`. Final hand-in is the tag `final`.

## Style

Simple, structured explanations: short sections, tables, and a mapping from handbook or statement rule to repo location.
