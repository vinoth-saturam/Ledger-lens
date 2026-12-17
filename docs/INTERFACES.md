# Interfaces: the shared data shapes (Statement 3, ShelfGuard)

**Version 6, draft.** Task P2 in `docs/BUILD_PLAN.md`. Every block owner approves the pull request that changes this file. Value formats come from `data/SCHEMA.md` version 1 (the organisers' file); section 8 lists what blocks must take from it. Version 3 changes no model, field name or value list: it changes what blocks 2 to 4 read, the examples and section 8. Version 4 adds step 21, `estimate_promo_roi` (`roi`), to section 5: a new step at the end that no other step reads, so no existing model or field changes. Version 5 adds steps 22 to 25, `detect_deduction_anomalies` (`anomaly`), `plan_store_visits` (`visitplan`) and `score_recovery` (`score`) and `rank_revenue_opportunities` (`opportunities`), to section 5 in the same way: new steps at the end that no other step reads, so no existing model or field changes. Version 6 adds step 26, `propose_promo_reorder` (`reorder`), in the same way: a new step at the end that no other step reads, so no existing model or field changes.

Blocks never import each other, so each block declares its own pydantic models. The runner links blocks by **field name**: it takes one step's output with `model_dump()` and validates it into the next block's `input_model` (`$step.field` in `usecase.yaml`). A renamed field fails at run time, not at review. So the names, types and values below are binding. Copy the models from section 3 into each block that uses them; do not import them.

## 1. Rules

| # | Rule |
|---|---|
| 1 | Field names and value lists in this file are exact. Do not rename a field or change its type. |
| 2 | A block may **add** optional fields to a model it returns. It never removes or renames one. |
| 3 | Settings are not in this file: each block's `manifest.yaml` lists its own. |
| 4 | Money is `float` in INR, rounded to 2 decimals. Compute in `decimal.Decimal` inside one function, then convert. `results.json` must hold a number, and the pass test compares within 1%. |
| 5 | Dates are `datetime.date` (`YYYY-MM-DD`; import `datetime as dt`, because a field is also called `date`). A month is a string `YYYY-MM`. A deduction's month is `period_start[:7]`. |
| 6 | Lists in CSV cells are `a\|b\|c`; inside models they are `list[str]`. |
| 7 | Every finding, match and filing carries `evidence: list[Evidence]`. `source` is exactly `deductions`, `visits`, `stores` or `agreements`; `id` is the row id, or the agreement file name without `.md` (`A001`, `A001_amend_2`). |
| 8 | Nothing here comes from `_key/`. Blocks never read it. Section 7 shows the key's fields only to explain how results are scored. |
| 9 | The limit comes from `ctx.store.meta["params"]["auto_file_limit_inr"]`, never from code. |
| 10 | The graph travels as a `contract.graph.GraphFile` output and input. The judges' data has no graph file, so nothing reads `ctx.graph`. |

## 2. Value lists

| Name | Values |
|---|---|
| `Mechanic` | `display`, `shelf_placement`, `price_cut` |
| `FindingValue` | `valid`, `invalid`, `partial`, `no_agreement`, `insufficient_evidence` |
| `ReasonValue` | `duplicate`, `outside_dates`, `wrong_stores`, `below_compliance`, `over_fee`, `""` (empty for valid, no_agreement, insufficient_evidence) |
| `RouteValue` | `auto_filed`, `analyst`, `none` |
| `EvidenceSource` | `deductions`, `visits`, `stores`, `agreements` |
| `ExceptionReason` | `NO_AGREEMENT`, `INSUFFICIENT_EVIDENCE`, `MATCH_UNCLEAR`, `TERMS_NEEDS_REVIEW`, `AGENT_CAP`, `AGENT_UNDECIDED`, `MODEL_ERROR`, `EVIDENCE_CHECK_FAILED`, `OVER_LIMIT`, `PER_RUN_CAP` |
| `MatchMethod` | `named_id`, `named_code`, `fuzzy`, `fit`, `model`, `agent`, `none` |
| `DecidedBy` | `rules`, `agent`, `fallback` |
| `TermName` | `retailer_id`, `stores`, `cluster`, `products`, `mechanic`, `start`, `end`, `monthly_fee`, `threshold_pct`, `shelf_share_pct`, `promo_code` |
| `ParsedBy` | `rules`, `model` |
| `LedgerStatus` | `filed`, `queued`, `open`, `won`, `lost`, `written_off`, `withdrawn` |
| `Tag` (key only) | `duplicate`, `two_promotions`, `missing_visits`, `notes_contradict`, `amended` |

Which finding goes with which reason, amount and route:

| `finding` | `reason` | `disputable_amount` | `route` |
|---|---|---|---|
| `no_agreement` | `""` | 0 | `analyst` (`NO_AGREEMENT`) |
| `invalid` | `duplicate`, `outside_dates`, `wrong_stores`, `below_compliance` | full deduction amount | `auto_filed` if ≤ limit, else `analyst` (`OVER_LIMIT`) |
| `insufficient_evidence` | `""` | 0 | `analyst` (`INSUFFICIENT_EVIDENCE`) |
| `partial` | `over_fee` | amount − monthly fee (sum of fees for two agreements) | `auto_filed` if ≤ limit, else `analyst` (`OVER_LIMIT`) |
| `valid` | `""` | 0 | `none`; `analyst` if it carries an exception (the system could not decide) |

Any case the system could not decide goes to `analyst` with its exception reason (`MATCH_UNCLEAR`, `TERMS_NEEDS_REVIEW`, `AGENT_CAP`, `AGENT_UNDECIDED`, `MODEL_ERROR`, `EVIDENCE_CHECK_FAILED`, `PER_RUN_CAP`). Such a record keeps the rule engine's finding, reason and amount, and is never `auto_filed`.

## 3. The models

```python
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

Mechanic = Literal["display", "shelf_placement", "price_cut"]
FindingValue = Literal[
    "valid", "invalid", "partial", "no_agreement", "insufficient_evidence"
]
ReasonValue = Literal[
    "duplicate", "outside_dates", "wrong_stores", "below_compliance", "over_fee", ""
]
RouteValue = Literal["auto_filed", "analyst", "none"]
EvidenceSource = Literal["deductions", "visits", "stores", "agreements"]
ExceptionReason = Literal[
    "NO_AGREEMENT",
    "INSUFFICIENT_EVIDENCE",
    "MATCH_UNCLEAR",
    "TERMS_NEEDS_REVIEW",
    "AGENT_CAP",
    "AGENT_UNDECIDED",
    "MODEL_ERROR",
    "EVIDENCE_CHECK_FAILED",
    "OVER_LIMIT",
    "PER_RUN_CAP",
]
MatchMethod = Literal[
    "named_id", "named_code", "fuzzy", "fit", "model", "agent", "none"
]
DecidedBy = Literal["rules", "agent", "fallback"]
TermName = Literal[
    "retailer_id",
    "stores",
    "cluster",
    "products",
    "mechanic",
    "start",
    "end",
    "monthly_fee",
    "threshold_pct",
    "shelf_share_pct",
    "promo_code",
]
ParsedBy = Literal["rules", "model"]
LedgerStatus = Literal[
    "filed", "queued", "open", "won", "lost", "written_off", "withdrawn"
]


class Evidence(BaseModel):
    source: EvidenceSource
    id: str  # row id, or agreement file name without .md
    quote: str | None = None


# --- agreements --------------------------------------------------------------


class AgreementFileTerms(BaseModel):
    """Terms stated in ONE file. For an amendment, None means "not changed here"."""

    file_id: str  # "A001" or "A001_amend_2"
    agreement_id: str  # "A001"
    amendment_no: int  # 0 for the base agreement
    retailer_id: str | None = None
    stores: list[str] | None = None
    cluster: str | None = None
    products: list[str] | None = None
    mechanic: Mechanic | None = None
    start: dt.date | None = None  # always the 1st of a month
    end: dt.date | None = None  # always the last day of a month
    monthly_fee: float | None = None
    threshold_pct: float | None = None
    shelf_share_pct: float | None = None
    promo_code: str | None = None
    quotes: dict[TermName, str] = Field(
        default_factory=dict
    )  # term -> line quoted from the file
    parsed_by: ParsedBy = "rules"
    needs_review: bool = False


class UnparsedFile(BaseModel):
    file_id: str
    agreement_id: str
    why: str  # which term the patterns could not read


class EffectiveTerms(BaseModel):
    """One agreement after every amendment, highest number winning per term."""

    agreement_id: str
    retailer_id: str
    promo_code: str
    mechanic: Mechanic
    start: dt.date
    end: dt.date
    stores: list[str]  # cluster already expanded to store ids
    cluster: str | None = None
    products: list[str]
    monthly_fee: float
    threshold_pct: float
    shelf_share_pct: float | None = None  # only for shelf_placement
    source_file: dict[TermName, str]  # term -> "A001" or "A001_amend_2" that set it
    quotes: dict[TermName, str] = Field(default_factory=dict)
    amendments: list[str] = Field(default_factory=list)  # file ids applied, in order
    needs_review: bool = False  # a file of this agreement could not be read fully
    review_why: str = ""


# --- visits and compliance ---------------------------------------------------


class NoteFlag(BaseModel):
    visit_id: str
    store_id: str
    date: dt.date
    denies_display: bool = False  # the note says the display was not there
    denies_price: bool = False  # the note says the promo price was not there
    unclear: bool = False  # a phrase matched weakly or both ways
    quote: str | None = None


class StoreOverride(BaseModel):
    """The agent's corrected reading of one store's compliance in one month."""

    agreement_id: str
    month: str  # "YYYY-MM"
    store_id: str
    complies: bool
    why: str
    evidence: list[Evidence]


# --- matching ----------------------------------------------------------------


class Match(BaseModel):
    deduction_id: str
    retailer_id: str
    agreement_ids: list[str]  # empty = no agreement
    method: MatchMethod
    score: float = 1.0  # 0..1; 1 for exact
    named: list[str] = Field(
        default_factory=list
    )  # ids or codes found in reference_text
    unclear: bool = False
    candidates: list[str] = Field(
        default_factory=list
    )  # closest agreement ids when unclear
    evidence: list[Evidence] = Field(default_factory=list)


# --- findings ----------------------------------------------------------------


class Finding(BaseModel):
    deduction_id: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    evidence: list[Evidence]
    deciding_rule: int | None = None  # 1..7; None for valid
    deciding_file: str | None = None  # agreement or amendment file whose term decided
    calculation: str = ""  # e.g. "250000.00 - 180000.00 = 70000.00"
    decided_by: DecidedBy = "rules"
    unclear: bool = False
    unclear_why: str = ""
    exception: ExceptionReason | None = None


class AnalystHandoff(BaseModel):
    """A case the agent could not decide."""

    deduction_id: str
    exception: ExceptionReason  # AGENT_CAP, AGENT_UNDECIDED, MODEL_ERROR, MATCH_UNCLEAR
    why: str
    evidence: list[Evidence] = Field(default_factory=list)


# --- results, filing and ledger ----------------------------------------------


class DeductionRecord(BaseModel):
    """One per deduction; the list becomes results.json record type `deductions`."""

    deduction_id: str
    retailer_id: str  # from clean.deductions; the ledger and packs need it
    month: str  # "YYYY-MM"
    date: dt.date  # the deduction date; the per-run cap holds the newest first
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    disputable_amount: float
    route: RouteValue
    evidence: list[Evidence]
    # extras the workbench uses; the judges' scorer ignores them
    exception: ExceptionReason | None = None
    decided_by: DecidedBy = "rules"
    deciding_file: str | None = None
    calculation: str = ""


class FiledDispute(BaseModel):
    deduction_id: str
    retailer_id: str
    amount: float
    pack_file: str  # outbox path, planned in a dry run
    idempotency_key: str  # deduction_id + finding + reason + amount, hashed


class RollbackRow(BaseModel):
    deduction_id: str
    pack_file: str
    reverse_action: Literal["withdraw_dispute"] = "withdraw_dispute"
    idempotency_key: str  # same key as the filing it reverses


class LedgerRow(BaseModel):
    deduction_id: str
    retailer_id: str
    month: str
    agreement_ids: list[str]
    finding: FindingValue
    reason: ReasonValue
    amount: float
    route: RouteValue
    status: LedgerStatus  # a run sets filed or queued; the workbench sets the rest
    as_of_date: dt.date  # from ctx.store.meta; a block has no run id
```

## 4. Tables in the store

Raw tables are `raw.<file>` exactly as generated. Blocks write the layers below with `ctx.store.write(...)` or `ctx.store.write_query(...)`. A listed column must exist; a block may add columns.

### Clean layer (`load_tables`)

| Table | Columns |
|---|---|
| `clean.retailers` | `retailer_id, name` |
| `clean.stores` | `store_id, retailer_id, region, cluster` |
| `clean.products` | `product_id, brand, category, list_price` |
| `clean.deductions` | `deduction_id, retailer_id, invoice_id, date, period_start, period_end, month, amount, stores_cited, reference_text` (`stores_cited` stays pipe-separated text; `month` = `YYYY-MM`) |
| `clean.visits` | `visit_id, store_id, date, month, display_present, shelf_share_pct, promo_price_seen, out_of_stock, rep_notes` (booleans as `true`/`false`/null; empty stays null) |
| `clean.sales_weekly` | `week, store_id, product_id, units, price` |
| `clean.load_issues` | `table, row_id, column, problem` |

### KPI layer (`compute_compliance_kpis`, `record_dispute_outcomes`)

| Table | Columns |
|---|---|
| `kpi.store_month_compliance` | `agreement_id, month, store_id, visits, mechanic_shown, out_of_stock, complies, visit_ids, override_visit_ids, note_quote, note_unclear` (one row per store in scope, also with 0 visits; id lists are pipe-separated) |
| `kpi.agreement_month_compliance` | `agreement_id, month, stores_in_scope, stores_visited, stores_complying, compliance_rate, threshold_pct, enough_visits` |
| `kpi.promo_sales_lift` | `agreement_id, week, units, baseline_units, lift_pct` (supporting evidence only) |
| `kpi.dispute_ledger` | the `LedgerRow` fields |

`complies` follows the statement exactly: more than half of the store's visits that month show the mechanic, and no more than half show out of stock; empty never shows; exactly half is not more than half; a note can only turn a true checkbox false; shelf share is never overridden. `enough_visits` = `stores_visited * 2 >= stores_in_scope`; rule 5 fires when it is false.

## 5. How blocks connect

Output fields of one step become input fields of the next; names are exact. `usecase.yaml` cannot join two lists, so a block that needs two sets takes both and merges them inside.

| # | Block (`step id`) | Reads | Takes (input fields) | Returns (output fields) | Writes |
|---|---|---|---|---|---|
| 1 | `load_tables` (`load`) | `raw.*` | none | `tables: dict[str,int]`, `issues: int` | `clean.*` |
| 2 | `parse_agreement_terms` (`parse`) | documents `agreements`, `clean.retailers`, `clean.products` | none | `terms: list[AgreementFileTerms]`, `unparsed: list[UnparsedFile]` | none |
| 3 | `extract_agreement_terms` (`extract`) | documents `agreements`, `clean.retailers`, `clean.products` | `terms`, `unparsed` | `terms: list[AgreementFileTerms]` (all files), `needs_review: list[str]` | none |
| 4 | `consolidate_amendments` (`agreements`) | `clean.stores` | `terms` | `agreements: list[EffectiveTerms]`, `unreadable: list[str]` (agreement ids with no usable terms), `problems: list[str]` | none |
| 5 | `build_graph` (`graph`) | `clean.*` | `agreements` | `graph: GraphFile` | none |
| 6 | `classify_rep_notes` (`notes`) | `clean.visits` | none | `note_flags: list[NoteFlag]`, `unclear: int` | none |
| 7 | `compute_compliance_kpis` (`kpis`) | `clean.*` | `agreements`, `note_flags` | `tables: dict[str,int]` | `kpi.store_month_compliance`, `kpi.agreement_month_compliance`, `kpi.promo_sales_lift` |
| 8 | `match_deductions` (`match`) | `clean.deductions` | `agreements`, `unreadable` | `matches: list[Match]` | none |
| 9 | `read_deduction_references` (`refs`) | `clean.deductions` | `matches`, `agreements` | `matches: list[Match]` (all, unclear ones resolved where possible) | none |
| 10 | `apply_finding_rules` (`rules`) | `clean.deductions`, `kpi.*` | `matches`, `agreements`, `store_overrides`, `handoffs`, `resolved` (the last three default `[]`) | `findings: list[Finding]` | none |
| 11 | `review_unclear_cases` (`agent`) | store through tools | `findings`, `matches`, `agreements`, `graph` | `matches: list[Match]`, `store_overrides: list[StoreOverride]`, `resolved: list[str]`, `handoffs: list[AnalystHandoff]`, `capped: int`, `fallbacks: int` | none |
| 10b | `apply_finding_rules` again (`final`) | as above | `matches: $agent.matches`, `agreements`, `store_overrides: $agent.store_overrides`, `handoffs: $agent.handoffs`, `resolved: $agent.resolved` | `findings` | none |
| 12 | `verify_evidence` (`verify`) | `clean.*`, documents | `findings`, `agreements` | `findings` (failures get `EVIDENCE_CHECK_FAILED`), `failed: int` | none |
| 12b | `self_check_findings` (`selfcheck`) | `clean.deductions`, `kpi.store_month_compliance` | `findings`, `agreements` | `findings` (a finding that does not re-derive gets `EVIDENCE_CHECK_FAILED`), `checked`, `failed` | none |
| 13 | `route_by_limits` (`route`) | `meta`, `clean.deductions` | `findings: $selfcheck.findings` | `records: list[DeductionRecord]` | none |
| 14 | `cap_filings_per_run` (`cap`) | none | `records` | `records` (held ones → `analyst`, `PER_RUN_CAP`), `held: int` | none |
| 15 | `file_disputes` (`file`) | `clean.deductions`, `raw.dispute_history` if present | `records`, `agreements` | `filed: list[FiledDispute]`, `queued: int`, `already_handled: int` | outbox only |
| 16 | `record_dispute_rollback` (`rollback`) | none | `filed` | `rollback: list[RollbackRow]` | outbox only |
| 17 | `record_dispute_outcomes` (`outcomes`) | `meta` | `records`, `filed` | `ledger: list[LedgerRow]`, `summary: str` (the runner prints the last step's `summary` at the end of `make demo`) | `kpi.dispute_ledger`; ledger file in the outbox |
| 18 | `forecast_recovery` (`forecast`) | `clean.deductions`, `kpi.agreement_month_compliance` | `records: $cap.records`, `agreements` | `forecasts: list[Forecast]` (held cases only: likely amount, range, confidence, likely reason, why, next step), `held`, `likely_total`, `expected_total` | none |
| 21 | `estimate_promo_roi` (`roi`) | `clean.sales_weekly`, `kpi.store_month_compliance` | `agreements`, `tables: $kpis.tables` (only to run after `kpis`) | `estimates: list[RoiEstimate]` (one per agreement: revenue, baseline, incremental revenue, fee paid, return on fee, confidence, compliance, missed revenue, recommendation, why, evidence), `fee_total`, `incremental_revenue_total`, `missed_revenue_total`, `recommendations` | `kpi.promo_roi`, `kpi.promo_roi_scope` |
| 22 | `detect_deduction_anomalies` (`anomaly`) | none (reads the findings) | `records: $cap.records` | `anomalies: list[Anomaly]` (a retailer-month whose invalid share or disputable amount is several times the retailer's own earlier months: the numbers, top reason, confidence, explanation, cited deductions), `retailers_flagged`, `amount_at_stake_total`, `months_checked` | `kpi.deduction_anomalies` |
| 23 | `plan_store_visits` (`visitplan`) | `clean.deductions`, `clean.stores`, `kpi.agreement_month_compliance`, `kpi.store_month_compliance` | `records: $cap.records`, `agreements`, `tables: $kpis.tables` (only to run after `kpis`) | `plans: list[VisitPlan]` (agreements with too few visits: stores to visit, what their held cases cost, the monthly fee exposed, evidence), `clusters`, `stores_to_visit`, `held_amount_total`, `fee_exposed_total` | `kpi.store_visit_plan` |
| 24 | `score_recovery` (`score`) | `raw.dispute_history` if present | `records: $cap.records` | `scores: list[CaseScore]` (open invalid and partial deductions: win rate, expected amount, what the rate rests on), `rates: list[ReasonRate]`, `outcomes_used`, `learned`, `expected_total`, `expected_held`, `expected_filed` | `kpi.recovery_scores` |
| 25 | `rank_revenue_opportunities` (`opportunities`) | `clean.retailers` (names, optional) | `scores: $score.scores`, `plans: $visitplan.plans`, `anomalies: $anomaly.anomalies`, `estimates: $roi.estimates` (all default `[]`; an input from a step the canvas does not draw is left out) | `opportunities: list[Opportunity]` (the ranked rows: kind of amount, action, worth, how sure, source, reason, explanation, evidence), `headline`, `headline_by` (`model` or `template`), `totals` by kind, `themes`, `portfolio`, `summary` | none |
| 26 | `propose_promo_reorder` (`reorder`) | `clean.sales_weekly`, `clean.visits` (optional) | `agreements`, `estimates: $roi.estimates` (only `extend` rows are used) | `proposals: list[ReorderProposal]` (units a week, cover weeks, units and value per product, urgent stores, reason, evidence), `reorder_units_total`, `value_total`, `urgent_total`, `summary` | `kpi.promo_reorder` |
| 27 | `estimate_promo_pass_through` (`passthrough`) | `clean.sales_weekly`, `clean.products`, `kpi.agreement_month_compliance` | `agreements`, `tables: $kpis.tables` (only to run after `kpis`) | `estimates: list[PassThrough]` (one per price-cut agreement: fee, discount shoppers got, share passed through, amount not passed on, the part no dispute can claim, live weeks, per-unit figures, the fee if paid per unit, suggestion, why, figures per store, evidence), `fee_total`, `discount_total`, `reached_shoppers_total`, `not_passed_on_total`, `gap_beyond_disputes_total`, `suggestions`, `summary` | `kpi.promo_pass_through` |

Notes on the wiring:

- The agent never changes a finding or an amount. It returns corrected **inputs** (matches, store overrides) and handoffs. The rules then run a second time (step `final`) on those inputs, so duplicates are re-decided across all 600 with the corrected matches.
- `apply_finding_rules` marks `unclear` (and `unclear_why`) for the signals in BUILD_PLAN §3.2. Every unclear deduction leaves the agent step in exactly one of `resolved` or `handoffs`; over the cap it is a handoff with `AGENT_CAP`. The `final` run keeps the rule finding for a handoff and sets its exception, so it goes to the analyst.
- A deduction matched to an agreement with `needs_review` gets `TERMS_NEEDS_REVIEW`. The agent cannot clear it. A deduction naming an `unreadable` agreement is `MATCH_UNCLEAR`.
- A visit cited for `below_compliance` comes from `visit_ids` of a non-complying store, with `note_quote` when a note decided it. `note_unclear` marks a case unclear only when reading the note the other way would change the finding.
- Evidence on every finding cites each matched agreement's base file, plus the deciding amendment file or row.
- A term's deciding file is the highest-numbered amendment that states it, otherwise the original (`data/SCHEMA.md` §10). For two agreements, `over_fee` and `wrong_stores` cite the deciding file of **both**; `outside_dates` cites the deciding file of each agreement that fails; `below_compliance` cites a visit to a non-complying store of an agreement that fails. `deciding_file` holds one of them for display; `evidence` holds them all, and `verify_evidence` checks `evidence`.
- `agreement_ids` are always original ids (never amendment file ids), sorted.
- `dispute_history.csv` is optional and ours alone (`docs/dispute_history_proposal.md`; it is not part of `data/SCHEMA.md`). When it is missing (always, in judged data) nothing changes. When present, `file_disputes` skips any deduction already filed or closed, and `record_dispute_outcomes` keeps its earlier status. `results.json` still reports the finding and route the rules give.
- Outbox file names are plain names (no folders), built from the `deduction_id`, so a re-run overwrites instead of adding a second filing. A block cannot read the outbox or an earlier run.
- `route_by_limits` sets `auto_filed` only when `finding` is `invalid` or `partial`, `disputable_amount <= limit`, `exception` is empty and `decided_by != "fallback"`. A `valid` record is never `auto_filed`: it is `none`, or `analyst` if it carries an exception.
- `cap_filings_per_run` is off (`cap: null`) in `make eval` and `make demo`.
- `usecase.yaml` results: `deductions: $cap.records`.
- `estimate_promo_roi` is supporting evidence only, like sales lift: nothing reads its output but the Studio's Promotion ROI report, and it never changes a finding, amount or route. `make eval` runs it; it adds about a second.
- `propose_promo_reorder` (step 26) reads only the promotions `estimate_promo_roi` proposed to extend, and proposes a quantity to order (there is no stock-on-hand data): supporting evidence only, it changes no finding, amount or route.
- `estimate_promo_pass_through` (step 27, added after the hand-in) sets price-cut fees against the discount shoppers really got: supporting evidence only, it changes no finding, amount or route. It does not know what the retailer pays for the goods, so it says nothing about the retailer's profit.
- Steps 22-25 are supporting evidence only, like step 21: nothing reads their output but the Studio's Revenue opportunities report, and none changes a finding, amount or route. `score_recovery` reads the optional `raw.dispute_history` (won and lost); with it missing, as in judged data, every case uses the block's starting rate and says so. `plan_store_visits` is forward-looking: a visit cannot change a month that has closed, so the held amount it shows is money already held, not money a visit would recover. `make eval` runs all three; they add about a quarter of a second.
- `rank_revenue_opportunities` lists at most `max_per_source` rows per source but counts everything: `totals` and `themes` (count and worth per theme, cash first) cover all candidates, and `portfolio` holds the ROI figures (fees paid, extra margin, return on fees, fees below break-even, missed revenue, expected recovery, visit fee exposed).
- `detect_deduction_anomalies` flags a jump in a retailer's invalid share only when a binomial test says it is unlikely to be chance (`max_p_value`); `score_recovery` backtests its learned win rates against the flat starting rate (leave-one-out squared error) and uses them only if they win (`require_backtest_win`); `rank_revenue_opportunities` is the only one of the four that may call a model, to write one headline, accepted only if every number in it was in what it was given. `make eval` runs them all: with a model key that is one extra model call of about a second.

## 6. Example objects

Values are made up, in the id formats of `data/SCHEMA.md` §2.

```json
{"agreement_id": "A014", "retailer_id": "R03", "promo_code": "KMV4821", "mechanic": "display",
 "start": "2026-07-01", "end": "2026-11-30", "stores": ["S014", "S022", "S107"], "cluster": "R03-N1",
 "products": ["P012", "P044"], "monthly_fee": 180000.0, "threshold_pct": 70.0, "shelf_share_pct": null,
 "source_file": {"end": "A014_amend_1", "monthly_fee": "A014", "stores": "A014"},
 "quotes": {"end": "The agreement now ends on 30 November 2026."},
 "amendments": ["A014_amend_1"]}
```

A match by promo code written with a hyphen, one of the allowed naming forms (section 8):

```json
{"deduction_id": "D0457", "retailer_id": "R03", "agreement_ids": ["A014"], "method": "named_code",
 "score": 1.0, "named": ["KMV4821"], "unclear": false, "candidates": [],
 "evidence": [{"source": "deductions", "id": "D0457", "quote": "co-op fee KMV-4821 Oct-26"}]}
```

```json
{"deduction_id": "D0457", "retailer_id": "R03", "month": "2026-10", "date": "2026-11-04",
 "agreement_ids": ["A014"], "finding": "partial", "reason": "over_fee",
 "disputable_amount": 70000.0, "route": "auto_filed", "decided_by": "rules", "deciding_file": "A014",
 "calculation": "250000.00 - 180000.00 = 70000.00",
 "evidence": [{"source": "agreements", "id": "A014", "quote": "Fee: Rs. 1,80,000 per month."},
              {"source": "deductions", "id": "D0457", "quote": null}]}
```

## 7. How results map to the answer key

| Our `DeductionRecord` field | Key field | Compared how |
|---|---|---|
| `deduction_id` | `deduction_id` | pairing (`ID_FIELDS = {"deductions": ["deduction_id"]}`) |
| `agreement_ids` | `agreement_ids` | as a set, exact |
| `finding`, `reason` | `finding`, `reason` | exact |
| `disputable_amount` | `disputable_amount` | within 1% |
| `route` | (from finding + amount) | `auto_filed` counts toward the auto line; a `valid` one fails the zero line |
| `evidence` | (checked against the data) | auto filings: every matched agreement + the deciding id (statement, "Evidence ids") |
| (none) | `tags` | used only for the per-tag report |

## 8. What blocks take from `data/SCHEMA.md` (version 1)

The schema settles values, not names. It is the organisers' file; read the section named before writing the block.

| Item | Rule | SCHEMA | Blocks |
|---|---|---|---|
| Ids | `R03`, `S014`, `P071`, `A017`, `A017_amend_2`, `D0412`, `V03188`, cluster `R03-N1` | §2 | all |
| Promo code | 3 upper-case letters + 4 digits (`KMV4821`) | §2 | `parse_agreement_terms`, `match_deductions` |
| Naming forms (only these name an agreement) | id: `A017`, `a017`, `A-017`; code: `KMV4821`, `kmv4821`, `KMV-4821`. No other spacing, no dropped zeros, no typos | §6, §12 C1 | `match_deductions`, `read_deduction_references` |
| What a reference names | its own retailer's agreements, or only unknown ones, or nothing; never mixed; at most two; id plus code of one agreement is one match | §6 | `match_deductions` |
| Retailer in an agreement | its name, its id, or both. The block returns `retailer_id`, looking names up in `clean.retailers` | §5 | `parse_agreement_terms`, `extract_agreement_terms` |
| Products in an agreement | a list of ids, a brand, or a brand and a category (`personal care` means `personal_care`). The block returns product ids, expanded from `clean.products` | §5 | same two |
| Stores in an agreement | a list of ids or one cluster id; `consolidate_amendments` expands the cluster | §5 | `consolidate_amendments` |
| Mechanic words | closed list per mechanic | §3 | `parse_agreement_terms` |
| Dates | `2026-03-01`, `1 March 2026` or `March 2026` (first day as a start, last day as an end); the `Signed on` date is never a term | §5 | `parse_agreement_terms` |
| Money and percentages | Indian grouping or none, with or without `₹`, `Rs.`, `Rs`, `INR`, or `<n> lakh`; `70%`, `70 percent`, `70 per cent` | §5 | `parse_agreement_terms` |
| Document shape | heading `# Promotion agreement A017` or `# Amendment 2 to A017`; free wording and order | §5 | `parse_agreement_terms` |
| Amendments | state only changed terms, each as a full new value; start and end are separate terms | §5 | `consolidate_amendments` |
| Rep notes | an overriding note says plainly the display or promo price was not there; the wording is free, so the other team's phrases differ from ours | §7 | `classify_rep_notes` |
| Empty `out_of_stock` | not out of stock | §4, §12 C4 | `compute_compliance_kpis` |
| Sales rows | only store and product pairs covered by an agreement, every week | §4, §12 C3 | `compute_compliance_kpis` |
| Evidence sources | the scorer also accepts `retailers`, `products`, `sales_weekly`; we cite only the statement's four, so `EvidenceSource` is unchanged | §10, §12 | `verify_evidence` |
| Undecided case | keeps its best finding, reason and amount, with `route` = `analyst` | §10 | `route_by_limits` |

Our own choices, not in the schema: `disputable_amount` is rounded half up to 2 dp; `compliance_rate` is not rounded; below the threshold means `rate × 100 < threshold`.

## 9. Changing this file

1. Open one pull request that changes this file and every block that uses the changed model.
2. Bump the version at the top.
3. Every owner of an affected block approves.
4. `make check` and the end-to-end test pass before merging.
