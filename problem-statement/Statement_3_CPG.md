# GRADIENT PROBLEM STATEMENT 3 OF 7

## CPG (Consumer Packaged Goods): Dispute promotion deductions that were not earned

**Type:** Process Automation  
**Team Size:** Up to 2 teams

Reading copy of `Statement_3_CPG.pdf` from the organisers. If this file and the PDF differ, the PDF is the source of truth.

### Who uses it
Deductions analyst in commercial finance, and the key account manager.

### The opportunity
"ShelfGuard". Retailers deduct promotion fees (end-cap displays, shelf placement, price cuts) straight from the brand's invoices. ShelfGuard checks each deduction against the signed promotion agreement and against proof that the promotion actually ran: field visits, photos and sales. It files an evidence pack to dispute the ones that were not earned. Where a promotion is working well, it also suggests extending it and reorders quickly.

### Your scope
The deduction recovery core. It reads the agreements, matches each deduction to one, checks the proof, and files the dispute.

---

## The problem

Retailers short-pay invoices and cite promotion fees. Finance teams match deductions to agreements and field audits by hand, which takes weeks and spans several systems. Most invalid deductions are written off because nobody can prove them wrong in time.

---

## What it must do

These are the stages the use case must cover, in order. They describe the outcome, not the design: how you split them into blocks, and which ones use a model, is up to your team. A good split is one where each block could serve another use case too.

| Stage | What has to happen |
|-------|-------------------|
| 1. Load deductions, visits and sales | Raw data into clean and KPI layers, including weekly sales during each promotion. |
| 2. Read promotion agreements | Pull the terms out of each agreement text, including any amendment. |
| 3. Match deductions to agreements | Deduction lines carry messy references. Match each one to its agreement or agreements. |
| 4. Check the proof | For each deduction, apply the finding rules below and decide the finding, reason and disputable amount, with cited evidence. |
| 5. File the dispute (unattended within limits) | Writes the evidence pack. Files it automatically (to the outbox) when the limits allow. Everything else goes to the analyst. |
| 6. Track outcomes | A ledger of disputes filed, amounts and status. |

---

## Where judgement is needed

An agent checks the proof for each deduction. It has tools for the agreements, the deduction ledger, visits, sales, and the knowledge graph (retailer, store, cluster, product, agreement). It quotes the evidence behind every finding and stops when each deduction has a finding, or sends it to the analyst with the reason it could not decide.

---

## Approval, limits and fixed rules

**Limits required (no approval step).** A dispute is filed automatically only if `disputable_amount` is at most 2,00,000 and the finding is invalid or partial. Everything else goes to the analyst queue, which is an exception route, not an approval step. Money is in INR.

**Fees and periods.** An agreement states a monthly fee. Agreement dates, and amended dates, start on the first day of a month and end on the last day of a month. Each deduction covers one calendar month: `period_start` is the 1st and `period_end` the last day of that month. So a period is always entirely inside or entirely outside an agreement's dates. An amendment replaces the terms it states (dates, stores, fee or threshold) for every period of the agreement; where several amendments change the same term, the highest-numbered one wins.

**Matching (binding).** A deduction matches every agreement its `reference_text` names, by agreement id or promo code. When it names none, it matches the agreement of the same retailer whose stores include every cited store and whose dates, as amended, contain the period. A deduction that names an id or promo code found in no agreement of its retailer, or that names nothing and fits no agreement, has no agreement; planted `no_agreement` deductions also fit no agreement by retailer, stores and dates. Planted duplicate, outside-dates, wrong-stores and two-promotion deductions always name their agreements, so they can still be matched. An agreement's stores, and every deduction matched to it, belong to its retailer.

**Finding rules (binding for the generator and for your system).** Check in this order; the first rule that applies decides the finding. If none applies, the deduction is valid.

1. **No agreement:** no agreement matches the deduction. To the analyst.
2. **Duplicate** (invalid, full amount): it repeats an earlier deduction with the same set of matched agreements and the same period. Earlier means earlier `date`, then lower `deduction_id` (ids are zero-padded, so text order is number order). The later one is the duplicate.
3. **Outside dates** (invalid, full amount): the deduction's period is outside the agreement's dates, as amended.
4. **Wrong stores** (invalid, full amount): it cites stores that are not in the agreement.
5. **Insufficient evidence:** fewer than half the agreement's stores were visited during the deduction's period. To the analyst.
6. **Below compliance** (invalid, full amount): the period's `compliance_rate` is below the agreed threshold.
7. **Over fee** (partial): the deduction is more than the monthly fee. The disputable amount is the deduction minus the fee.

Compliance is measured per deduction period. Only visits in that month to the agreement's stores count. A store complies only if more than half of its visits show the agreed mechanic and no more than half show `out_of_stock`. Showing the mechanic means: `display_present` for display, `shelf_share_pct` at or above the agreed share for shelf_placement, `promo_price_seen` for price_cut. An empty value does not show it. Exactly half is not more than half. When the rep's notes say the display or price was not there (for example "no end-cap set up", "regular price on shelf"), the notes win over the checkbox. This works one way only: notes can turn a true checkbox into false, never the reverse, and shelf share is never overridden. `compliance_rate` = complying stores ÷ visited stores. Sales lift is supporting evidence only; it never decides the finding.

**A deduction covering two agreements (`two_promotions`):** the fee is the sum of their monthly fees, and the cited stores are checked against their stores combined. Dates, evidence and compliance are checked for each agreement; the first rule that fails for either agreement decides the finding. Two agreements never cover the same store in the same month, so every visit belongs to at most one agreement.

---

## Data you generate

File and column names are binding, so either team's system can read either team's data. You may add tables and columns, but your system may rely only on the binding ones and on extras both teams on this statement wrote into `data/SCHEMA.md`. Sizes are minimums. Format, folders and `meta.json` follow handbook section 5.

| File | Size or content | Columns |
|------|-----------------|---------|
| `retailers.csv`, `stores.csv` | 8, 400 | `retailer_id, name`; `store_id, retailer_id, region, cluster` |
| `products.csv` | 150 | `product_id, brand, category, list_price` |
| `agreements/<agreement_id>.md` | 120 agreements, plus amendments | Text stating retailer, stores (a list or a cluster), products, mechanic, start and end dates, monthly fee, compliance threshold %, agreed shelf share % where relevant, and promo code. Amendments are `<agreement_id>_amend_<n>.md`. |
| `deductions.csv` | 600 lines | `deduction_id, retailer_id, invoice_id, date, period_start, period_end, amount, stores_cited, reference_text` (messy; at least 30% carry no promo code) |
| `visits.csv` | at least 3,000 | `visit_id, store_id, date, display_present, shelf_share_pct, promo_price_seen, out_of_stock, rep_notes` (free text; some missing) |
| `sales_weekly.csv` | store x product x week | `week, store_id, product_id, units, price` |

### Value rules

The mechanic is `display`, `shelf_placement` or `price_cut`. Booleans are `true` or `false`. `shelf_share_pct` and the agreed share are numbers from 0 to 100. `stores_cited` is pipe-separated store ids. A `cluster` value is unique across retailers, and an agreement's cluster always belongs to its retailer.

`meta.json` params hold `auto_file_limit_inr` = 200000.

At least 80% of the planted invalid and partial deductions have a disputable amount within the automatic filing limit.

Agreements are produced by your generator from structured terms. Phrasing comes from a committed pool of templates or model-written variants, so each seed gives different agreements. The generator checks that every agreement still states its terms correctly.

---

## Planted cases and answer key

- 80 invalid deductions: 20 for each of the four invalid reasons (duplicate, outside_dates, wrong_stores, below_compliance).
- 40 partial deductions.
- 15 with no matching agreement, and 10 with insufficient evidence. Both go to the analyst.
- All other deductions are valid.

A tagged case that is also a finding counts inside its planted group (a duplicate is one of the 20 duplicates); a tagged case that is valid is extra.

**Answer key, record type `deductions` (all 600):** `deduction_id`, `agreement_ids` (a list; empty for no_agreement), `finding` (valid, invalid, partial, no_agreement or insufficient_evidence), `reason` (below_compliance, outside_dates, wrong_stores, duplicate, over_fee, or an empty string), `disputable_amount`, `tags`. For valid, no_agreement and insufficient_evidence, `reason` is an empty string and `disputable_amount` is 0.

---

## What your system outputs

`make eval` writes `research/results.json` (handbook section 5).

**Record type `deductions`:** all 600, with `deduction_id`, `agreement_ids`, `finding`, `reason`, `disputable_amount`, `route`, `evidence`. `route` is `auto_filed` (invalid or partial, within the limit), `analyst` (no_agreement, insufficient_evidence, anything over the limit, or a case your system could not decide), or `none` (valid).

**Evidence ids:** `source` is a table name (`deductions`, `visits`, `stores`) or `agreements`; `id` is the row id, or the file name without `.md` (A001, A001_amend_1). Extra citations are allowed. An automatic filing supports its finding when it cites every matched agreement and: for duplicate, the earlier deduction; for outside_dates, wrong_stores and over_fee, the agreement or amendment file whose term decides; for below_compliance, at least one visit in the deduction's period to a store that did not comply.

**How the judges pair your records with the answer key:** `deductions` on `deduction_id`. List fields are compared as sets, so order doesn't matter.

---

## Research question

How should deductions be matched to agreements: exact keys, fuzzy scoring, or a model that reads the reference text? Report matching accuracy on all 600, cost, and how matching errors flow through to wrong findings.

## Hand-labelled set

Match 100 deductions to agreements by hand, blind, and record any rep notes that contradict their checkbox. Report how often you disagree with the generator, and fix it where it was wrong.

---

## Pass test

The judges compute these from your `results.json` on data you have not seen, exactly as defined here.

- At least **90%** of deductions with an agreement get exactly the right `agreement_ids`.
- At least **85%** of the 120 planted invalid and partial deductions get the right finding and reason, with the disputable amount within 1%.
- At least **60%** of the planted invalid and partial deductions are filed automatically with the right finding and reason, and the disputable amount within 1%. That is: correct automatic filings ÷ all 120 planted invalid and partial deductions.
- **Zero** valid deductions are filed automatically.
- Every automatic filing cites ids that exist and support its finding, as defined under Evidence ids.

---

## Cases it must handle

Plant at least 2 of each, tagged in the answer key with the tag shown. The judges report how your system handled each one.

- `duplicate`: the same promotion is deducted twice.
- `two_promotions`: one deduction covers two agreements.
- `missing_visits`: few or no visit reports for some stores.
- `notes_contradict`: the rep's notes contradict the checkbox.
- `amended`: an amendment changes the dates, stores or fee.

---

## Optional extensions

The larger idea's other abilities. Start them only after your own evaluation meets the pass test.

- Check displays from store photos with a vision model.
- When compliance is complete and sales are strong, propose extending the promotion and a fast reorder.
- Settle distributor claims the same way.

Rules, required techniques, scoring, mid-point check and hand-in are in the participant handbook. Questions go to your team's mentor.
