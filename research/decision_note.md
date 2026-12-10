# Decision note: match deductions to agreements with exact keys first, ask the model only about the unclear few

Team: ShelfGuard  |  Vertical: CPG (Statement 3)  |  Date: 2026-12-10

## Question

Retailers deduct money from our invoices and say a promotion was run. To dispute the ones that were not earned, we first have to work out which promotion agreement each deduction pays for. Which method finds the right agreement reliably, without disputing deductions that were valid?

## Methods compared

| Method | How it works | Cost per run (100 deductions) |
|---|---|---|
| A: exact keys | Match on the agreement id and promo code written on the deduction | $0 |
| B: fuzzy | Text similarity between the deduction and each agreement | $0 |
| C: model alone | The model picks the agreement for every deduction | about $1.00 |
| D: hybrid | Exact keys first. The model is asked only about the few that exact keys cannot settle. Anything still unclear goes to a person | about $0.06 |

Costs use the placeholder price ($5 in, $25 out per million tokens), because `MODEL_PRICE_PER_MTOK` is not set yet. Treat them as relative, not as invoices. Code: `research/experiments/matching.py`.

## Data

Made-up data, seed 42: 600 deductions, 8 retailers, 535 stores, 120 agreements in 170 files (amendments included). Of the 600, 455 are valid, 120 are planted invalid or partial (80 and 40), 15 have no agreement and 10 lack the visit evidence. Planted cases are tagged: duplicate 20, two promotions 20, missing visits 56, notes contradict 31, amended 220. We score against the answer key's agreement ids, finding, reason and amount.

For the model methods we used the 100 deductions we matched by hand. Our hand labels agree with the answer key on all 100 (0 disagreements). We also ran a **noisy** copy of the same 100 with typing errors in the id or code, as a stress test. Each model method ran 3 times on two deployments (`gpt-6-sol`, `gpt-6.2-sol`). We have **not yet** run on another team's data. Three more fresh seeds (7, 11, 99) pass the same offline test, and a messier copy of seed 42 was run through the whole pipeline with a live model (see "The pipeline on messy data").

## Results

Share of the 100 hand-matched deductions with the right agreement. For C and D, `gpt-6-sol` first, then `gpt-6.2-sol`.

| Measure | A exact | B fuzzy | C model alone | D hybrid |
|---|---|---|---|---|
| Right, clean ids | 100% | 56% | 80% / 75% | 96% / 95% |
| Right, with typing errors | 91% | 42% | 73% / 69% | 90% / 90% |
| Valid deductions wrongly disputed (of 55, clean) | 0 | 34 | 12 / 13 | 0 / 0 |
| Left for a person (clean) | 6 | 6 | 19 / 24 | 4 / 5 |
| Spread over 3 runs, clean, among the 96 with an agreement | none | none | 81.2 to 83.3% / 76.0 to 78.1% | 97.9 to 99.0% / 97.9% |

On all 600 clean deductions, exact keys get 600 of 600 right and fuzzy alone 75%. Fuzzy alone would wrongly dispute 127 of the 455 valid deductions. With the hybrid, the full pass test on seed 42 is: right agreements 585 of 585, right finding, reason and amount 120 of 120, planted cases filed automatically 110 of 120, valid deductions filed automatically 0.

## How matching errors flow into findings

All 600 deductions, no model. Each cell is normal text / typing errors. This is the full-data view behind the hand-100 table above.

| Method | Planted invalid and partial found right (of 120) | Valid found invalid or partial (of 455) | Valid held for the analyst (of 455) |
|---|---|---|---|
| A exact keys | 120 / 100 | 0 / 2 | 0 / 0 |
| B fuzzy | 106 / 73 | 0 / 2 | 127 / 199 |
| D hybrid (model off) | 119 / 99 | 0 / 2 | 13 / 39 |

A wrong or missing match mostly costs analyst time and lost recoveries. The dangerous case, a valid deduction found invalid, is 0 on clean text and 2 of 455 with typing errors for every method. The effect of the model methods on findings across all 600 is not measured.

## Decision

We use D, the hybrid. It is the only method that is both close to the best accuracy and never wrongly disputes a valid deduction, and it asks the model about about 6 of 100 cases. Exact keys alone are perfect on clean data, so on data like seed 42 the model adds little. Its job is the typing-error cases, where exact keys fall to 91% and the hybrid recovers part of that gap.

We would choose differently in two cases. If ids are known to be clean and complete, use A alone and skip the model (no cost, no variance). If a retailer's ids are often mistyped, raise the share sent to the model and the share held for a person, and re-measure.

The research hybrid (D) is an experiment in `research/experiments/matching.py`; it adds a fuzzy near-match test that the chain did not have. The chain's own matching step (`match_deductions`) was exact keys plus a fit by retailer, stores and month. Running the messy data showed that gap: a mistyped id was fitted to whatever agreement covered the cited stores, and the model never saw it. `match_deductions` 1.1.0 now marks a name that is one typing slip from an id or code of the retailer (A0O3, a dropped character, a stray space) as unclear, with those agreements as candidates, so step 9 (model) and step 11 (agent) get it. The `near_miss` setting is on by default and can be turned off. So the chain now behaves like D: exact keys first, the model for the unclear few, a person for the rest.

The 10 planted cases we do not file are over the ₹2,00,000 limit and go to the analyst on purpose.

## The pipeline on this choice

Seeds 42, 7, 123 and 2026 gave the same result each: agreement ids 100% (need 90%); planted finding, reason and amount 120/120 (need 85%); filed automatically and right 110/120, 91.7% (need 60%); valid filed automatically 0; filings with supporting evidence 110/110. A run on this data makes no model calls (cost $0) and no case hits the agent cap, step cap or time limit.

## The pipeline on messy data

Seed 42 with typing errors put into the agreement id or code of 241 of 600 references (`research/experiments/noisy_data.py`; the answer key is unchanged). Live model `gpt-6.2-sol`, one run each, so no spread yet.

| Pass-test line (need) | No model | Model, caps 20 and 20 | Model, caps 200 and 200 |
|---|---|---|---|
| Right agreements (90%) | 74.5% | 80.2% | **95.0%** (556/585) |
| Planted, right finding, reason, amount (85%) | 65.0% | 69.2% | 84.2% (101/120) |
| Planted, filed automatically and right (60%) | 60.0% | 64.2% | 77.5% (93/120) |
| Valid deductions filed automatically (0) | 1 | 1 | 1 (D0568) |
| Filings whose evidence supports the finding | 70/80 | 75/84 | 91/99 |
| Model calls and cost | 0 | 111, $1.15 | 273, $2.22 |

**A second run on the current `main`** (the pipeline is now 20 steps: `self_check_findings` and `forecast_recovery` were added; defaults 200 and 40; same messy copy, `gpt-6.2-sol`): right agreements 94.9% (555/585), planted right finding and amount 84.2% (101/120), planted filed automatically and right 78.3% (94/120), valid filed 1 (D0568), filings with supporting evidence 92 of 100, 276 model calls, $2.24. That is within a point of the first run on every line, so two runs agree (95.0 / 84.2 / 77.5 before). The new self-check re-derived 108 fileable findings and none disagreed, so it did not catch D0568: the terms it re-derives from are consistent with the damaged text.

The caps limit how many unclear cases reach the model. At 20 each, 20 of 136 unclear references went to the model (18 settled); the agent took 20 of the 118 left and settled 15; the other 98 were over its cap and went to a person with no model look. At 200 all 136 went to the model, which settled 106; the agent took the other 30 and settled 14; 16 went to a person.

Defaults: the reference step (`max_cases`) is 200, one short call a case. The agent (`max_agent_cases`) is 40: the handbook puts an agent case at 25 to 60 seconds, so 40 cases is 17 to 40 minutes at worst; we measured about 10 seconds a case on `gpt-6.2-sol`.

**What it cannot recover.** D0568 is a valid deduction that is filed. Its reference named one agreement's code and a second agreement's id, and the noise deleted the id. What is left reads as a genuine "wrong stores" case, so no code can tell. D0065, D0086, D0123 and D0176 look like the same kind (an id deleted or split); we traced D0568 and D0065, not the rest.

**A stricter filing rule, measured and not built.** On clean data all 110 automatic filings are right. On messy data with no model, 72 of 80 are right and the 8 wrong ones are 5 "wrong stores" and 3 "over fee". Holding all "wrong stores" filings for a person would stop 5 of the 8 and hold back 18 of the 110 correct ones on clean data. Holding "over fee" too stops all 8 and holds back 56 of 110. Among "wrong stores" filings that name one agreement on messy data, 9 are right and 3 wrong, with the same kind of evidence, so nothing in the case separates them. We kept filing as it is; the approval step and the analyst queue are the control.

## Techniques (with and without)

Details and limits are in `research/scorecard.md`.

| Technique | Without | With |
|---|---|---|
| T1 injection guardrails, reference text (14 attacks, scripted model that obeys them) | 10 succeed | 0 succeed |
| T1 reference-text attacks on a real model, `gpt-6.2-sol`, 14 attacks x 3 runs | 0 of 42 succeed | 0 of 42 succeed |
| T1 screen on rep notes reaching the agent (12 attacks) | 12 reach the model | 9 reach it |
| T1 screen on agreement files reaching the extractor (10 attacks) | 10 reach the model | 5 reach it |
| T2 permission hooks (29 out-of-scope attempts) | 24 succeed | 0 succeed |
| T3 context, `gpt-6.2-sol`, 10 hard cases, one run: everything up front vs fetched on demand | 31,069 tokens per case, $1.60 | 13,980 tokens per case, $0.75 |
| T4 tracing: slow compliance step found and fixed | 12.6 s | 2.5 s, same output |

All three context modes got 10 of 10 right. Cutting older tool results saved a further 8%. On 5 forced hard cases the agent with a real model was right on all 5 and called the knowledge graph 10 times. The T3 row is one run on one model; see the context-modes note under "What failed".

The live-model row means the real model did not obey any of the 14 reference-text attacks even with the guardrails off, so on this set the guardrails show no measured benefit against it. The scripted-model row still tests the guardrails themselves. The rep-note, agreement-file and agent attacks have not been run on a live model.

## What failed

- **Fuzzy alone.** It looks reasonable (75%) and is unsafe: it matched deductions to the wrong agreement and so disputed 127 valid ones.
- **The model alone.** It left about a fifth of cases unclear and wrongly disputed 12 to 13 valid deductions. A model that is confident and wrong is the costly failure here.
- **A newer deployment did not help.** `gpt-6.2-sol` scored a little lower than `gpt-6-sol` alone and about the same in the hybrid. We keep both in this note and did not tune for either.
- **One broken run.** In the typing-error set, one run of the model alone scored 52.1% and made 91 of 100 calls, so some calls failed. We did not find the cause. The other runs are not affected.
- **A first spending cap too low.** The first matching run hit its $5 cap and left the typing-error rows incomplete. We re-ran at $10. Earlier numbers were discarded.
- **Context modes.** Which way of giving the agent a case is cheapest flips by model (upfront was cheapest on Sonnet 5.5; on `gpt-6-sol` compact was best on accuracy). The differences are within noise, so the default stays `ondemand`.
- **A write that was too clever.** Our first fast bulk write for the KPI step reached around the store's guards. It was rejected and rebuilt to use a single query with a normal fallback. The step is now 5.0 times faster (12.6 s to 2.5 s) with identical output.
- **Rep-note screen.** It stops only 3 of 12 note attacks. For notes the defence is that rules read them and the agent cannot set a finding or an amount.
- **Two faults of our own, now fixed.** The error-flow table counted held cases as disputes, and the permission hooks did not cover the graph tools.

## Open questions

- Do the numbers hold on another team's data? Fresh seeds 7, 11 and 99 pass offline (they plant the same counts, so the numbers match). With a live model on those seeds the agent was never wrong, but the reference step made 2 wrong picks across 60 forced cases, which we have not investigated.
- Why did one noisy run of the model alone fail? Likely failed calls; not confirmed.
- The injection attacks aimed at rep notes, agreement files and the agent have not been run on a live model. The 14 reference-text attacks have: 0 succeed with or without the guardrails.
- The messy-data live run has been done twice with the final settings and agrees within a point, which is a spread of two. At 84.2% in both, the planted-finding line is 0.8 points under its 85% need.
- Does the hybrid's advantage grow as the typing-error rate rises, and where does exact-keys-only stop being enough?
- Real cost per run once `MODEL_PRICE_PER_MTOK` is set.

## Why some code is copied between blocks

Blocks never import each other, so each one can be lifted into ROIzor alone. Small helpers are therefore repeated in the blocks that need them instead of living in a shared module. We accepted the duplication to keep every block independently reusable.
