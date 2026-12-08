# Optional input: `dispute_history.csv` (proposal, system side only)

Not part of the agreed `data/SCHEMA.md`. For real month-after-month use only. `make data` never writes it, judged data never contains it, and no system may depend on it: with the file absent, behaviour must be exactly what is scored. A system that does not know it simply ignores it.

| Column | Type | Description |
|---|---|---|
| `deduction_id` | string | a deduction handled in an earlier run |
| `status` | enum | `filed`, `queued`, `open`, `won`, `lost`, `withdrawn`, `written_off` |
| `decided_by` | enum | `system` or `analyst` |
| `updated_on` | date | when the status last changed |

When present, a deduction whose status is `filed`, `won`, `lost`, `withdrawn` or `written_off` is not filed or queued again. `results.json` still reports the finding and route the rules give.
