# research/experiments/

With-and-without runs and the research comparison, one script each. `make eval` copies their offline tables into the scorecard; it never calls a model for them. Saved real-model runs are the `.md` files in `live/`, which the scorecard also copies.

| Experiment | Task | Compares |
|---|---|---|
| `matching.py` | R2 | exact keys vs fuzzy vs model vs hybrid, on all 600 and the 100 hand labels, with cost and the error-flow table |
| `injection.py` | T1 | attack success rate with and without guardrails, plus the benign pass-test drop |
| `unsafe_calls.py` | T2 | out-of-scope calls and answers blocked out of attempted, with and without hooks |
| `context.py` | T3 | tokens, cost and accuracy per hard case, with and without context management |
| `kpi_write.py` | T4 | one cost or time problem found in traces, before and after the fix |

Model-based runs are repeated 2 to 3 times; report the spread.
