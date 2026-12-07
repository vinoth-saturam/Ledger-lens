# research/experiments/

With-and-without runs and the research comparison. One folder or script per experiment; each writes a small table that `research/eval.py` copies into the scorecard.

| Experiment | Task | Compares |
|---|---|---|
| `matching/` | R2 | exact keys vs fuzzy vs model vs hybrid, on all 600 and the 100 hand labels, with cost and the error-flow table |
| `injection/` | T1 | attack success rate with and without guardrails, plus the benign pass-test drop |
| `permissions/` | T2 | unsafe calls blocked out of attempted, with and without hooks |
| `durable/` | T3 | steps, model calls, cost and duplicate filings repeated after a forced crash |
| `tracing/` | T4 | one cost or time problem found in traces, before and after the fix |
| `model_split/` | T5 | cost and accuracy per small/large split (backup) |

Model-based runs are repeated 2 to 3 times; report the spread.
