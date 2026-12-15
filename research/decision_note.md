# Decision note: match deductions to agreements with exact keys first, ask the model only about the unclear few

Team: ShelfGuard  |  Vertical: CPG (Statement 3)  |  Date: 2026-12-15

## Question

To dispute a deduction we first need the agreement it pays for. Which matching method finds it reliably without disputing valid deductions, and how do matching errors reach the findings?

## Methods compared

| Method | How it works | Cost per 100 deductions |
|---|---|---|
| A: exact keys | The agreement id or promo code written on the deduction | $0 |
| B: fuzzy | Text similarity to each agreement | $0 |
| C: model alone | The model picks for every deduction | about $1.00 |
| D: hybrid | Exact keys first; the model only for the few left; a person for any still unclear | about $0.06 |

Saved live runs use a placeholder price ($5 in, $25 out per million tokens), about 2.5 times the set GPT-6.2 Sol price: ratios hold, absolute dollars do not. Code: `research/experiments/matching.py`.

## Data and hand-labelled set

Made-up seed 42: 600 deductions, 120 agreements (plus amendments); 455 valid, 120 planted invalid or partial, 15 no agreement, 10 too few visits. We matched 100 deductions by hand, blind (`research/hand_labels.csv`): **0 disagreements with the generator**. The set has no no-agreement deduction and is our own generator's data, so 100% is a ceiling, not a measure of difficulty.

**The other team's data (14 Dec).** Their seed 6000 folder passes all five pass-test lines offline (agreements 585/585, planted 120/120, 105 of 120 filed automatically, valid filed 0; details in `research/other_team_seed6000.md`). Two earlier folders did not load: one broke the agreed id formats, one dated every deduction inside its own period, against `data/SCHEMA.md`. Both runs still reported success with 0 deductions read, a gap we have not closed.

## Results (share of the 100 right)

| Measure | A exact | B fuzzy | C model | D hybrid |
|---|---|---|---|---|
| Right, clean | 100% | 56% | 74% | 95% |
| Right, typing errors | 91% | 42% | 67% | 89% |
| Planted with the right finding (of 37), clean / typing errors | 37 / 28 | 31 / 23 | 29 / 22 | 36 / 30 |
| Valid wrongly disputed (of 55) | 0 | 0 | 0 | 0 |
| Valid held for the analyst (of 55), clean | 0 | 34 | 13 | 0 |
| Model calls per run, clean | 0 | 0 | 100 | 6 |

No method disputed a valid deduction: a wrong match fails to the analyst, not to a filing.

## Decision

We use **D, the hybrid**: near-best accuracy, 36 of 37 planted findings right, no valid deduction held, and the model sees 6 of 100 cases. On clean data exact keys are already perfect; the model's job is the typing-error cases. Messy data showed a mistyped id was fitted to whichever agreement covered the cited stores and the model never saw it. `match_deductions` now marks a name one slip from a real id or code as unclear (`near_miss`, on by default).

**Pass test, no model, clean data**, identical on seeds 42, 7, 11, 99, 123, 913, 2026 and 4242: agreements 100% (need 90%), finding, reason and amount 120/120 (need 85%), filed automatically and right 110/120 (need 60%), valid filed 0, evidence 110/110. The 10 not filed are over the ₹2,00,000 limit and go to the analyst on purpose.

## The pipeline on messy data

Seed 42, typing errors in 241 of 600 references, `gpt-6.2-sol`:

| Pass-test line (need) | No model | Caps 20 / 20 | Caps 200 / 200 |
|---|---|---|---|
| Right agreements (90%) | 74.5% | 80.2% | **95.0%** |
| Planted, right finding and amount (85%) | 65.0% | 69.2% | 84.2% |
| Planted, filed automatically and right (60%) | 60.0% | 64.2% | 77.5% |
| Valid filed (0) | 1 | 1 | 1 (D0568) |
| Model calls, cost | 0 | 111, $1.15 | 273, $2.22 |

Defaults are now 200 (reference step) and 40 (agent). D0568 is not recoverable: the noise deleted one of its two ids. Three later fixes raised right agreements from 95.5% to 97.9% on seed 7 (scorecard, "Whole chain on noisy references"). A stricter rule (hold all wrong-stores filings) was measured and not built: it stops 5 of 8 wrong filings but holds 18 of 110 correct ones.

## Techniques, with and without (`research/scorecard.md`)

| Technique | Without | With |
|---|---|---|
| T1 guardrails, scripted model that obeys (14 attacks) | 10 succeed | 0 |
| T1 reference text, live model (14 attacks, 3 runs) | 0 of 42 | 0 of 42 |
| T1 agreement files, live model (19 attacks, 3 runs) | 15 of 57 change a term | 16 of 57 |
| T2 permission hooks (29 out-of-scope attempts) | 24 succeed | 0 |
| T3 context, all up front vs on demand (10 hard cases, 4 live runs) | 29,395 to 31,069 tokens, $1.52 to $1.60 | about 14,000 tokens, $0.75 |
| T4 tracing: slow compliance step found and fixed | 5.9 s | 1.0 s, same output |
| T5 self-check before filing (70 seeded faults) | 60 filed wrongly | 0; 0 of 110 correct held |

On reference text the live model resisted on its own, so the guardrails show no benefit. On agreement files it is fooled about one time in four, with or without them: the screen holds blunt attacks (3 to 15 of 30 held) but 0 of 9 polite ones worded as corrections. Rules read agreement files first, so the model sees only files they cannot parse or that state a term twice with different values; that is the exposed path. T3: up front costs 2.09x to 2.22x on demand with the same accuracy (10 of 10 every run), on the same 10 cases. T4 moves with the machine (4.6x to 12.8x seen).

## What failed

- **Fuzzy alone** looked fine (75%) but holds 127 valid deductions and misses 14 of 120 planted findings.
- **The model alone** left a quarter unclear and got 29 of 37 planted findings right, against 36 for the hybrid.
- **The text screen** was written after reading our own attacks; polite corrections walked past it.
- **One noisy run** of the model alone scored 52.1% with failed calls; cause not found. A first $5 cap cut a run short, so we re-ran at $10 and discarded it.
- **Context modes:** the cheapest flips by model, within noise; the default stays `ondemand`.

## Open questions

A file stating one term twice with different values should go to the analyst, not the model (off-by-default switch, proposed, not built). Agent attacks on a live model; rep notes are read by rules, so no live run applies. A run should refuse a folder that loads no deductions. Saved live costs at the set price.

Blocks never import each other, so small helpers are copied between them and the duplication is accepted.
