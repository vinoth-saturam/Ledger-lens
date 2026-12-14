# Context management on a real model (azure:gpt-6.2-sol), 8 and 14 Dec 2026

`python -m research.experiments.context --data-dir data/out --live --limit 10` on seed 42: the same 10 forced hard cases, placeholder price. The first table is the single run of 8 Dec; the second is three repeat runs of 14 Dec, to show the spread.

## Run of 8 Dec (one run)

| Arm | Cases | Right | Wrong | Unresolved | Model calls | Input tokens | Output tokens | Tokens per case | Cost (USD) | vs ondemand |
|---|---|---|---|---|---|---|---|---|---|---|
| upfront | 10 | 10 | 0 | 0 | 60 | 308233 | 2460 | 31069 | 1.6027 | 2.22x |
| ondemand | 10 | 10 | 0 | 0 | 60 | 137451 | 2351 | 13980 | 0.7460 | 1.00x |
| compact | 10 | 10 | 0 | 0 | 60 | 126918 | 2227 | 12914 | 0.6903 | 0.92x |

## Three repeat runs of 14 Dec

| Arm | Run | Right | Model calls | Tokens per case | Cost (USD) | vs ondemand |
|---|---|---|---|---|---|---|
| upfront | 1 | 10 of 10 | 60 | 29471 | 1.5255 | 2.11x |
| upfront | 2 | 10 of 10 | 60 | 29506 | 1.5281 | 2.11x |
| upfront | 3 | 10 of 10 | 60 | 29395 | 1.5188 | 2.09x |
| ondemand | 1 | 10 of 10 | 60 | 13984 | 0.7446 | 1.00x |
| ondemand | 2 | 10 of 10 | 60 | 13990 | 0.7449 | 1.00x |
| ondemand | 3 | 10 of 10 | 60 | 14041 | 0.7527 | 1.00x |
| compact | 1 | 10 of 10 | 60 | 12873 | 0.6887 | 0.92x |
| compact | 2 | 10 of 10 | 60 | 12932 | 0.6908 | 0.92x |
| compact | 3 | 10 of 10 | 60 | 12918 | 0.6900 | 0.92x |

## Spread over all four runs

| Arm | Tokens per case (min to max) | vs ondemand (min to max) | Right |
|---|---|---|---|
| upfront | 29,395 to 31,069 | 2.09x to 2.22x | 10 of 10 in all 4 runs |
| ondemand | 13,980 to 14,041 | 1.00x to 1.00x | 10 of 10 in all 4 runs |
| compact | 12,873 to 12,932 | 0.92x to 0.92x | 10 of 10 in all 4 runs |

Real model: tokens and cost are the provider's counts at the configured price; accuracy is against the true agreement of each forced case.

Reading: giving the agent the whole case file up front costs about twice the tokens of letting it fetch what it needs (2.09x to 2.22x over four runs), with the same accuracy (10 of 10 in every arm and every run). Compact is about 8% cheaper than on demand. So the saving is in cost, not accuracy. The pipeline uses the on-demand mode (the block default).

Limits: one model, one seed, the same 10 cases in every run, so the repeats show the number is stable, not that it holds on other data. Accuracy was 10 of 10 in every arm, so these cases cannot show an accuracy difference.

Spend: the four runs cost $11.92 in all.
