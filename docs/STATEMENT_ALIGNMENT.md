# Statement 3 alignment: every rule, where we handle it, how we check it

Source: `problem-statement/Statement_3_CPG.md`, which wins if anything here differs. Task ids are from `docs/BUILD_PLAN.md` §11.

**This is plan coverage, not proof.** The generator is built; no block is built yet, so no system check below has run.

## 1. Stages

| Statement stage | Our blocks, in run order | Task |
|---|---|---|
| 1 Load deductions, visits, sales: clean layer | `load_tables` (step 1) | B1 |
| 2 Read agreement terms, including amendments | `parse_agreement_terms`, `extract_agreement_terms`, `consolidate_amendments`, `build_graph` (steps 2–5) | B2–B5 |
| 1 (finished) KPI layer, including weekly sales during each promotion | `classify_rep_notes`, `compute_compliance_kpis` (steps 6–7) | B6, B7 |
| 3 Match deductions to agreements | `match_deductions`, `read_deduction_references` (steps 8–9) | B8, B9 |
| 4 Check the proof: finding, reason, amount, evidence | `apply_finding_rules`, `review_unclear_cases`, `apply_finding_rules` again, `verify_evidence` (steps 10, 11, 10b, 12) | B10, A3, A4, B11 |
| 5 File the dispute with an evidence pack, unattended within limits | `route_by_limits`, `cap_filings_per_run`, `file_disputes`, `record_dispute_rollback` (steps 13–16) | B12–B15 |
| 6 Track outcomes: ledger of disputes, amounts, status | `record_dispute_outcomes` (step 17); later status changes are kept outside the run | B16, W2 |

The KPI layer belongs to stage 1 but runs after stage 2, because compliance needs each agreement's stores, mechanic and agreed shelf share. Step numbers are those in `docs/INTERFACES.md` §5.

## 2. Where judgement is needed

| Statement | Our handling |
|---|---|
| An agent checks the proof | Rules check every deduction; the agent checks the unclear ones, capped (BUILD_PLAN §3.2). This is our reading, and the decision note must say so. **Confirm it with the mentor** |
| Tools for agreements, deduction ledger, visits, sales, graph (retailer, store, cluster, product, agreement) | Read-only tools and `build_graph` (A2, B5) |
| Quotes the evidence behind every finding | Every finding carries quoted evidence, from rules and agent alike |
| Stops with a finding, or sends to the analyst with the reason | Each unclear case ends in `resolved` or a handoff with an exception reason |

## 3. Limits, fees and periods

| Statement rule | Our handling | Check |
|---|---|---|
| Auto-file only if amount ≤ 2,00,000 and finding invalid or partial | `route_by_limits`, limit from `meta.json` | boundary test at exactly 2,00,000; valid never filed |
| Everything else to the analyst queue; no approval step | exception reasons; no `type: approval` step | manifests say `needs_approval: false` |
| Dates start on the 1st and end on a month end; a deduction is one calendar month | generator invariant; rules compare months | D2, B10 |
| An amendment replaces dates, stores, fee or threshold for every period; highest number wins per term | `consolidate_amendments`, source file kept per term | two amendments on one term |

## 4. Matching (binding)

| Statement rule | Our handling |
|---|---|
| Matches every agreement the reference names, by id or promo code | `match_deductions` returns all of them |
| Names none: same retailer, stores include every cited store, dates (as amended) contain the period | the `fit` step, used only when nothing is named |
| Names an id or code found in no agreement of its retailer: no agreement | no fit fallback and no near-miss for that name. Only the naming forms in `data/SCHEMA.md` §6 count as naming an agreement |
| Names nothing and fits none: no agreement | rule 1 |
| An agreement's stores and its deductions belong to its retailer | candidates are limited to the deduction's retailer |

Settled by `data/SCHEMA.md` §6: the naming forms are a closed list, and a reference never mixes known and unknown names.

## 5. Finding rules and compliance

| Statement rule | Our handling | Citation the auto filing needs |
|---|---|---|
| Checked in order, first that applies decides; none means valid | `apply_finding_rules` | every matched agreement, plus the item below |
| 1 No agreement → analyst | `no_agreement`, reason empty, amount 0 | not filed |
| 2 Duplicate: same agreement set and period; later by `date`, then id | decided across all 600 | the earlier deduction |
| 3 Outside dates, as amended | amended `start` and `end` | the file that set the date |
| 4 Cites stores not in the agreement | effective store list | the file that set the stores |
| 5 Fewer than half the agreement's stores visited → analyst | `visited * 2 < stores in scope` | not filed |
| 6 Compliance rate below threshold | complying ÷ visited | a visit in the period to a non-complying store |
| 7 More than the monthly fee → partial, amount − fee | `Decimal` | the file that set the fee |
| Only visits in that month to the agreement's stores | KPI per agreement, month, store | – |
| Store complies: more than half show the mechanic, no more than half out of stock; empty never shows | `compute_compliance_kpis`; exactly half tested | – |
| Mechanic: `display_present`, `shelf_share_pct` ≥ agreed share, `promo_price_seen` | per mechanic | – |
| Notes win over the checkbox, true to false only; shelf share never overridden | `classify_rep_notes` | the visit and note quote |
| Sales lift never decides | shown as supporting evidence only | – |
| Two agreements: fees summed, stores combined; dates, evidence and compliance per agreement; first failing rule for either decides | each rule is tried on both before the next rule | both agreements |
| Two agreements never share a store in a month | generator invariant | – |

## 6. Data we generate

| Statement | Task |
|---|---|
| 8 retailers, 400 stores, 150 products; binding columns | D1 |
| 120 agreements plus amendments, stating every listed term; stores as list or cluster; different text per seed; self-check | D2, D3 |
| 600 deductions; messy references; at least 30% with no promo code | D4 |
| At least 3,000 visits, some without notes | D5 |
| Weekly sales per store and product | D6 |
| `meta.json` with `auto_file_limit_inr` = 200000; value rules; unique clusters | D1, D7 |
| Planted: 20 duplicate, 20 outside_dates, 20 wrong_stores, 20 below_compliance, 40 partial, 15 no_agreement, 10 insufficient_evidence; the rest valid | D4, D7 |
| At least 80% of invalid and partial amounts within the limit | D4 |
| Planted duplicate, outside-dates, wrong-stores, two-promotion name their agreements; planted no_agreement fit none | D4 |
| Answer key, record type `deductions`, all 600 | D7 |

## 7. Output, research and checks

| Statement | Our handling | Task |
|---|---|---|
| All 600 records with `deduction_id, agreement_ids, finding, reason, disputable_amount, route, evidence` | `DeductionRecord`, `results: deductions: $cap.records` (cap off in eval) | B12, B17 |
| Evidence `source` and `id` formats | `Evidence` model; `verify_evidence` | B11 |
| Judges pair on `deduction_id` | `ID_FIELDS` | R1 |
| Research: exact keys vs fuzzy vs model; accuracy on all 600, cost, error flow to findings | matching comparison | R2 |
| Hand-match 100 blind, record contradicting notes, report disagreement, fix generator | hand-labelled set | D8 |

### Where the statement shows in the web app

The Studio's first Subject Area, **ShelfGuard Report** (`service/studio.py` `STATEMENT_ID`), is the statement's use case: its canvas is exactly the six stages, and its Report screen has two reports. Every other Subject Area is a business view of the same pipeline.

| Statement item | Report | Where it comes from |
|---|---|---|
| Stage 4 and 5: finding, reason, amount, route, evidence for all 600 | Run results | `run_findings` of the latest run (the rows of Runs, Results) |
| Stage 5 limits: never a valid deduction filed, within `auto_file_limit_inr`, every matched agreement cited | Validation, "Checks on this run" | `reports._checks`: from the findings alone, no answer key |
| Pass test, tagged cases, cases we got wrong, run health | Validation, scorecard sections | `research/scorecard.md` written by `make eval` (`service/scorecard.py` reads the file, never `_key/`) |

## 8. Pass test

| Line | Threshold | Where we protect it |
|---|---|---|
| Exact `agreement_ids` for deductions with an agreement | ≥ 90% | B8, B9, R2 |
| Finding, reason, amount (±1%) on the 120 planted | ≥ 85% | B7, B10 |
| Correct automatic filings ÷ 120 | ≥ 60% | B12; rules settle boundary cases, so they do not wait for the agent |
| Valid deductions filed automatically | 0 | `route_by_limits`, `file_disputes`, `needs_review` guard |
| Every automatic filing cites existing, supporting ids | all | visit ids kept in KPIs; `verify_evidence`; R6 |

## 9. Cases it must handle

| Tag | Handled by | Test |
|---|---|---|
| `duplicate` | rule 2 across all deductions | three copies; the earliest stays |
| `two_promotions` | both agreements matched; summed fee, combined stores | one fails dates, the other does not |
| `missing_visits` | rule 5; zero-visit stores kept in the KPI rows | exactly half visited is enough |
| `notes_contradict` | note override, one way | shelf share untouched |
| `amended` | highest amendment wins; deciding file cited | amendment changes dates, stores, fee |

## 10. Optional extensions

Only after our own evaluation meets the pass test: the extension is proposed by `estimate_promo_roi` and the reorder quantity by `propose_promo_reorder` (X1, step 26); neither changes a finding, amount or route. Photo checks and distributor claims are not planned.
