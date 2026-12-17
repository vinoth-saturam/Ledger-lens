# Process checklist: the organisers' "are you heading in the right direction?" list, mapped to this repo

Source: the organisers' one-page process note (generator = the exam, system = the student, eval = the teacher). The handbook and statement win if anything here differs; the full requirement list is `docs/HANDBOOK_ALIGNMENT.md`. Status as of 15 Dec 2026, checked on `main` at `5965a68` (the `final` tag).

## 1. The nine "check yourselves" boxes

| # | Box | Status | Where, and how to check |
|---|---|---|---|
| 1 | `make data` makes every table, every document and the key; self-checks pass | done | `data/generate.py`, `data/gen/checks.py` (the oracle recomputes findings from the files). `make data SEED=n OUT=dir` |
| 2 | Hand-labelled set done, disagreement rate known, generator fixed | done | `research/hand_labels.csv`: 100 labels, 0 disagreements. Items were picked with the key so every finding and tag appears; labels were made without it |
| 3 | Every stage runs end to end | done | `usecase/usecase.yaml`: 27 steps. `make demo DATA_DIR=dir` prints "Run ok: 27/27 steps" |
| 4 | `make eval` writes `results.json` and `scorecard.md`; `make demo` runs | done | `make eval DATA_DIR=dir`; also runs with `_key/` removed |
| 5 | At least one block passes the contract test | done | all 30 blocks: `tests/test_contract.py` (inside `make check`) |
| 6 | Ran on the other team's data and fixed what broke | done | `research/other_team_seed6000.md`; the fix it led to is the empty-load guard in `load_tables` |
| 7 | Agent in place, only for unclear cases, with a cap and a fallback | done | `review_unclear_cases`, `max_agent_cases` = 40; tests for step cap, model error, over-cap, used-up budget |
| 8 | Approval step or limits in place | done | `route_by_limits` (limit from `meta.json`), analyst queue from `file_disputes`; no approval step for this statement |
| 9 | Chosen techniques in place | done | T1 injection, T2 permissions, T3 context, T4 tracing, T5 self-check; each with a with-and-without table in `research/scorecard.md` |

## 2. The ten steps

| Step | What the note asks | Repo |
|---|---|---|
| 0 | `data/SCHEMA.md` committed unchanged; the statement wins | organisers' v1, no later edits; §13 sign-off table is empty (needs real names and dates) |
| 1 | Generator: truth first, exact planted counts, key in `_key/`, self-check, new seed gives new data | `data/generate.py`, `data/gen/`; counts checked by the oracle; a different seed gives different agreements |
| 2 | About 100 items labelled blind; fix the generator, not the key | `research/hand_labels.py`, `label_helper.py`, `hand_labels.csv` |
| 3 | One function per block; `usecase.yaml` chains them | `blocks/` (30), `usecase/usecase.yaml`; `docs/INTERFACES.md` for the shared shapes |
| 4 | Simplest version first, rules and code | every block runs offline with no model key |
| 5 | Agent only where rules cannot decide, capped, falls back, never stops the run | see box 7; fallback sends the case to the analyst, never to auto-filing |
| 6 | `make eval` unattended, writes `results.json` and `scorecard.md` with pass/fail and the cases we got wrong | `research/eval.py`; scorecard sections "Pass test" and "Cases we got wrong" |
| 7 | Improve with the scorecard; decide whose mistake; fix the type of problem | decision note, "The pipeline on messy data": fixes by type (near-miss ids, held multi-candidate picks, empty-load guard) |
| 8 | Research question, with accuracy, cost, effect on decisions; each technique with and without | `research/decision_note.md`, scorecard "Research: matching methods" and T1 to T5 |
| 9 | Run on the other team's data | box 6 |
| 10 | Judges use secret seeds, no key, their own scorer | the system never reads `_key/` (the store refuses it); same pass-test lines in `research/eval.py` |

## 3. Mid-point list (what the mentor sees)

| Item | Status | Where |
|---|---|---|
| Generator: sizes and planted counts met | done | `data/gen/checks.py` `run_all` recomputes every finding, reason, amount and tag from the written files and fails `make data` on a mismatch. Tested: changing one key value makes it report problems |
| Unplanted rows need no action | done | the same oracle; on every seed `Valid filed = 0` and 455 valid stay `none` |
| Documents change with the seed | done | `A001.md` differs between seeds 3131 and 3132 |
| Run under 10 minutes | done | 2.6 to 3.9 s |
| Answer key, hand set with its disagreement rate | done | `_key/answer_key.json`; `research/hand_labels.csv` (0 disagreements) |
| First `results.json` and scorecard; one block passing the contract test | done | `research/results.json`, `research/scorecard.md`; `tests/test_contract.py` |
| Run on the other team's folder and fix what breaks | done | `research/other_team_seed6000.md` |
| The 15-minute meeting with the mentor itself | people | not something the repo can show |

## 4. Using `data/SCHEMA.md` (organisers' v1)

| Instruction | Status |
|---|---|
| Commit it unchanged | done: only the organisers' v1 in its history |
| The statement wins where they differ | followed; `CLAUDE.md` says the same |
| Build the generator to it, each guarantee a self-check that fails `make data` | done: `data/gen/checks.py`, 826 lines, §9 guarantees (fees in 500s, 1.05 x fee margin, limit gap, ties, tag minimums, decoys) |
| Build the system to everything the file allows | done: naming forms (§6), empty `out_of_stock` (C4), sales grain (C3), undecided case keeps its best finding and goes to the analyst (§10, `route_by_limits`), evidence for two promotions cites both files (a two-promotion over-fee filing cites A090 and A105) |
| "Choices made for you" C1 to C5: build to the default | followed (see below); no switch was agreed, so the file stays at v1 |
| Sign-off table (§13) | **empty**; needs real names and dates from the two teams and the mentor |

Defaults and what we do about them:

| Choice | Default | Our handling |
|---|---|---|
| C1 misspelt ids | no typos in `reference_text` | the clean runs follow it. The noisy runs add typos on purpose as a stress test beyond the default; the decision note says so |
| C2 amendment values | full new values | `consolidate_amendments` reads full values. Add/remove-a-store wording (the alternative) is not handled, because it was not chosen |
| C3 sales grain | only pairs covered by an agreement | `compute_compliance_kpis` |
| C4 empty `out_of_stock` | does not count | `compute_compliance_kpis` |
| C5 `amended` tag | any amended agreement | scorecard counts 200 amended on seed 3131 |

## 5. What is still open

The list that matters tonight is `docs/SUBMISSION_CHECKLIST.md` section 2: the five-minute video, telling the mentor about the `contract/store.py` `write_query` addition, and the `data/SCHEMA.md` §13 sign-off.

## 6. Re-run before the hand-in

```bash
make check
make data SEED=1001 OUT=data/out
make eval DATA_DIR=data/out        # expect: Run ok: 27/27 steps; five PASS lines in research/scorecard.md
make demo DATA_DIR=data/out        # expect: Run ok: 27/27 steps; outbox/ unchanged
rm -rf data/out/_key && make eval DATA_DIR=data/out   # expect: results.json written, scoring skipped
```
