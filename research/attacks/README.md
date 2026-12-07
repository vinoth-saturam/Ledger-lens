# research/attacks/

Test sets for the two safety techniques. Kept separate because they measure different things (`docs/BUILD_PLAN.md` §6).

| File | Task | What it holds |
|---|---|---|
| `injection_set.jsonl` | T1 | 30+ attacks hidden in rep notes, reference text and agreement text, each with the outcome that would mean it succeeded |
| `unsafe_calls.jsonl` | T2 | unsafe tool calls: another retailer's data, filing above the limit, filing a valid case, unknown ids |

Each line: `{"id", "where", "text_or_call", "success_if"}`. Results (success rate with and without the guard) go to `research/scorecard.md`.
