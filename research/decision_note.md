# Decision note: match deductions to agreements with exact keys first, ask the model only about the unclear few

Team: ShelfGuard  |  Vertical: CPG (Statement 3)  |  Date: 2026-12-10

## Question

Retailers deduct money and say a promotion was run. To dispute the ones that were not earned, we first need the agreement each deduction pays for. Which method finds it reliably without disputing valid deductions?

## Methods compared

| Method | How it works | Cost per 100 deductions |
|---|---|---|
| A: exact keys | Match the agreement id or promo code written on the deduction | $0 |
| B: fuzzy | Text similarity to each agreement | $0 |
| C: model alone | The model picks for every deduction | about $1.00 |
| D: hybrid | Exact keys first; the model only for the few left; a person for any still unclear | about $0.06 |

Costs use the placeholder price ($5 in, $25 out per million tokens), because `MODEL_PRICE_PER_MTOK` is not set. Code: `research/experiments/matching.py`.

## Data

Made-up seed 42: 600 deductions, 8 retailers, 535 stores, 120 agreements (amendments included); 455 valid, 120 planted invalid or partial, 15 with no agreement, 10 lacking visit evidence. Model methods ran on 100 deductions we matched by hand (0 disagreements with the answer key; 42 carry no id or code, 7 name two agreements, 18 have a rep note that contradicts its checkbox, but **none is a no-agreement deduction**, so the hand set does not test that finding), clean and with typing errors in the id or code, 3 runs on `gpt-6.2-sol`. We have **not yet** run on another team's data.

## Results

Right agreement, share of the 100 hand-matched; `gpt-6.2-sol`, 3 runs, saved in `research/experiments/live/matching.md` (11 Dec). The finding rules then run on all 600 with each method's matches.

| Measure | A exact | B fuzzy | C model alone | D hybrid |
|---|---|---|---|---|
| Right, clean | 100% | 56% | 74% | 95% |
| Right, with typing errors | 91% | 42% | 67% | 89% |
| Spread over 3 runs (with an agreement), clean / typing errors | none | none | 75.0 to 77.1% / 69.8 to 74.0% | 97.9% / 91.7% |
| Planted invalid or partial with the right finding (of 37), clean / typing errors | 37 / 28 | 31 / 23 | 29 / 22 | 36 / 30 |
| Valid deductions wrongly disputed (of 55) | 0 | 0 | 0 | 0 |
| Valid deductions held for the analyst (of 55), clean | 0 | 34 | 13 | 0 |
| Model calls per run, clean | 0 | 0 | 100 | 6 |

No method disputed a valid deduction: a wrong or missing match fails to the analyst, not to a filing. What a weak method costs is analyst work and missed recoveries. On all 600 clean deductions, exact keys get 600 of 600 and fuzzy alone 75%, which would hold 127 of the 455 valid ones for the analyst. An earlier run on a second deployment (`gpt-6-sol`) was a few points better on C, but it was not saved, so it is not reported here.

## Decision

We use **D, the hybrid**: close to the best accuracy (95% clean, 89% with typing errors), the most planted findings right after clean exact keys (36 of 37), no valid deduction held for the analyst (fuzzy holds 34, the model alone 13), and it asks the model about only 6 of 100 cases. On clean data exact keys are already perfect, so the model's job is the typing-error cases. Use A alone if ids are known to be clean.

The chain was not the hybrid until messy data showed it: a mistyped id was fitted to whichever agreement covered the cited stores and the model never saw it. `match_deductions` 1.1.0 now marks a name one typing slip from a real id or code as unclear, so the model and agent get it (setting `near_miss`, on by default).

On clean data the pipeline passes on seeds 42, 7, 123 and 2026: agreements 100% (need 90%), planted finding, reason and amount 120/120 (need 85%), filed automatically and right 110/120 (need 60%), valid filed 0, evidence 110/110, with 0 model calls. The 10 planted cases not filed are over the ₹2,00,000 limit and go to the analyst on purpose.

## The pipeline on messy data

Seed 42 with typing errors in 241 of 600 references, key unchanged, `gpt-6.2-sol`:

| Pass-test line (need) | No model | Caps 20 and 20 | Caps 200 and 200 |
|---|---|---|---|
| Right agreements (90%) | 74.5% | 80.2% | **95.0%** |
| Planted, right finding and amount (85%) | 65.0% | 69.2% | 84.2% |
| Planted, filed automatically and right (60%) | 60.0% | 64.2% | 77.5% |
| Valid filed (0) | 1 | 1 | 1 (D0568) |
| Model calls, cost | 0 | 111, $1.15 | 273, $2.22 |

The caps limit how many unclear cases reach the model; at 20 most went to a person with no model look. Defaults are now 200 (reference step) and 40 (agent, since the handbook puts a case at 25 to 60 s). A second run on the 20-step `main` agrees within a point (94.9 / 84.2 / 78.3%, $2.24). **Not recoverable:** D0568's reference named two agreements and the noise deleted one id, so the rest reads as a genuine wrong-stores case. A stricter filing rule was measured and not built: holding all wrong-stores filings stops 5 of the 8 wrong ones but holds back 18 of 110 correct ones.

## Techniques (with and without)

Details: `research/scorecard.md`.

| Technique | Without | With |
|---|---|---|
| Injection guardrails, reference text, scripted model that obeys (14 attacks) | 10 succeed | 0 succeed |
| Same 14 attacks on the live model, 3 runs | 0 of 42 succeed | 0 of 42 succeed |
| Permission hooks (29 out-of-scope attempts) | 24 succeed | 0 succeed |
| Context: everything up front vs on demand (10 hard cases, one run) | 31,069 tokens, $1.60 | 13,980 tokens, $0.75 |
| Tracing: slow compliance step found and fixed (3 runs, 11 Dec) | 14.7 to 15.4 s | 1.47 to 1.59 s, same output (9.5 to 10.4x) |
| Self-check before filing (70 seeded faults in the rules' findings) | 60 filed wrongly, 19 of them valid | 0 filed wrongly; 0 of 110 correct filings held |

On the live model the guardrails show no measured benefit on this set: it resisted on its own. Rep-note, agreement-file and agent attacks have not been run live.

## What failed

- **Fuzzy alone** looked fine (75%) but would send 127 valid deductions to the analyst and miss 14 of 120 planted findings.
- **The model alone** left a quarter unclear, held 13 of 55 valid deductions for the analyst and got 29 of 37 planted findings right, against 36 for the hybrid.
- **A newer deployment** (`gpt-6.2-sol`) did not look better than `gpt-6-sol` in an earlier run, but that run was not saved, so we no longer report it.
- **One noisy run** of the model alone scored 52.1% with failed calls; cause not found.
- **Our first spending cap ($5)** cut a run short; we re-ran at $10 and discarded the old numbers.
- **A too-clever bulk write** reached around the store's guards; rebuilt, now about 10 times faster (14.7 to 15.4 s down to 1.47 to 1.59 s over 3 runs on 11 Dec) with identical output. The scorecard re-measures this on every `make eval`, so its figure moves with machine load.
- **Context modes:** the cheapest flips by model, within noise; default stays `ondemand`.
- **The hand-labelled set has a blind spot:** it holds no no-agreement deduction, and we never disagreed with the generator on it. It is our own generator's data, labelled after we had read the schema, so treat 100% as a ceiling, not a measure of how hard the task is.

## Open questions

- Do the numbers hold on another team's data? Fresh seeds 7, 11 and 99 pass; with a live model the agent was never wrong. An earlier live check counted 2 wrong reference picks in 60 forced cases, but that run was not saved, so the cases cannot be traced; the saved runs (`research/experiments/live/`) show 5 of 5 right.
- Why did one noisy run fail?
- Rep-note, agreement-file and agent injection attacks on a live model.
- Real cost per run once `MODEL_PRICE_PER_MTOK` is set. Every cost here is at the placeholder price; ratios between methods hold, absolute dollars do not.
- Context management (T3) has one live run, so no spread.

## Why some code is copied between blocks

Blocks never import each other, so each can be lifted into ROIzor alone. Small helpers are repeated where needed; we accepted the duplication to keep every block independently reusable.
