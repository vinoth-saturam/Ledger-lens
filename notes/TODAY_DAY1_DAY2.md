# Today (Sun 6 Dec): Day 1 + Day 2 catch-up plan

The handbook says 7 days (5 to 11 Dec); the invite's "10-day" is not in it. Cut-off is 11 Dec either way.
Day 1 and Day 2 deliverables are both due by end of today, so the plan below finishes both. Times are blocks, not clock hours: shift to your real start.

## What must be true by tonight

| From | Deliverable (handbook section 2) | Done when |
|---|---|---|
| Day 1 | Everyone read handbook + Statement 5 | Each person can answer the 6-question quiz (section 5) |
| Day 1 | Everyone ran the sample project | `make setup`, `make sample-data`, `make sample-demo`, `make sample-eval` pass on each laptop |
| Day 1 | `data/SCHEMA.md` agreed with the other Logistics team | Same file in both repos; mentor signed off any open rule |
| Day 1 | `make data` works | `make data SEED=1 OUT=/tmp/d1` writes every table and `_key/answer_key.json` |
| Day 2 | Generated documents in place | 6 contracts (15 to 30 clauses each, varied formats, a dated rate change), notes with typos |
| Day 2 | Hand-labelled set done | 100 notes labelled blind, both labels recorded |
| Day 2 | Block design agreed | Table of blocks with input, output, settings signed by all |
| Day 2 | Simplest version of every stage runs | A skeleton block per stage, chained in `usecase.yaml`, runs on generated data |
| Always | `make check` green on `main` | Run it before every merge |

## Critical path

`SCHEMA.md` agreed -> generator writes tables + answer key -> everything else (blocks, eval, labelling) can use real data.
Until the generator exists, others work against a **tiny hand-written sample in the agreed layout** (10 rows per table, in `/tmp`, not committed) so nobody waits.

## Schedule

### Block 1: Setup (first 1 to 1.5 h, all 8 together, then split)

| Who | Task |
|---|---|
| Repo owner (1 person) | Create the team repo, clone the starter, `git remote set-url origin <team repo>`, `git push -u origin main`. If Bitbucket access fails, ask the mentor now. Do not wait |
| Everyone else | Read handbook sections 4, 5, 6, 7 and Statement 5 while waiting; then clone the team repo |
| Everyone | `make setup`, run the 3 sample commands, read `examples/sample_reviews/` blocks and manifests; put model credentials in `.env` (never commit) |
| Generator owner + SCHEMA owner | Open contact with the other team now (channel or mentor). Send them the SCHEMA draft below |

### Block 2: SCHEMA.md (1 h, 2 people + the other team's 2 people; the rest continue in parallel)

Agree and write into `data/SCHEMA.md` (layout only, never data, answer keys or seeds):

1. `task_code` to `service_code` map (7 services) and the routine codes
2. Pallet, trailer, client id formats; event_ref formats are fixed by the statement
3. How a billable note names the client (name or id) and the pallet count; abbreviation list; injection-note style
4. Contract format rules: `§n.m` numbering, rate-change wording ("effective <date>, replaces §x.y"), exclusion and excluded-client wording, free-allowance wording per unit
5. Business hours across midnight and holidays; time zone format (offset)
6. Extra tables or columns both will write; every value list
7. Any open rule (rounding, tie-break): agree it and tell the mentor to sign off

Do not block on perfection: version the file, agree the binding parts first (they are already fixed in the statement), then the rest.

### Block 3: Parallel build (about 4 to 5 h)

| Track | People | Output by end of block |
|---|---|---|
| A. Generator | 1 + 2 | `data/generate.py`: clients, warehouses, task_log (~150k), dock_events, storage, notes (~3k), invoice_lines; planted 400 billable + 150 look-alikes (30+ each type); 6 tagged cases (2+ each); answer key; `meta.json` with `auto_add_limit_inr = 25000`. Runs under 10 min. Different seed gives different documents |
| B. Contract templates | 2 (with A) | `data/templates/`: several contract layouts (clause list, table, prose), rate-change clause, exclusions; generator checks every clause still states its terms |
| C. Block design | 7 + 6 + 3 | Fill the block table (PLAN.md section 3): input, output, settings, model or not. Sign off before coding |
| D. Skeleton blocks | 3, 6, 7, 8 | Simplest working version: `load_tables`, `business_hours_clock` (real, tested), `compute_kpis`, `find_log_events`, `price_event`, `route_by_limits`, `write_invoice_lines`, `recovery_report`; stubs for `contract_to_rules`, `read_notes` (keyword rules first), `billing_judge_agent` (returns "analyst") |
| E. Labelling | 5 + 4 | Wait for first notes from the generator, **labeller sees notes only, not labels**; 100 notes: billable or not + service. Needs a note export without the answer key (generator writes the key to `_key/` only) |
| F. Eval | 5 | `research/eval.py` skeleton: reads answer key, applies the pass-test maths exactly as the statement defines it, ID_FIELDS set |

Order inside the block: A gets a first runnable `make data` within about 2 h (notes + log + key first, contracts next), so E and F can start; D uses the tiny sample until then.

### Block 4: Integrate (last 1.5 to 2 h)

1. `make data SEED=1 OUT=/tmp/d1`; time it; check planted counts match the key (400 + 150)
2. `usecase.yaml` chains the skeleton blocks; one dry run end to end on `/tmp/d1`
3. `make check` fixed and green; merge to `main`
4. Labelling status: how many of the 100 done; if short, finish first thing tomorrow
5. 15-minute standup: demo what runs, list what breaks, assign tomorrow

## Order of cuts if time runs short

Keep: SCHEMA agreed, `make data` working, one runnable chain, block table signed.
Slip to Monday morning (still before the mid-point check): the full 100 labels, contract layout variety beyond 3 formats, the tests beyond the first block.
Never slip: `make check` green on `main`; the generator (mid-point check is Monday).

## Per-person first 30 minutes

| Person | First action |
|---|---|
| Everyone | Read Statement 5 end to end, then Handbook sections 4, 5, 6 |
| 1 Generator | Read statement "Data you generate" and "Planted cases"; list the planted-case counts as a checklist |
| 2 Contracts | Draft 3 contract layouts with `§n.m` clauses and one rate change |
| 3 Time/KPIs | Write the `business_hours_clock` test cases first (midnight, holiday, weekend) |
| 4 Notes | Collect 20 example note styles (typos, abbreviations, injection, same work as a task row) for SCHEMA |
| 5 Eval | Write the pass test as code from the statement's bullet list |
| 6 Pricing | Write price_event examples: minimum charge, round-up, rate in force at event start |
| 7 Agent/graph | Read sample project agent + graph blocks and `contract/` agent helper |
| 8 Techniques | Read handbook section 7; draft the with/without table for each chosen technique |

## 5. Quiz before moving on (all 8, 10 min)

1. What is the auto-add limit and what else must be true for auto-add?
2. What does a charge equal for an event with a minimum?
3. Which refs count as "already billed"?
4. Why must the system never read `_key/`?
5. Which service uses "per started hour"?
6. What does the judge do with data we have not seen?

## Questions to settle in the first hour

1. Repo access (Bitbucket) working? Who is the repo owner?
2. Who is the mentor and how do we reach the other team?
3. Credentials for Sonnet 5.5 and GPT-6.2-Sol received?
4. Role names filled in (PLAN.md section 8)?
