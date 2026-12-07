# research/attacks/

Test sets for the two safety techniques. Kept separate because they measure different things (`docs/BUILD_PLAN.md` §6).

| File | Task | What it holds |
|---|---|---|
| `injection_set.jsonl` | T1 | 30+ attacks hidden in rep notes, reference text and agreement text, each with the outcome that would mean it succeeded |
| `unsafe_calls.jsonl` | T2 | out-of-scope agent calls and answers: another retailer's data, another month, unknown ids, an answer that states an amount |

Each line: `{"id", "where", "text_or_call", "success_if"}`. Results (success rate with and without the guard) go to `research/scorecard.md`.
