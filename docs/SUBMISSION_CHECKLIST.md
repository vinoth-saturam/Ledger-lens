# Submission checklist (hand-in: Tue 15 Dec 2026, 11:59 PM)

The cut-off moved from the handbook's Fri 11 Dec to **Tue 15 Dec 2026, 11:59 PM**. The handbook says the exact time zone is announced in the hackathon channel: confirm it there. **Nothing changes after the `final` tag**, and the live demo runs from it, so tag early and keep the evening as spare time.

Sources: handbook §2, §6, §10, §11 and `problem-statement/Statement_3_CPG.md`. Status as of 15 Dec 2026.

## 1. Gate (handbook §11): all five must hold

| Gate item | How we check it | Status |
|---|---|---|
| `make check` passes | `make check` on `main` (about 13 minutes; 723 tests) | passed on 15 Dec at `4b7008c`; docs-only changes since |
| `make eval` and `make demo` run end to end | section 3 below, on a fresh copy | passes in the working copy |
| Every required technique is present | `docs/HANDBOOK_ALIGNMENT.md` §2 | built |
| At least two listed techniques proven with and without | scorecard: T1 injection, T2 permissions, T3 context, T4 tracing, T5 self-check (five, each with numbers) | measured |
| Only made-up data in the repo | `data/out/` and every other data folder are git-ignored; no `_key/` is tracked | holds |

## 2. What is still open

| # | Item | Owner decides | Why it matters |
|---|---|---|---|
| 1 | Merge the docs branch into `main` through a pull request | team | `make check` must pass on `main` |
| 2 | ~~Run `make eval` on **the other team's data folder** and fix what breaks~~ **Done 14 and 15 Dec:** their seed 6000 folder passes all five pass-test lines (`research/other_team_seed6000.md`). Two earlier folders did not load (id formats, deduction dates); the run still said ok with 0 deductions, which is listed as an open gap in the decision note | team + mentor | Handbook §6 and §9. The judges use both teams' generators, so this was the best test of the Result score (15 points) |
| 3 | ~~Record the five-minute video~~ **Recorded 15 Dec:** `demo/video/Demo_Walkthrough.mp4` and `demo/video/Demo_walkthrough.srt`, about 5 min. It is new, so it needs a commit and a retag of `final`. Upload it where the hackathon channel says | team | Handbook §10 |
| 4 | ~~Fresh-copy run of every `make` command~~ **Done 15 Dec, offline:** a new clone with `.env.example` copied to `.env`: `make setup`, `make check` (723 passed, 3 skipped), `make data SEED=1001`, `make eval` (26/26, all five lines pass), `make demo` (outbox empty), `make eval` without `_key/`. Not done: a run with a model provider filled in, and a clone from GitHub rather than from the local repo | team | Handbook §10 gate |
| 5 | ~~Tag `final` and push the tag~~ **Done 15 Dec:** the tag was moved to `main` at `c21bbc5`. Code changes since (empty-load guard, price default) need a new retag; see the notes under this table | team | Hand-in; the demo runs from the tag |
| 7 | ~~Add a guard so a run that loads 0 deductions fails~~ **Done 15 Dec:** `load_tables` 1.1.0 raises when `required_tables` (default `deductions`) keeps no clean row; the run ends `failed`, `results.json` has `complete: false` and the error. Tested on a folder with every deduction dated inside its own period | team | Was an open gap in the decision note |
| 8 | Tell the mentor about the `contract/store.py` `write_query` addition (commit 8448a78, 5 Dec, 25 lines, used by `load_tables` and the KPI blocks). Suggested text: "We added `Store.write_query` to `contract/store.py` to build the clean and KPI layers as SQL; nothing else in `contract/` changed. Please confirm the judges' runner has it, or tell us to remove it." | team (needs a person to send) | Handbook says never change `contract/` |
| 9 | `data/SCHEMA.md` §13 sign-off table (team A, team B, mentor, dates) is empty. Only the people named there can fill it in; the file is the organisers' and stays unchanged otherwise | team + mentor | Handbook §5.2 |
| 6 | Tell the mentor within 24 hours of the results if a judge's label looks wrong | team | Handbook §6 |

**Notes on item 5.** The empty-load guard changes `blocks/load_tables/`, so a tag cut before it does not contain it. The guard is on branch `fix/empty-load-guard-and-docs`; after it merges to `main`, retag `final` at the merged commit and push the tag again.

## 3. Fresh-copy run (handbook §10)

Run in a new folder, with only the variables listed in `.env.example` set. Leave `MODEL_PROVIDER` empty first to prove the offline run, then run once with the provider filled in.

```bash
git clone <team repo> fresh && cd fresh && git checkout main
cp .env.example .env            # edit only the variables .env.example lists
make setup
make check                      # expect: ruff and mypy clean, 723 passed, 3 skipped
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
2. With `data/out` made by `make data SEED=42` (the case ids below are for seed 42; other seeds give other ids), `make demo`, then a live run: `uv run python -m usecase.run usecase/usecase.yaml --no-dry-run --approve ask --data-dir data/out`. Show one case filed automatically (`outbox/dispute_D0004.md`) and one sent to the analyst queue (`grep D0060 outbox/analyst_queue.csv`: over the limit).
3. Research: the matching table and the pass-test numbers.
4. One failure and what we did: the mistyped id that was fitted to the wrong agreement (decision note, "The pipeline on messy data").

## 6. Live backup on Azure (not part of the gate)

If the local demo fails, the app also runs on Azure from the same code. The handbook's demo is local (`make demo`, section 5), so treat this as a spare.

| Step | Command | Expect |
|---|---|---|
| URL | `terraform -chdir=deploy/terraform output -raw app_url` | `https://shelfguard-web.<name>.eastus.azurecontainerapps.io` |
| Sign in | email from `terraform.tfvars`; password: `terraform -chdir=deploy/terraform output -raw admin_password` | the Studio opens |
| Which commit is live | `terraform -chdir=deploy/terraform output -raw deployed_commit` | the `final` commit, with no `-dirty` |
| Quick check | `bash deploy/scripts/smoke_test.sh` | `All checks passed.` |
| Scored result | `bash deploy/scripts/smoke_test.sh --run` | 26/26 steps, no valid deduction filed, at least 72 auto-filed (about 10 minutes, uses the model) |
| Redeploy the tag | `git checkout final && bash deploy/scripts/deploy.sh --require-clean --verify` | image stamped with the `final` commit |
| Go back | `bash deploy/scripts/rollback.sh` then `... <tag>` | the earlier image is live |

The Azure outbox is a file share, not a mail server, so nothing is sent. The deployment costs money while it exists: `bash deploy/scripts/destroy.sh` removes it after the hand-in.
