# Decision note: match deductions to agreements with exact keys first, ask the model only about the unclear few

Team: ShelfGuard  |  Vertical: CPG (Statement 3)  |  Date: 2026-12-13

## Question

To dispute a deduction we first need the agreement it pays for. Which matching method finds it reliably without disputing valid deductions, and how do matching errors reach the findings?

## Methods compared

| Method | How it works | Cost per 100 deductions |
|---|---|---|
| A: exact keys | The agreement id or promo code written on the deduction | $0 |
| B: fuzzy | Text similarity to each agreement | $0 |
| C: model alone | The model picks for every deduction | about $1.00 |
| D: hybrid | Exact keys first; the model only for the few left; a person for any still unclear | about $0.06 |

The saved live runs below were made before the price was set, so they use the placeholder price ($5 in, $25 out per million tokens): ratios hold, absolute dollars do not. The price is now set to GPT-6.2 Sol's ($2 in, $10 out, short context, Global), so a new run reports real dollars; at that price the saved figures are about 2.5 times too high. Code: `research/experiments/matching.py`.

## Data and hand-labelled set

Made-up seed 42: 600 deductions, 535 stores, 120 agreements (plus amendments); 455 valid, 120 planted invalid or partial, 15 no agreement, 10 too few visits. We matched 100 deductions by hand, blind (`research/hand_labels.csv`): **0 disagreements with the generator** on agreements and on rep notes (18 contradict their checkbox; 42 carry no id or code; 7 name two agreements). The set holds **no no-agreement deduction**, and it is our own generator's data, so 100% is a ceiling, not a measure of difficulty. Model methods ran on these 100, clean and with typing errors in the id or code, 3 runs on `gpt-6.2-sol` (`research/experiments/live/matching.md`, 11 Dec). We have **not yet** run on another team's data.

## Results (share of the 100 right)

| Measure | A exact | B fuzzy | C model | D hybrid |
|---|---|---|---|---|
| Right, clean | 100% | 56% | 74% | 95% |
| Right, typing errors | 91% | 42% | 67% | 89% |
| Planted invalid or partial with the right finding (of 37), clean / typing errors | 37 / 28 | 31 / 23 | 29 / 22 | 36 / 30 |
| Valid wrongly disputed (of 55) | 0 | 0 | 0 | 0 |
| Valid held for the analyst (of 55), clean | 0 | 34 | 13 | 0 |
| Model calls per run, clean | 0 | 0 | 100 | 6 |

Spread over 3 runs: D 97.9% (clean) and 91.7% (typing errors) of those with an agreement; C 75.0 to 77.1% and 69.8 to 74.0%. No method disputed a valid deduction: a wrong match fails to the analyst, not to a filing. On all 600 clean deductions exact keys get 600, fuzzy alone 75% (127 of the 455 valid held for the analyst).

## Decision

We use **D, the hybrid**: near-best accuracy, the most planted findings right after exact keys (36 of 37), no valid deduction held, and the model sees 6 of 100 cases. On clean data exact keys are already perfect; the model's job is the typing-error cases. Messy data showed the first chain was not really the hybrid: a mistyped id was fitted to whichever agreement covered the cited stores and the model never saw it. `match_deductions` (now 1.2.0) marks a name one slip from a real id or code, or a second mistyped name beside a clean one, as unclear (`near_miss`, on by default).

**Pass test, no model, clean data.** Seeds 42, 7, 11, 99, 123, 913, 2026 and 4242 give identical results: agreements 100% (need 90%), finding, reason and amount 120/120 (need 85%), filed automatically and right 110/120 (need 60%), valid filed 0, evidence 110/110; 0 model calls, under 15 seconds per `make eval`. The 10 not filed are over the ₹2,00,000 limit and go to the analyst on purpose.

## The pipeline on messy data

Seed 42, typing errors in 241 of 600 references, `gpt-6.2-sol`:

| Pass-test line (need) | No model | Caps 20 / 20 | Caps 200 / 200 |
|---|---|---|---|
| Right agreements (90%) | 74.5% | 80.2% | **95.0%** |
| Planted, right finding and amount (85%) | 65.0% | 69.2% | 84.2% |
| Planted, filed automatically and right (60%) | 60.0% | 64.2% | 77.5% |
| Valid filed (0) | 1 | 1 | 1 (D0568) |
| Model calls, cost | 0 | 111, $1.15 | 273, $2.22 |

Defaults are now 200 (reference step) and 40 (agent: the handbook puts a case at 25 to 60 s). A second run on the 20-step chain (before the report steps were added) agrees within a point (94.9 / 84.2 / 78.3%, $2.24). **Not recoverable:** D0568's reference named two agreements and the noise deleted one id, so it reads as a genuine wrong-stores case. A later run on seed 7 (scorecard, "Whole chain on noisy references") shows what the three fixes in `match_deductions`, `read_deduction_references` and `apply_finding_rules` bought: right agreements 95.5% to 97.9%, planted right 104 to 113 of 120, filed automatically and right 96 to 102, valid filed 0, cost $0.99 to $0.43. A stricter rule (hold all wrong-stores filings) was measured and not built: it stops 5 of the 8 wrong ones but holds back 18 of 110 correct ones.

## Techniques, with and without (`research/scorecard.md`)

| Technique | Without | With |
|---|---|---|
| T1 injection guardrails, scripted model that obeys (14 attacks) | 10 succeed | 0 |
| T1 same attacks, live model, 3 runs | 0 of 42 | 0 of 42 |
| T2 permission hooks (29 out-of-scope attempts) | 24 succeed | 0 |
| T3 context, everything up front vs on demand (10 hard cases, one run) | 31,069 tokens, $1.60 | 13,980 tokens, $0.75 |
| T4 tracing: slow compliance step found and fixed | 5.4 s | 0.71 s, same output (7.5x) |
| T5 self-check before filing (70 seeded faults) | 60 filed wrongly, 19 valid | 0; 0 of 110 correct filings held |

On the live model the guardrails show no benefit on this set: it resisted on its own. Rep-note, agreement-file and agent attacks have not been run live. The T4 figure is re-measured on every `make eval` and moves with machine load (7.5x in the committed scorecard; 9.8x to 12.8x on earlier runs).

## What failed

- **Fuzzy alone** looked fine (75%) but holds 127 valid deductions and misses 14 of 120 planted findings.
- **The model alone** left a quarter unclear and got 29 of 37 planted findings right, against 36 for the hybrid.
- **An earlier run on `gpt-6-sol`** looked a few points better on C, but it was not saved, so we do not report it. The same holds for an earlier live check that counted 2 wrong reference picks in 60 cases; saved runs show 5 of 5 right.
- **One noisy run** of the model alone scored 52.1% with failed calls; cause not found. Our first $5 spending cap cut a run short, so we re-ran at $10 and discarded the old numbers.
- **A too-clever bulk write** went around the store's guards; rebuilt, identical output.
- **Context modes:** the cheapest flips by model, within noise; the default stays `ondemand`.

## Open questions

Do the numbers hold on another team's data (mentor hands over the folder)? Rep-note, agreement-file and agent injection attacks on a live model. Real cost of the saved live runs at the set price (they were not repeated). T3 has one live run, so no spread.

## Why some code is copied between blocks

Blocks never import each other, so each can be lifted into ROIzor alone. We repeat small helpers where needed and accept the duplication to keep every block independently reusable.
