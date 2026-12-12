# Matching methods on a real model (azure:gpt-6.2-sol), 11 Dec 2026

`MODEL_BUDGET_USD=8 python -m research.experiments.matching --data-dir data/out --live --hand-only --runs 3` on seed 42: the 100 hand-matched deductions, 3 model runs. The finding rules run on all 600 deductions (the other 500 keep their exact-key match), so duplicates are judged correctly. Costs are at the placeholder price (no `MODEL_PRICE_PER_MTOK`); total $5.8777 of $8.00.

| Data | Method | Right (all) | Right (with an agreement) | Right (hand-matched 100) | Left unclear | Model calls | Cost (USD) |
|---|---|---|---|---|---|---|---|
| clean | A exact keys | 100/100 (100.0%) | 96/96 (100.0%) | 100/100 (100.0%) | 0 | 0 | 0.0000 |
| clean | B fuzzy | 56/100 (56.0%) | 55/96 (57.3%) | 56/100 (56.0%) | 6 | 0 | 0.0000 |
| clean | C model | 74/100 (74.0%) | 74/96 (77.1%) (runs 75.0% to 77.1%) | 74/100 (74.0%) | 25 | 100 | 0.9094 |
| clean | D hybrid | 95/100 (95.0%) | 94/96 (97.9%) (runs 97.9% to 97.9%) | 95/100 (95.0%) | 5 | 6 | 0.0547 |
| noisy | A exact keys | 91/100 (91.0%) | 87/96 (90.6%) | 91/100 (91.0%) | 0 | 0 | 0.0000 |
| noisy | B fuzzy | 42/100 (42.0%) | 41/96 (42.7%) | 42/100 (42.0%) | 8 | 0 | 0.0000 |
| noisy | C model | 67/100 (67.0%) | 67/96 (69.8%) (runs 69.8% to 74.0%) | 67/100 (67.0%) | 28 | 100 | 0.9220 |
| noisy | D hybrid | 89/100 (89.0%) | 88/96 (91.7%) (runs 91.7% to 91.7%) | 89/100 (89.0%) | 6 | 8 | 0.0732 |

How wrong matches flow into findings (the finding rules run on each method's matches):

| Data | Method | Wrong matches | ...still a right finding | Planted with right finding | Valid found invalid or partial | Valid held for the analyst |
|---|---|---|---|---|---|---|
| clean | A exact keys | 0 | 0 | 37/37 | 0/55 | 0/55 |
| clean | B fuzzy | 38 | 0 | 31/37 | 0/55 | 34/55 |
| clean | C model | 1 | 0 | 29/37 | 0/55 | 13/55 |
| clean | D hybrid | 0 | 0 | 36/37 | 0/55 | 0/55 |
| noisy | A exact keys | 9 | 0 | 28/37 | 0/55 | 0/55 |
| noisy | B fuzzy | 50 | 0 | 23/37 | 0/55 | 38/55 |
| noisy | C model | 5 | 0 | 22/37 | 0/55 | 13/55 |
| noisy | D hybrid | 5 | 0 | 30/37 | 0/55 | 0/55 |

Model methods ran 3 time(s); the range is over those runs. Replies vary a little between runs.
The noisy set is the same deductions with synthetic typing errors in the id or code; it is a stress test, not the judges' data.

