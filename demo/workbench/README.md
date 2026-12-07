# demo/workbench/

The analyst workbench (tasks W1, W2). Any framework is allowed here. It only reads what the core wrote (`research/results.json`, `runs/`, the outbox) and writes analyst decisions to the outbox. It never computes a finding, an amount or a route.

| Screen | For | Shows |
|---|---|---|
| Analyst queue | deductions analyst | every `route = analyst` case with its exception reason, amount, retailer, age |
| Case view | deductions analyst | deduction, matched agreements and why, terms with source file, visits (checkbox vs note), compliance, sales lift, deciding rule, agent trace |
| Filed disputes | analyst, KAM | each evidence pack: letter, cited evidence, amount |
| Outcomes ledger | finance lead | filed, open, won, lost, written off; recovered by retailer and reason; auto vs analyst |
| Retailer view | key account manager | disputes, valid promotions, promotions with strong lift |
| Run health | everyone | cost, runtime, model calls, agent cases, cap hits, guardrail blocks |

See `docs/BUILD_PLAN.md` §9.
