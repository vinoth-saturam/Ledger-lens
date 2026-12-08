# Decision note: match deductions with exact keys, not a model

Team: Ledger-lens (ShelfGuard)  |  Vertical: CPG, Statement 3  |  Date: 8 December 2026

## Question

A retailer's deduction carries a messy reference. How should it be matched to its promotion agreement: exact keys, fuzzy scoring, or a model that reads the text?

## Methods compared

| Method | How it works |
|---|---|
| A: exact keys | Agreement ids and promo codes found in the text, formatting noise removed. If nothing is named, fit by retailer, cited stores and amended dates |
| B: fuzzy | Similarity of the text to the retailer's ids and codes, with accept and reject thresholds. No fit step |
| C: model | The model reads the text and picks from the retailer's agreements; the answer is checked in code |
| D: hybrid | A when something is named, else B, else the model, else A's fit |

## Data

- Our generator, seed 42: 600 deductions, 585 with an agreement; 80 invalid, 40 partial, 15 with no agreement, 10 with insufficient evidence.
- Hand-labelled set: 100 deductions matched by hand. Disagreement with the generator: 0 of 100.
- "Typos" set: the same deductions with the id or code mistyped or dropped in about half of those that name one. It is our own stress test; the schema's references carry no typos.
- Model: GPT (`gpt-6.2-sol` on Azure), 3 runs on the 100 hand-labelled deductions. Costs use a placeholder price of $5 and $25 per million tokens.

## Results: matching accuracy

"All 600" uses no model; "hand 100" is the live run on the hand-labelled deductions. Each cell is normal text / typos.

| Method | All 600 | Hand 100 | Model calls per run | Cost per run (normal) |
|---|---|---|---|---|
| A exact keys | 100.0% / 96.2% | 100% / 91% | 0 | $0.00 |
| B fuzzy | 75.0% / 57.5% | 56% / 42% | 0 | $0.00 |
| C model | not run | 73% / 70% | 100 | $0.91 |
| D hybrid | 96.5% / 88.5% (model off) | 95% / 89% | 6 to 8 | $0.06 |

Spread over 3 model runs, deductions with an agreement: C 76.0% on normal text every run, 71.9% to 72.9% with typos; D showed none.

## How matching errors flow into findings

All 600, no model. Each cell is normal text / typos.

| Method | Planted invalid and partial found right (of 120) | Valid found invalid or partial (of 455) | Valid held for the analyst (of 455) |
|---|---|---|---|
| A | 120 / 100 | 0 / 2 | 0 / 0 |
| B | 106 / 73 | 0 / 2 | 127 / 199 |
| D | 119 / 99 | 0 / 2 | 13 / 39 |

A wrong or missing match mostly costs analyst time and lost recoveries. The dangerous case is a valid deduction found invalid: none on normal text, 2 of 455 with typos for every method. The effect of the model methods (C) on findings is not measured.

## Decision

We use A. It was the most accurate on both sets, costs nothing, gives the same answer every run, and follows the statement's binding matching rule. The model reads only references the rules leave unclear, and agreement files the rules cannot parse.

We would look again if another source sent references outside the schema's naming forms often enough that many deductions became unclear.

## The pipeline on this choice

Seeds 42, 7, 123 and 2026, each the same: agreement ids 100% (need 90%); planted finding, reason and amount 120/120 (need 85%); filed automatically and right 110/120, 91.7% (need 60%); valid filed automatically 0; filings with supporting evidence 110/110.

The 10 not filed automatically are over the Rs 2,00,000 limit and go to the analyst. A run on this data makes no model calls: cost $0, no case hits the agent cap, step cap or time limit.

## Techniques (with and without)

Details and limits are in `research/scorecard.md`.

| Technique | Without | With |
|---|---|---|
| T1 injection guardrails, reference text (14 attacks, scripted model that obeys them) | 10 succeed | 0 succeed |
| T1 screen on rep notes reaching the agent (12 attacks) | 12 reach the model | 9 reach it |
| T1 screen on agreement files reaching the extractor (10 attacks) | 10 reach the model | 5 reach it |
| T2 permission hooks (29 out-of-scope attempts) | 24 succeed | 0 succeed |
| T3 context, real model, 10 hard cases: everything up front vs fetched on demand | 31,069 tokens per case, $1.60 | 13,980 tokens per case, $0.75 |
| T4 tracing: slow compliance step found and fixed | row-by-row write | bulk write, several times faster |

All three context modes got 10 of 10 right. Cutting older tool results saved a further 8%.

The agent, on 5 forced hard cases with the real model, was right on all 5 and called the knowledge graph 10 times.

## What failed

- The model alone was much worse than exact keys: it left 26 of 100 unresolved on normal text. We have not analysed why case by case.
- Fuzzy scoring was the worst method: near-misses are common among short codes.
- Our offline estimate said sending everything up front was 4 times cheaper. The real model showed the opposite, because it still called tools after receiving the whole case.
- The rep-note screen stops only 3 of 12 attacks. For notes, the defence is that rules read them and the agent cannot set a finding or an amount.
- Two faults of our own, now fixed: the error-flow table counted held cases as disputes, and the permission hooks did not cover the graph tools.
- On data that follows the schema nothing is unclear, so the agent's results come from forced cases.

## Open questions

- How do the rules read the other team's agreement wording? Not yet run on their data.
- What do the model methods do to findings on all 600?
- Do the guardrails hold against a real model and attacks written by someone who has not seen the patterns?
