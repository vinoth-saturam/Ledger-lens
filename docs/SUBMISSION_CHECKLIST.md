# Submission checklist (hand-in: Tue 15 Dec 2026, 11:59 PM)

The cut-off moved from the handbook's Fri 11 Dec to **Tue 15 Dec 2026, 11:59 PM**. The handbook says the exact time zone is announced in the hackathon channel: confirm it there. **Nothing changes after the `final` tag**, and the live demo runs from it, so tag early and keep the evening as spare time.

Sources: handbook §2, §6, §10, §11 and `problem-statement/Statement_3_CPG.md`. Status as of 13 Dec 2026.

## 1. Gate (handbook §11): all five must hold

| Gate item | How we check it | Status |
|---|---|---|
| `make check` passes | `make check` on `main` (about 10 minutes; 722 tests) | passes on the feature branch; **run it again on `main` after the merge** |
| `make eval` and `make demo` run end to end | section 3 below, on a fresh copy | passes in the working copy |
| Every required technique is present | `docs/HANDBOOK_ALIGNMENT.md` §2 | built |
| At least two listed techniques proven with and without | scorecard: T1 injection, T2 permissions, T3 context, T4 tracing, T5 self-check (five, each with numbers) | measured |
| Only made-up data in the repo | `data/out/` and every other data folder are git-ignored; no `_key/` is tracked | holds |

## 2. What is still open

| # | Item | Owner decides | Why it matters |
|---|---|---|---|
| 1 | Merge the working branch into `main` through a pull request | team | `make check` must pass on `main`; the tag must include the revenue-opportunities work or leave it out on purpose |
| 2 | ~~Run `make eval` on the other team's data folder~~ **Done 14 Dec** (their seed 6000 folder passes all five lines: 585/585, 120/120, 105 of 120 filed automatically, valid filed 0; see the decision note). Still open: a run on a folder that loads 0 deductions reports success instead of failing | team | Handbook §6 and §9 |
| 3 | Record the five-minute video | team | Handbook §10 |
| 4 | Fresh-copy run of every `make` command (section 3) | team | Handbook §10 gate |
| 5 | Tag `final` and push the tag | team | Hand-in |
| 6 | Tell the mentor within 24 hours of the results if a judge's label looks wrong | team | Handbook §6 |

## 3. Fresh-copy run (handbook §10)

Run in a new folder, with only the variables listed in `.env.example` set. Leave `MODEL_PROVIDER` empty first to prove the offline run, then run once with the provider filled in.

```bash
git clone <team repo> fresh && cd fresh && git checkout main
cp .env.example .env            # edit only the variables .env.example lists
make setup
make check                      # expect: ruff and mypy clean, 722 passed, 3 skipped
make data SEED=1001 OUT=data/out
make eval DATA_DIR=data/out     # expect: "Run ok: 26/26 steps" and five PASS lines in research/scorecard.md
make demo DATA_DIR=data/out     # expect: "Run ok: 26/26 steps", approvals pending, nothing in outbox/
rm -rf data/out/_key && make eval DATA_DIR=data/out   # expect: results.json written, scoring skipped (how the judges run it)
```

Expected pass test on clean generated data (from seeds 7, 11, 99, 123, 913, 2026, 4242 and 42): agreements 100% (need 90%), findings 120/120 (need 85%), filed automatically and right 110/120 or close (need 60%), valid filed 0, evidence 110/110.

## 4. Where the score comes from, and what to protect

| Criterion | Points | What backs it | What not to break before the tag |
|---|---|---|---|
| Reusable in ROIzor | 30 | one job per block, manifests with `use_when` and `not_for`, settings for every threshold, behaviour tests, no imports between blocks | the contract test; keep `block.py` free of clients and environment variables |
| Research | 25 | `research/decision_note.md`, `research/hand_labels.csv`, the matching comparison (exact, fuzzy, model, hybrid) on clean and noisy data | keep the note to **two pages**; every number in it must be in the scorecard or in `research/experiments/live/` |
| Agentic engineering | 20 | T1 to T5 with and without; `verify_evidence` and `self_check_findings` after the agent; caps and handoffs counted | the scorecard sections stay in `make eval` output |
| Result | 15 | pass test on unseen data; the five tagged cases | `auto_file_limit_inr` is read from `meta.json`, never a constant |
| Demo and team | 10 | `demo/README.md`; every member can explain a block they wrote | each member names one block, test or evaluation change they own |

## 5. Demo script (10 minutes, from the `final` tag)

1. Problem in one minute (`README.md`).
2. `make demo`, then a live run: `uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask --data-dir data/out`. Show one case filed automatically (`outbox/dispute_D0004.md`) and one sent to the analyst queue (`grep D0060 outbox/analyst_queue.csv`: over the limit).
3. Research: the matching table and the pass-test numbers.
4. One failure and what we did: the mistyped id that was fitted to the wrong agreement (decision note, "The pipeline on messy data").
