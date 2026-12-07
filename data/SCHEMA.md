# Data schema: statement 3, CPG: dispute promotion deductions that were not earned

Agreed by: Ledger-lens team and [other Statement 3 team]  |  Date: [date of sign-off]  |  Version: 1 (DRAFT: not yet agreed or signed off)

Both teams on this statement generate data in exactly this layout, so either team's system runs on the other team's data, and the judges can swap them. Change it only by agreement of both teams, and bump the version.

**Binding** means fixed by the statement page; it cannot change here. **Proposed** is our suggestion on a point the statement leaves open; it binds once both teams agree and the mentor signs the open rules (section 9). A system may rely only on binding columns and on what this file lists as agreed.

Conventions (all statements, binding): CSV is UTF-8 with a header row, comma separated; dates `YYYY-MM-DD`; weeks are the Monday's date; months `YYYY-MM`; lists inside a cell are `|` separated; an empty cell is null; booleans are `true` or `false`. Money is in INR.

## 1. Files

| Path in DATA_DIR | Rows / files | One row or file is | Status |
|---|---|---|---|
| `retailers.csv` | 8 (minimum) | a retailer | binding |
| `stores.csv` | 400 (minimum) | a store of one retailer | binding |
| `products.csv` | 150 (minimum) | a product | binding |
| `agreements/<agreement_id>.md` | 120 (minimum) | a promotion agreement | binding |
| `agreements/<agreement_id>_amend_<n>.md` | some | amendment `n` of one agreement | binding |
| `deductions.csv` | 600 | a deduction line from one invoice | binding |
| `visits.csv` | at least 3,000 | a field visit to one store | binding |
| `sales_weekly.csv` | store × product × week | units and price for one store, product and week | binding |
| `meta.json` | 1 | statement, seed, `as_of_date`, params | binding |
| `_key/answer_key.json` | 1 | the truth; no system ever reads it | binding |
| `dispute_history.csv` | optional | the earlier status of a deduction, from a previous run | proposed, never generated (section 8) |

## 2. Ids and value formats (proposed)

| Id | Format | Example | Notes |
|---|---|---|---|
| `retailer_id` | `R` + 2 digits | `R03` | |
| `store_id` | `S` + 4 digits | `S0107` | |
| `cluster` | `<retailer_id>-<WORD>` | `R03-NORTH` | unique across retailers by construction (binding rule) |
| `region` | one of `North`, `South`, `East`, `West`, `Central` | `North` | |
| `product_id` | `P` + 3 digits | `P044` | |
| `agreement_id` | `A` + 3 digits | `A014` | the file name without `.md` |
| amendment file id | `<agreement_id>_amend_<n>`, `n` from 1, consecutive | `A014_amend_2` | binding file name; numbering proposed |
| `promo_code` | `PRM-` + 2-digit year + `-` + 3 digits | `PRM-26-014` | unique across all retailers |
| `deduction_id` | `D` + 4 digits | `D0457` | zero-padded so text order is number order (binding) |
| `invoice_id` | `INV-` + 6 digits | `INV-004512` | |
| `visit_id` | `V` + 5 digits | `V00311` | |

## 3. Tables

### `retailers.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `retailer_id` | string | binding | unique |
| `name` | string | binding | made-up retailer name |

### `stores.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `store_id` | string | binding | unique |
| `retailer_id` | string | binding | the store's retailer |
| `region` | enum | binding column, values proposed | see section 2 |
| `cluster` | string | binding | every store has one; a cluster belongs to one retailer |

### `products.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `product_id` | string | binding | unique |
| `brand` | string | binding | made-up brand |
| `category` | string | binding | |
| `list_price` | number, 2 dp | binding | INR |

### `deductions.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `deduction_id` | string | binding | unique |
| `retailer_id` | string | binding | the retailer that deducted |
| `invoice_id` | string | binding | the short-paid invoice |
| `date` | date | binding | when the deduction was taken; proposed: 1 to 60 days after `period_end`, never after `as_of_date` |
| `period_start` | date | binding | the 1st of the month covered |
| `period_end` | date | binding | the last day of that month |
| `amount` | number, 2 dp | binding column, 2 dp proposed | INR, above 0 |
| `stores_cited` | list | binding | store ids, pipe-separated; proposed: at least one, all of the deduction's retailer |
| `reference_text` | string | binding | messy (section 5); at least 30% carry no promo code (binding) |

### `visits.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `visit_id` | string | binding | unique |
| `store_id` | string | binding | |
| `date` | date | binding | the month of this date is the period it counts for (proposed) |
| `display_present` | bool or empty | binding | empty does not show the mechanic |
| `shelf_share_pct` | number 0–100, 1 dp, or empty | binding | empty does not show the mechanic |
| `promo_price_seen` | bool or empty | binding | empty does not show the mechanic |
| `out_of_stock` | bool or empty | binding | proposed: empty counts as not out of stock |
| `rep_notes` | string or empty | binding | free text; some missing; phrases in section 6 |

### `sales_weekly.csv`

| Column | Type | Status | Description |
|---|---|---|---|
| `week` | date | binding | the Monday's date |
| `store_id` | string | binding | |
| `product_id` | string | binding | |
| `units` | int ≥ 0 | binding | |
| `price` | number, 2 dp | binding | INR per unit that week |

### Agreed extra columns

| Table | Column | Description | Added by |
|---|---|---|---|
| (none) | | | |

## 4. Agreement and amendment documents (proposed)

Layout and wording are free and vary with the seed, so reading them is a real task. The **values** inside are written in agreed forms, so either team's system can read the other team's documents.

| Term | Must appear in a base agreement | Agreed forms of the value |
|---|---|---|
| Agreement id | yes | `A014` exactly |
| Retailer | yes | the `retailer_id`; the name may also appear |
| Promo code | yes | exactly as in section 2 |
| Mechanic | yes | any wording that clearly names one: end-cap or display → `display`; shelf placement or shelf space → `shelf_placement`; price cut, price reduction or discount → `price_cut` |
| Stores | yes | a list of `store_id`s, or one `cluster` value meaning every store of that cluster in `stores.csv` |
| Products | yes | a list of `product_id`s |
| Start and end dates | yes | `2026-07-01`, `1 July 2026` or `July 1, 2026`; start is the 1st of a month, end is a month's last day (binding) |
| Monthly fee | yes | `INR 1,80,000`, `₹1,80,000`, `Rs. 180000` or `180,000 INR` (Indian or Western grouping) |
| Compliance threshold | yes | `70%` or `70 percent` |
| Agreed shelf share | only for `shelf_placement` | `25%` or `25 percent` |

Amendments (`<agreement_id>_amend_<n>.md`) state the agreement id, the amendment number, and **only** the terms they replace: dates (start, end or both), stores, monthly fee or threshold (binding list). A store change states the **full new list** or a cluster, never "add" or "remove". The highest-numbered amendment wins for each term, for every period of the agreement (binding).

Two agreements never cover the same store in the same month (binding).

## 5. `reference_text` (proposed)

| Form | Examples |
|---|---|
| names an agreement id | `agmt A014 Oct`, `ref a-014`, `A14 endcap fee` |
| names a promo code | `PRM-26-014 display Oct`, `prm 26 014`, `promo PRM26014` |
| names two agreements (`two_promotions`) | both names, joined by `+`, `&`, `/`, `,` or `and` |
| names nothing | `end-cap fee Oct north stores`, `shelf rental Q4` |

What counts as the same name (the only noise allowed on a planted name): letter case, spaces and separators (`-`, `_`, `/`, `.`), and missing leading zeros in the number (`A14` = `A014`). Any other change, including a swapped letter or digit, is a different name and so names nothing known, which is `no_agreement` under the binding matching rule.

A reference that names nothing never contains a token that normalises to the id or promo-code format. A reference never names one known and one unknown agreement (section 9, rule 12).

## 6. Rep-note phrases (proposed shared list)

Contradicting notes (`notes_contradict`) use these phrases or close variants a reader would clearly understand. A note can only turn a true checkbox false (binding).

| Meaning | Phrases |
|---|---|
| The display was not there | "no end-cap set up", "display not set up", "end cap missing", "display taken down", "no display found" |
| The promo price was not there | "regular price on shelf", "promo price not applied", "no discount at shelf", "shelf price not reduced" |
| Look-alikes that do **not** deny | "display set up, needs restock", "end-cap looks good", "price tag faded but promo price applied", "display moved to aisle 4" |

Shelf share is never overridden by a note (binding).

## 7. `meta.json` and the answer key

`meta.json` = `{"statement": 3, "seed": n, "as_of_date": "YYYY-MM-DD", "params": {"auto_file_limit_inr": 200000}}`. `auto_file_limit_inr` is binding. Proposed: `as_of_date` is on or after the latest deduction `date`.

| Record type | Id field | Expected fields | In scope |
|---|---|---|---|
| `deductions` | `deduction_id` | `agreement_ids` (list; empty for `no_agreement`), `finding`, `reason`, `disputable_amount`, `tags` | all 600 |

Values (binding):

| Name | Values |
|---|---|
| `mechanic` | `display`, `shelf_placement`, `price_cut` |
| `finding` | `valid`, `invalid`, `partial`, `no_agreement`, `insufficient_evidence` |
| `reason` | `below_compliance`, `outside_dates`, `wrong_stores`, `duplicate`, `over_fee`, or empty string |
| `route` (results only) | `auto_filed`, `analyst`, `none` |
| `tags` | `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended` |
| evidence `source` (results only) | `deductions`, `visits`, `stores`, `agreements` |

For `valid`, `no_agreement` and `insufficient_evidence`, `reason` is an empty string and `disputable_amount` is 0 (binding). `disputable_amount` has 2 decimals (proposed).

### What is planted (binding counts, proposed decoys)

| Pattern | Per seed | Decoy that is **not** it |
|---|---|---|
| invalid, `duplicate` | 20 | same agreement, another month; or same month, another agreement |
| invalid, `outside_dates` | 20 | period in the agreement's first or last month; period inside only because an amendment extended the dates |
| invalid, `wrong_stores` | 20 | a cited store that is in the agreement only through an amendment |
| invalid, `below_compliance` | 20 | compliance exactly at the threshold; a store with exactly half its visits showing the mechanic in a period that still passes; a negative-sounding note that does not deny |
| partial, `over_fee` | 40 | amount exactly equal to the fee |
| `no_agreement` | 15 | a reference that names nothing but fits one agreement by retailer, stores and dates (matched) |
| `insufficient_evidence` | 10 | exactly half the agreement's stores visited (enough) |
| valid | the rest (455) | |

At least 80% of the 120 invalid and partial deductions have a disputable amount within 2,00,000 (binding). Planted duplicate, outside-dates, wrong-stores and two-promotion deductions name their agreements; planted `no_agreement` deductions also fit no agreement by retailer, stores and dates (binding). Tags: at least 2 of each; a tagged case that is also a finding counts inside its group, a tagged valid case is extra (binding).

## 8. Optional input: `dispute_history.csv` (proposed)

For real month-after-month use only. `make data` **never** writes it, judged data never contains it, and no system may depend on it: with the file absent, behaviour must be exactly what is scored. A system that does not know it simply ignores it.

| Column | Type | Description |
|---|---|---|
| `deduction_id` | string | a deduction handled in an earlier run |
| `status` | enum | `filed`, `queued`, `open`, `won`, `lost`, `withdrawn`, `written_off` |
| `decided_by` | enum | `system` or `analyst` |
| `updated_on` | date | when the status last changed |

When present, a deduction whose status is `filed`, `won`, `lost`, `withdrawn` or `written_off` is not filed or queued again. `results.json` still reports the finding and route the rules give.

## 9. Open rules (proposed; mentor to sign off)

| # | Question the statement leaves open | Proposed answer |
|---|---|---|
| 1 | Largest valid amount | At most the monthly fee (sum of fees for two agreements); above it is `over_fee` |
| 2 | A store with no visits in the period | Not visited, but counts in the agreement's store total |
| 3 | "Fewer than half the stores visited" | Strict: `visited × 2 < stores in the agreement`; exactly half is enough |
| 4 | Stores a cluster agreement covers | Every store of that cluster in `stores.csv`, as of the amended terms |
| 5 | Wrong stores | Any cited store not in the effective store list (two agreements: their lists combined) |
| 6 | Several copies of one deduction | Each later one is a duplicate of the earliest |
| 7 | Rounding | `disputable_amount` to 2 dp, half up; `compliance_rate` is not rounded; below means `rate × 100 < threshold` |
| 8 | Shelf share equal to the agreed share | Shows the mechanic ("at or above", binding) |
| 9 | A note denies, but the checkbox is empty | Not shown either way; the note changes nothing |
| 10 | Which period a visit counts for | The month of its `date` |
| 11 | Empty `out_of_stock` | Not out of stock |
| 12 | A reference naming one known and one unknown agreement | Never generated; if met, `no_agreement` |
| 13 | Formatting noise that keeps a name the same | Case, spaces, separators, missing leading zeros (section 5) |
| 14 | Promo code uniqueness | Unique across all retailers |
| 15 | Duplicate comparison key | Same set of matched agreement ids and the same `period_start` |

## 10. Not shared between the teams

Generated data, `_key/` files, seeds and generator code stay private to each team. Only this layout is shared.
