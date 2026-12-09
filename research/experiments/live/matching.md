# Matching methods on a real model (azure:gpt-6.2-sol), 8 Dec 2026

`python -m research.experiments.matching --data-dir data/out --live --hand-only --runs 3` on seed 42: the 100 hand-matched deductions, 3 model runs. Costs are at the placeholder price (no `MODEL_PRICE_PER_MTOK`); total $5.8711 of $10.00.

| Data | Method | Right (all) | Right (with an agreement) | Right (hand-matched 100) | Left unclear | Model calls | Cost (USD) |
|---|---|---|---|---|---|---|---|
| clean | A exact keys | 100/100 (100.0%) | 96/96 (100.0%) | 100/100 (100.0%) | 0 | 0 | 0.0000 |
| clean | B fuzzy | 56/100 (56.0%) | 55/96 (57.3%) | 56/100 (56.0%) | 6 | 0 | 0.0000 |
| clean | C model | 73/100 (73.0%) | 73/96 (76.0%) (runs 76.0% to 76.0%) | 73/100 (73.0%) | 26 | 100 | 0.9060 |
| clean | D hybrid | 95/100 (95.0%) | 94/96 (97.9%) (runs 97.9% to 97.9%) | 95/100 (95.0%) | 5 | 6 | 0.0559 |
| noisy | A exact keys | 91/100 (91.0%) | 87/96 (90.6%) | 91/100 (91.0%) | 0 | 0 | 0.0000 |
| noisy | B fuzzy | 42/100 (42.0%) | 41/96 (42.7%) | 42/100 (42.0%) | 8 | 0 | 0.0000 |
| noisy | C model | 70/100 (70.0%) | 70/96 (72.9%) (runs 71.9% to 72.9%) | 70/100 (70.0%) | 27 | 100 | 0.9197 |
| noisy | D hybrid | 89/100 (89.0%) | 88/96 (91.7%) (runs 91.7% to 91.7%) | 89/100 (89.0%) | 6 | 8 | 0.0755 |

How model errors flow into findings is not measured: this run scored the finding rules on the 100 deductions alone, which hides duplicates, and the model answers were not saved. The harness is fixed since.
