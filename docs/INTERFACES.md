# Interfaces: the shared data shapes

**Version 1 (CPG, Statement 3).** Task A3 in `docs/BUILD_PLAN.md`. Every block owner signs the pull request that changes this file.

Blocks never import each other, so each block declares its own pydantic models. The runner links blocks by **field name**: it takes the output of one step with `model_dump()` and validates it into the next block's `input_model` (`$step.field` in `usecase.yaml`). A renamed field fails at run time, not at review time. So the field names, types and allowed values below are binding. Copy the models in section 3 into each block that uses them; do not import them from anywhere.

## 1. Rules

| # | Rule |
|---|---|
| 1 | Field names and enum values in this file are exact. Do not rename, do not change a type. |
| 2 | A block may **add** optional fields to a model it produces (extra fields are ignored by blocks that do not know them). It never removes or renames one. |
| 3 | Settings are not in this file: each block's `manifest.yaml` lists its own. |
| 4 | Money is `float`, rounded to 2 decimals, in INR. Compute in `decimal.Decimal` inside one function, then convert. Reason: `results.json` must hold a number (pydantic writes `Decimal` as a string, which the judges' scorer may not read) and the pass test compares the amount within 1%. |
| 5 | Dates are `date`. Agreement and amended dates are the 1st and the last day of a month; a deduction's period is one calendar month (`period_start` is the 1st). |
| 6 | Lists in CSV cells are `a\|b\|c`; inside models they are `list[str]`. |
| 7 | Every model that leaves a block carries `evidence: list[Evidence]` where the statement requires a citation. |
| 8 | Blocks never read `_key/`. Nothing in this file comes from the answer key; the key's fields are listed in section 7 only to show how results map to it. |
| 9 | A model never computes a disputable amount, a compliance rate or a date comparison. Code does. |

## 2. Value lists

| Name | Values |
|---|---|
| `Mechanic` | `display`, `shelf_placement`, `price_cut` |
| `Finding` | `valid`, `invalid`, `partial`, `no_agreement`, `insufficient_evidence` |
| `Reason` | `below_compliance`, `outside_dates`, `wrong_stores`, `duplicate`, `over_fee`, or `""` (these match the answer key). Internal only, never written to results: `unclear` |
| `Route` | `auto_filed`, `analyst`, `none` |
| `DecidedBy` | `rules`, `agent`, `fallback` |
| `MatchMethod` | `exact`, `fuzzy`, `model` |
| `NoteFlag` | `mechanic_absent`, `injection_suspected`, `ambiguous` |
| `Tag` | `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended` |

Route rule (binding in the statement): `auto_filed` for an invalid or partial finding whose `disputable_amount` is at most `auto_file_limit_inr`; `analyst` for `no_agreement`, `insufficient_evidence`, anything over the limit, or a case the system could not decide; `none` for `valid`.

Finding order (binding in the statement), the first rule that applies decides:

| # | Rule | `Finding`, `Reason` | `disputable_amount` |
|---|---|---|---|
| 1 | No agreement matches | `no_agreement`, `""` | 0 |
| 2 | Repeats an earlier deduction (same set of matched agreements, same period) | `invalid`, `duplicate` | full amount |
| 3 | Period outside the agreement's dates, as amended | `invalid`, `outside_dates` | full amount |
| 4 | Cites stores not in the agreement | `invalid`, `wrong_stores` | full amount |
| 5 | Fewer than half the agreement's stores visited in the period | `insufficient_evidence`, `""` | 0 |
| 6 | `compliance_rate` below the agreed threshold | `invalid`, `below_compliance` | full amount |
| 7 | Deduction more than the monthly fee | `partial`, `over_fee` | deduction minus fee |
| – | none applies | `valid`, `""` | 0 |

Evidence references: `source` is `deductions`, `visits`, `stores` or `agreements`. `id` is the row id (`D0042`, `V00311`, `S0007`) or, for agreements, the file name without `.md` (`A017`, `A017_amend_2`). For a table with no single id column the id is the key columns joined with `|`.

## 3. The models

```python
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

Mechanic = Literal["display", "shelf_placement", "price_cut"]
Finding = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
Reason = Literal[
    "below_compliance",
    "outside_dates",
    "wrong_stores",
    "duplicate",
    "over_fee",
    "",
    "unclear",
]
Route = Literal["auto_filed", "analyst", "none"]
DecidedBy = Literal["rules", "agent", "fallback"]
MatchMethod = Literal["exact", "fuzzy", "model"]
NoteFlagName = Literal["mechanic_absent", "injection_suspected", "ambiguous"]


class Evidence(BaseModel):
    """Same as contract.scoring.Evidence."""

    # "deductions", "visits", "stores", "agreements"
    source: str
    # row id or file name without .md: "D0042", "A017_amend_1"
    id: str
    # exact text the reader can find, or None
    quote: str | None = None


class AgreementTerms(BaseModel):
    """The terms of one agreement, read from its text. After apply_amendments these are the effective terms."""

    # "A017"
    agreement_id: str
    retailer_id: str
    # "PROMO-1234"
    promo_code: str | None = None
    mechanic: Mechanic
    # product ids named in the text
    products: list[str] = Field(default_factory=list)
    # resolved store ids (cluster expanded)
    stores: list[str] = Field(default_factory=list)
    # set when the agreement names a cluster
    cluster: str | None = None
    # first day of a month
    start_date: date
    # last day of a month
    end_date: date
    # INR
    monthly_fee: float
    # 0..100
    compliance_threshold_pct: float
    # agreed share, only for shelf_placement
    shelf_share_pct: float | None = None
    # ["A017_amend_1", ...] in applied order
    amended_by: list[str] = Field(default_factory=list)
    # the agreement as written, for quotes and search
    text: str
    # ["agreements/A017.md", ...]
    source_files: list[str] = Field(default_factory=list)


class Amendment(BaseModel):
    """One amendment file. Only the terms it states are set; the others stay None."""

    agreement_id: str
    # n in <agreement_id>_amend_<n>.md
    number: int
    start_date: date | None = None
    end_date: date | None = None
    # replaces the store list
    stores: list[str] | None = None
    cluster: str | None = None
    monthly_fee: float | None = None
    compliance_threshold_pct: float | None = None
    text: str
    # "agreements/A017_amend_1.md"
    source_file: str


class Match(BaseModel):
    """The agreements one deduction names or fits. Produced by match_deductions."""

    deduction_id: str
    # empty means no agreement
    agreement_ids: list[str]
    method: MatchMethod
    # 0..1 for fuzzy or model; None for exact
    score: float | None = None
    # runner-ups, for the agent
    candidates: list[str] = Field(default_factory=list)
    # set when the match is ambiguous or low-score
    unclear_why: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class NoteFlag(BaseModel):
    """What one visit's rep notes say. Produced by read_rep_notes."""

    visit_id: str
    flag: NoteFlagName
    # the words that triggered the flag
    quote: str | None = None


class Compliance(BaseModel):
    """Compliance of one agreement in one deduction period. Produced by compute_compliance."""

    agreement_id: str
    period_start: date
    # stores in the agreement, as amended
    agreement_stores: int
    # stores with at least one visit in the period
    visited_stores: int
    complying_stores: int
    # complying / visited; None when nothing was visited
    compliance_rate: float | None = None
    non_complying_visit_ids: list[str] = Field(default_factory=list)
    # visit ids where notes turned true into false
    note_overrides: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class FindingRecord(BaseModel):
    """The finding for one deduction. Produced by apply_finding_rules and dispute_judge_agent."""

    deduction_id: str
    agreement_ids: list[str]
    finding: Finding
    reason: Reason
    # INR, 2 decimals
    disputable_amount: float = 0.0
    # "amount 65000.00 - fee 50000.00 = 15000.00"
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    # 0..1, only where a model gave one
    confidence: float | None = None
    # set when reason == "unclear"
    unclear_why: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class Dispute(BaseModel):
    """One deduction with its route. This is the `deductions` record in results.json (all of them)."""

    deduction_id: str
    agreement_ids: list[str]
    finding: Finding
    # never "unclear" here: an undecided case is analyst
    reason: Reason
    disputable_amount: float
    route: Route
    evidence: list[Evidence]
    # optional extras the workbench uses; the judges' scorer ignores them
    why_route: str = ""
    calculation: str = ""
    decided_by: DecidedBy = "rules"
    detail: dict[str, Any] = Field(default_factory=dict)
```

## 4. Tables in the store

Raw tables are `raw.<file>` exactly as generated (binding columns in the statement). Blocks write the layers below with `ctx.store.write(...)` or `ctx.store.write_query(...)`. A column listed here must exist; a block may add columns.

### Clean layer (`load_tables`)

| Table | Columns |
|---|---|
| `clean.retailers` | `retailer_id, name` |
| `clean.stores` | `store_id, retailer_id, region, cluster` |
| `clean.products` | `product_id, brand, category, list_price` |
| `clean.deductions` | `deduction_id, retailer_id, invoice_id, date, period_start, period_end, amount, stores_cited, reference_text` |
| `clean.visits` | `visit_id, store_id, date, month, display_present, shelf_share_pct, promo_price_seen, out_of_stock, rep_notes` |
| `clean.sales_weekly` | `week, store_id, product_id, units, price` |

`month` on `clean.visits` is `YYYY-MM` from `date`. Booleans are real booleans; an empty cell stays null (an empty value never shows the mechanic). `stores_cited` stays pipe-separated text.

### KPI layer (`compute_kpis`)

| Table | Columns |
|---|---|
| `kpi.visits_monthly` | `store_id, month, visits, display_visits, price_visits, out_of_stock_visits, avg_shelf_share_pct` |
| `kpi.promo_sales` | `agreement_id, week, units, revenue` (weekly sales of the agreement's products in its stores, within its dates) |

## 5. How blocks connect

Output fields of one step become input fields of the next. All names below are exact.

| Block | Reads (store / documents) | Takes (input fields) | Returns (output fields) | Writes |
|---|---|---|---|---|
| `load_tables` | `raw.*` | none | `tables: dict[str,int]` (row counts) | `clean.*` |
| `read_agreements` | documents `agreements` | none | `terms: list[AgreementTerms]`, `amendments: list[Amendment]`, `repairs: int`, `failed: list[str]` | none |
| `apply_amendments` | none | `terms: list[AgreementTerms]`, `amendments: list[Amendment]` | `effective_terms: list[AgreementTerms]`, `applied: int` | none |
| `build_graph` | `clean.retailers`, `clean.stores`, `clean.products` | `effective_terms: list[AgreementTerms]` | `graph: GraphFile` (`contract.graph`) | none |
| `compute_kpis` | `clean.*` | `effective_terms: list[AgreementTerms]` | `counts: dict[str,int]` | `kpi.*` |
| `match_deductions` | `clean.deductions`, `clean.stores` | `effective_terms: list[AgreementTerms]` | `matches: list[Match]`, `unmatched: int`, `stats: dict[str,int]` | none |
| `read_rep_notes` | `clean.visits` | none | `note_flags: list[NoteFlag]`, `skipped: int`, `stats: dict[str,int]` | none |
| `compute_compliance` | `clean.visits`, `clean.stores`, `clean.deductions` | `effective_terms`, `matches: list[Match]`, `note_flags: list[NoteFlag]` | `compliance: list[Compliance]` | none |
| `apply_finding_rules` | `clean.deductions` | `effective_terms`, `matches`, `compliance` | `settled: list[FindingRecord]`, `unclear: list[FindingRecord]` | none |
| `dispute_judge_agent` | store, graph tools | `unclear: list[FindingRecord]`, `effective_terms`, `graph: GraphFile` | `resolved: list[FindingRecord]`, `capped: int`, `fallbacks: int` | none |
| `verify_evidence` | `clean.*`, documents | `settled`, `resolved`, `effective_terms` | `verified: list[FindingRecord]`, `downgraded: int` | none |
| `route_by_limits` | `meta` (`auto_file_limit_inr`) | `verified: list[FindingRecord]` | `disputes: list[Dispute]` (all deductions) | none |
| `write_dispute_packs` | none | `disputes: list[Dispute]` | `files: list[str]` | outbox only |
| `track_outcomes` | none | `disputes: list[Dispute]` | `ledger: list[dict]`, `summary: str`, `by_retailer: list[dict]`, `by_reason: list[dict]` | none |

Notes on the wiring:

- `usecase.yaml` cannot concatenate two lists, so a block that needs two sets takes both (`verify_evidence` takes `settled` and `resolved`) and merges them inside.
- `build_graph` returns a `GraphFile`. The runner loads `ctx.graph` only from a file in the data folder, so the agent block builds `Graph` from the `graph` input itself (`from contract.graph import Graph`, allowed because `contract/` is not a block). Check this in A4.
- `apply_finding_rules` puts a deduction in `unclear` when the match is ambiguous or low-score (`Match.unclear_why`), an agreement failed validation, or the notes are `ambiguous`. It sets `unclear_why`. Everything else is settled by the finding rules in order.
- `apply_finding_rules` finds duplicates itself, from `clean.deductions` and `matches`: same set of matched agreement ids, same `period_start`; earlier means earlier `date`, then lower `deduction_id`.
- A two-agreement deduction: the fee is the sum of both fees, cited stores are checked against both agreements' stores combined, and the first rule that fails for either agreement decides.
- `route_by_limits` sets `auto_filed` only if `finding` is `invalid` or `partial`, `disputable_amount <= auto_file_limit_inr` (read from `meta.json`), `decided_by != "fallback"` and the evidence was verified. `no_agreement`, `insufficient_evidence`, anything over the limit and any `unclear` case is `analyst`. `valid` is `none`. A valid deduction is never `auto_filed`.
- `route_by_limits` returns one `Dispute` for every deduction (600), because the judges pair all of them.
- `results:` in `usecase.yaml` maps `deductions: $route.disputes`.

## 6. Example objects

An agreement, a match, a finding and the resulting dispute (values are made up):

```json
{"agreement_id": "A017", "retailer_id": "R03", "promo_code": "PROMO-4821", "mechanic": "display",
 "products": ["P012", "P013"], "stores": ["S0101", "S0102", "S0103", "S0104"], "cluster": null,
 "start_date": "2026-03-01", "end_date": "2026-08-31", "monthly_fee": 50000.0,
 "compliance_threshold_pct": 80.0, "shelf_share_pct": null,
 "amended_by": ["A017_amend_1"],
 "text": "Retailer R03 will set up an end-cap display ... monthly fee INR 50,000 ...",
 "source_files": ["agreements/A017.md", "agreements/A017_amend_1.md"]}
```

```json
{"deduction_id": "D0042", "agreement_ids": ["A017"], "method": "exact", "score": null,
 "candidates": [], "unclear_why": null,
 "evidence": [{"source": "deductions", "id": "D0042", "quote": "A017 endcap Mar"}]}
```

```json
{"deduction_id": "D0042", "agreement_ids": ["A017"], "finding": "partial", "reason": "over_fee",
 "disputable_amount": 15000.0, "calculation": "amount 65000.00 - fee 50000.00 = 15000.00",
 "decided_by": "rules",
 "evidence": [{"source": "deductions", "id": "D0042", "quote": "A017 endcap Mar"},
              {"source": "agreements", "id": "A017", "quote": "monthly fee INR 50,000"}]}
```

```json
{"deduction_id": "D0042", "agreement_ids": ["A017"], "finding": "partial", "reason": "over_fee",
 "disputable_amount": 15000.0, "route": "auto_filed",
 "evidence": [{"source": "deductions", "id": "D0042", "quote": "A017 endcap Mar"},
              {"source": "agreements", "id": "A017", "quote": "monthly fee INR 50,000"}]}
```

## 7. How results map to the answer key

| Our `Dispute` field | Key `deductions` field | How it is compared |
|---|---|---|
| `deduction_id` | `deduction_id` | pairing: one record per deduction, all 600 |
| `agreement_ids` | `agreement_ids` | compared as a set; exactly right counts |
| `finding` | `finding` | exact match |
| `reason` | `reason` | exact match (empty string for valid, no_agreement, insufficient_evidence) |
| `disputable_amount` | `disputable_amount` | within 1% |
| `route` | (derived) | `auto_filed` only for invalid or partial within the limit; a valid deduction that is `auto_filed` fails the pass test |
| `evidence` | (derived) | every automatic filing must cite every matched agreement plus the deciding evidence (see the statement) |

`research/eval.py` uses `ID_FIELDS = {"deductions": ["deduction_id"]}`.

## 8. Open items that need `data/SCHEMA.md`

These change field values, not names. Fill them in when the schema is agreed with the other team.

| Item | Affects |
|---|---|
| Agreement and amendment id formats, promo code format | `AgreementTerms.agreement_id`, `promo_code`, `Amendment.number`, matching regexes |
| `reference_text` forms (agreement id, promo code, joined for two promotions) | `match_deductions` methods |
| How an agreement names its stores (a list, or a cluster) and its products | `AgreementTerms.stores`, `cluster`, `products` |
| How an amendment states what it replaces | `Amendment`, `apply_amendments` |
| Phrases the generator uses for "display or price was not there" | `read_rep_notes` |
| Which month a visit counts in; store with no visits; "fewer than half" | `compute_compliance`, `apply_finding_rules` |
| Rounding and tie-break (mentor signs) | `apply_finding_rules` |

## 9. Changing this file

1. Open a pull request that changes this file and every block that uses the changed model, together.
2. Bump the version at the top.
3. Every owner of an affected block approves.
4. Run `make check` and the end-to-end test (G4) before merging.

Suggested check (add with A4): a test that reads the code block in section 3, builds the models, and validates each block's `input_model` and `output_model` field names and types against them.
