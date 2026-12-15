# Run on the other team's data (seed 6000)

Their generator's folder `shelfguard-seed-6000` (seed 6000, `as_of_date` 2026-12-31, 600 deductions, 138 agreement files), run on `main` at `4b7008c` (26 steps), 14 and 15 Dec 2026. Their answer key was used only by the scorer, never by the pipeline.

```
python -m research.eval --data-dir <folder>/out        # offline: MODEL_PROVIDER empty
```

## Result (offline, 0 model calls, $0)

| Line | Value | Need | Result |
|---|---|---|---|
| Right agreement_ids (deductions with an agreement) | 100.0% (585/585) | >= 90% | PASS |
| Planted invalid/partial with right finding, reason and amount | 100.0% (120/120) | >= 85% | PASS |
| Planted invalid/partial filed automatically and right | 87.5% (105/120) | >= 60% | PASS |
| Valid deductions filed automatically | 0 | 0 | PASS |
| Automatic filings whose evidence supports the finding | 105/105 | all | PASS |

| Tag | Cases | agreement_ids | finding, reason, amount | auto-filed |
|---|---|---|---|---|
| duplicate | 20 | 100.0% | 100.0% | 16 |
| two_promotions | 4 | 100.0% | 100.0% | 3 |
| missing_visits | 10 | 100.0% | 100.0% | 0 |
| notes_contradict | 8 | 100.0% | 100.0% | 4 |
| amended | 16 | 100.0% | 100.0% | 14 |

- All 600 deductions loaded and all 138 agreement files were read by the rules (0 unreadable), so no step needed the model.
- 585 matched to an agreement, 15 to none, 0 unclear. Findings: 455 valid, 80 invalid, 40 partial, 15 no agreement, 10 insufficient evidence.
- 105 filed automatically, 40 queued for the analyst, 455 left alone. The 15 planted cases not filed automatically are all `OVER_LIMIT` (above the 2,00,000 limit): routed to the analyst on purpose, which the scorecard counts as "missed automatic filing".
- With a model configured the result is the same: one call (the step 25 headline, $0.0085); steps 3, 9 and 11 made none.

## What this does not show

- This folder is clean: its references name the agreement or promo code, so the rules settle everything and the model is never asked. It says nothing about messy references on their generator (the messy-data results are on our seed 42, in the decision note).
- Nothing was changed in their data for this result.

## Two earlier folders did not load

| Folder | What was wrong against `data/SCHEMA.md` | Effect |
|---|---|---|
| first zip (`out (1)`) | ids `D001`, `INV100009`, `V000001`, clusters `R01-NORTH-01`, `North`, other retailer names and brands, a `graph.json`, a different agreement layout | 0 of 400 stores, 0 of 600 deductions loaded; the run still said ok |
| `shelfguard-seed-2026` | every deduction `date` falls inside its own period (the schema says after `period_end`), December 2026 periods | 0 of 600 deductions loaded; the run still said ok |

A run that loads no deductions should refuse to finish; that gap is open (decision note, open questions).
