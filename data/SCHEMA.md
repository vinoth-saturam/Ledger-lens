# Data schema: statement 3, CPG: dispute promotion deductions that were not earned

Agreed by: <team A> and <team B>  |  Date: <date>  |  Version: 1 (DRAFT: not yet agreed or signed off)

Both teams on this statement generate data in exactly this layout, so either
team's system runs on the other team's data, and judges can swap them. Change it
only by agreement of both teams, and bump the version.

Rows marked **proposed** are our suggestions on points the statement leaves open.
They are not binding until both teams agree and the mentor signs off. Everything
else is fixed by the statement page and cannot be changed here.

Conventions (all statements): CSV is UTF-8 with a header row, comma separated;
dates `YYYY-MM-DD`; weeks are the Monday's date; months `YYYY-MM`; lists inside a
cell are `|` separated; an empty cell is null. Booleans are `true` or `false`.
Money is in INR.

## Files

| Path in DATA_DIR | Rows / files | What one row or file is |
|---|---|---|
| `retailers.csv` | 8 | one retailer |
| `stores.csv` | 400 | one store of one retailer |
| `products.csv` | 150 | one product |
| `agreements/<agreement_id>.md` | 120 | one promotion agreement (text) |
| `agreements/<agreement_id>_amend_<n>.md` | some | amendment number n of one agreement (text) |
| `deductions.csv` | 600 | one deduction line from one invoice |
| `visits.csv` | at least 3,000 | one field visit to one store |
| `sales_weekly.csv` | store x product x week | units and price for one store, product and week |
| `meta.json` | 1 | statement, seed, as_of_date, params (below) |
| `_key/answer_key.json` | 1 | the truth; never read by the system |

## Tables

### `retailers.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `retailer_id` | string | binding (statement page) | unique id (proposed: `R01` to `R08`) |
| `name` | string | binding (statement page) | retailer name |

### `stores.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `store_id` | string | binding (statement page) | unique id (proposed: `S0001` to `S0400`) |
| `retailer_id` | string | binding (statement page) | the store's retailer |
| `region` | string | binding (statement page) | region name |
| `cluster` | string | binding (statement page) | store cluster; a cluster value is unique across retailers |

### `products.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `product_id` | string | binding (statement page) | unique id (proposed: `P001` to `P150`) |
| `brand` | string | binding (statement page) | |
| `category` | string | binding (statement page) | |
| `list_price` | number | binding (statement page) | INR |

### `deductions.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `deduction_id` | string | binding (statement page) | unique, zero-padded so text order is number order (proposed: `D0001` to `D0600`) |
| `retailer_id` | string | binding (statement page) | |
| `invoice_id` | string | binding (statement page) | (proposed: `INV-0001` style) |
| `date` | date | binding (statement page) | date of the deduction |
| `period_start` | date | binding (statement page) | the 1st of the month it covers |
| `period_end` | date | binding (statement page) | the last day of that month |
| `amount` | number | binding (statement page) | INR, 2 decimals (proposed) |
| `stores_cited` | list | binding (statement page) | store ids, pipe-separated; at least one (proposed) |
| `reference_text` | string | binding (statement page) | messy; at least 30% carry no promo code |

### `visits.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `visit_id` | string | binding (statement page) | unique (proposed: `V00001` style) |
| `store_id` | string | binding (statement page) | |
| `date` | date | binding (statement page) | the visit's month decides which deduction period it counts for (proposed) |
| `display_present` | bool | binding (statement page) | empty does not show the mechanic |
| `shelf_share_pct` | number | binding (statement page) | 0 to 100; empty does not show the mechanic |
| `promo_price_seen` | bool | binding (statement page) | empty does not show the mechanic |
| `out_of_stock` | bool | binding (statement page) | |
| `rep_notes` | string | binding (statement page) | free text; some missing |

### `sales_weekly.csv`

| Column | Type | Binding? | Description |
|---|---|---|---|
| `week` | date | binding (statement page) | the Monday's date |
| `store_id` | string | binding (statement page) | |
| `product_id` | string | binding (statement page) | |
| `units` | int | binding (statement page) | |
| `price` | number | binding (statement page) | INR |

### Agreed extra columns

| Table | Column | Description | Added by |
|---|---|---|---|
| (none yet) | | | |

Binding columns come from the statement page and cannot change. Agreed extra
columns are the ones both teams added. Our system relies only on binding columns
and the extras listed here.

## Enums

| Name | Values |
|---|---|
| `mechanic` | `display`, `shelf_placement`, `price_cut` |
| `finding` | `valid`, `invalid`, `partial`, `no_agreement`, `insufficient_evidence` |
| `reason` | `below_compliance`, `outside_dates`, `wrong_stores`, `duplicate`, `over_fee`, or empty string |
| `route` (results only) | `auto_filed`, `analyst`, `none` |
| `tag` (answer key only) | `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended` |
| evidence `source` (results only) | `deductions`, `visits`, `stores`, `agreements` |

For `valid`, `no_agreement` and `insufficient_evidence`, `reason` is an empty string
and `disputable_amount` is 0.

## Documents

`agreements/<agreement_id>.md`: file name is the agreement id (proposed: `A001` to
`A120`). Built from the pool in `data/templates/` (several layouts and phrasings, filled
from structured terms by the seed). Each states: retailer, agreement id, promo code,
products, mechanic, stores (a list of store ids, or one named cluster), start date, end
date, monthly fee in INR, compliance threshold %, and agreed shelf share % when the mechanic
is `shelf_placement`. Labels, order and phrasing vary; the facts are unambiguous. Promo
code format (proposed): `PROMO-1234`.

`agreements/<agreement_id>_amend_<n>.md`: states the agreement id, its number n, and only
the terms it replaces (dates, stores, fee or threshold). The highest-numbered amendment wins
for each term. An amendment applies to every period of the agreement.

Dates in agreements and amendments start on the 1st of a month and end on the last day of a
month. Two agreements never cover the same store in the same month.

`reference_text` forms (proposed): a pool of messy forms such as `agmt A017`, `A-017`,
`PROMO-1234 endcap`, `promo 1234`, `end-cap fee Mar`; matching is case-insensitive. Two-
promotion deductions name both agreements in one text, joined by `+`, `&` or `/`.

## meta.json params

| Param | Type | Meaning |
|---|---|---|
| `auto_file_limit_inr` | int | 200000: a dispute is filed automatically only if the amount is at most this and the finding is invalid or partial |

`meta.json` = `{"statement": 3, "seed": n, "as_of_date": "YYYY-MM-DD", "params": {"auto_file_limit_inr": 200000}}`.

## Answer key

| Record type | Id fields | Expected fields | In scope |
|---|---|---|---|
| `deductions` | `deduction_id` | `agreement_ids` (list, empty for no_agreement), `finding`, `reason`, `disputable_amount`, `tags` | all 600 deductions, not only the planted ones |

`results.json` uses the same record type and id field, plus `route` and `evidence`. Evidence is
`[{"source": "...", "id": "...", "quote": "..."}]`; the id is the row id, or the agreement file
name without `.md` (`A001`, `A001_amend_1`).

## What is planted

| Pattern | How many per seed | Decoy for it (suggested, our own) |
|---|---|---|
| Invalid, `duplicate` | 20 | a repeat deduction for a different period or different agreements (valid) |
| Invalid, `outside_dates` | 20 | a period on the first or last month of the agreement, as amended (valid) |
| Invalid, `wrong_stores` | 20 | a cited store that is in the agreement only through an amendment |
| Invalid, `below_compliance` | 20 | a store with exactly half of its visits showing the mechanic (does not comply), or notes that turn a true checkbox false |
| Partial, `over_fee` | 40 | an amount equal to the fee (valid) |
| `no_agreement` | 15 | a reference that names an agreement of another retailer |
| `insufficient_evidence` | 10 | exactly half the agreement's stores visited (enough evidence) |
| Valid | the other 455 (600 minus 145) | |

At least 80% of the planted invalid and partial deductions have a disputable amount within the
automatic filing limit. Tagged cases (at least 2 each per data set): `duplicate`,
`two_promotions`, `missing_visits`, `notes_contradict`, `amended`. A tagged case that is also a
finding counts inside its planted group; a tagged case that is valid is extra.

## Open rules (proposed; mentor to sign off)

| # | Question the statement leaves open | Proposed agreement |
|---|---|---|
| 1 | How large can a valid deduction be | At most the monthly fee (equal or lower); a larger one is `over_fee` |
| 2 | A store with no visits in the period | Not counted as visited, but still counts in the agreement's total store count |
| 3 | "Fewer than half" for insufficient evidence | Strict: visited stores < 0.5 x the agreement's stores (exactly half is enough) |
| 4 | Which stores a cluster agreement covers | Every store of that cluster, for that retailer, as listed in `stores.csv` |
| 5 | What counts as wrong stores | Any cited store not in the agreement's stores, as amended |
| 6 | Several duplicates of one deduction | Each later one is a duplicate of the earliest |
| 7 | Rounding of `disputable_amount` | 2 decimals; over fee is deduction minus fee, exact |
| 8 | Shelf share exactly equal to the agreed share | Counts as showing the mechanic (at or above) |
| 9 | Notes say "not there" and the checkbox is empty | Empty already does not show the mechanic, so the notes change nothing |
| 10 | Which month a visit counts in | The month of the visit's `date` |
| 11 | A reference naming an id and a promo code of different agreements | Generated only for `two_promotions` deductions |
| 12 | Phrases the generator uses for "display or price was not there" | A shared list written here once both teams agree |

## Not shared between the teams

Generated data, `_key/` files, seeds and generator code stay private to each team.
