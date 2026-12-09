# Decision note: match deductions to agreements with exact keys first, ask the model only about the unclear few

Team: ShelfGuard  |  Vertical: CPG (Statement 3)  |  Date: 2026-12-09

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

For the model methods we used the 100 deductions we matched by hand. Our hand labels agree with the answer key on all 100 (0 disagreements). We also ran a **noisy** copy of the same 100 with typing errors in the id or code, as a stress test. Each model method ran 3 times on two deployments (`gpt-6-sol`, `gpt-6.2-sol`). We have **not yet** run on another team's data.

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

## Decision

We use D, the hybrid. It is the only method that is both close to the best accuracy and never wrongly disputes a valid deduction, and it asks the model about about 6 of 100 cases. Exact keys alone are perfect on clean data, so on data like seed 42 the model adds little. Its job is the typing-error cases, where exact keys fall to 91% and the hybrid recovers part of that gap.

We would choose differently in two cases. If ids are known to be clean and complete, use A alone and skip the model (no cost, no variance). If a retailer's ids are often mistyped, raise the share sent to the model and the share held for a person, and re-measure.

The hybrid is the setting in `usecase.yaml`. The 10 planted cases we do not file are over the ₹2,00,000 limit and go to the analyst on purpose.

## What failed

- **Fuzzy alone.** It looks reasonable (75%) and is unsafe: it matched deductions to the wrong agreement and so disputed 127 valid ones.- **The model alone.** It left about a fifth of cases unclear and wrongly disputed 12 to 13 valid deductions. A model that is confident and wrong is the costly failure here.
- **A newer deployment did not help.** `gpt-6.2-sol` scored a little lower than `gpt-6-sol` alone and about the same in the hybrid. We keep both in this note and did not tune for either.
- **One broken run.** In the typing-error set, one run of the model alone scored 52.1% and made 91 of 100 calls, so some calls failed. We did not find the cause. The other runs are not affected.
- **A first spending cap too low.** The first matching run hit its $5 cap and left the typing-error rows incomplete. We re-ran at $10. Earlier numbers were discarded.
- **Context modes.** Which way of giving the agent a case is cheapest flips by model (upfront was cheapest on Sonnet 5.5; on `gpt-6-sol` compact was best on accuracy). The differences are within noise, so the default stays `ondemand`.
- **A write that was too clever.** Our first fast bulk write for the KPI step reached around the store's guards. It was rejected and rebuilt to use a single query with a normal fallback. The step is now 5.0 times faster (12.6 s to 2.5 s) with identical output.

## Open questions

- Do the numbers hold on another team's data and on fresh seeds? Seed 42 has no genuinely unclear cases, so the agent is barely exercised.
- Why did one noisy run of the model alone fail? Likely failed calls; not confirmed.
- The 15 injection attacks aimed at the agent and the model extractor have not been run on a live model. The reference-text guardrail is measured with a scripted model only (10 of 14 attacks work without it, 0 with it).
- Does the hybrid's advantage grow as the typing-error rate rises, and where does exact-keys-only stop being enough?
- Real cost per run once `MODEL_PRICE_PER_MTOK` is set.

## Why some code is copied between blocks

Blocks never import each other, so each one can be lifted into ROIzor alone. Small helpers are therefore repeated in the blocks that need them instead of living in a shared module. We accepted the duplication to keep every block independently reusable.
