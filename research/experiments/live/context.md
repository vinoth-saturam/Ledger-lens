# Context management on a real model (azure:gpt-6.2-sol), 8 Dec 2026

`python -m research.experiments.context --data-dir data/out --live --limit 10` on seed 42: 10 forced hard cases, one run, placeholder price. One run only, so no spread.

| Arm | Cases | Right | Wrong | Unresolved | Model calls | Input tokens | Output tokens | Tokens per case | Cost (USD) | vs ondemand |
|---|---|---|---|---|---|---|---|---|---|---|
| upfront | 10 | 10 | 0 | 0 | 60 | 308233 | 2460 | 31069 | 1.6027 | 2.22x |
| ondemand | 10 | 10 | 0 | 0 | 60 | 137451 | 2351 | 13980 | 0.7460 | 1.00x |
| compact | 10 | 10 | 0 | 0 | 60 | 126918 | 2227 | 12914 | 0.6903 | 0.92x |

Real model: tokens and cost are the provider's counts at the configured price; accuracy is against the true agreement of each forced case.
total $3.0390 of $10.00
