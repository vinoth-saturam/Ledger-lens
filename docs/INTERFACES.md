# Interfaces: the shared data shapes

**Version 1.** Task A3 in `docs/BUILD_PLAN.md`. Every block owner signs the pull request that changes this file.

Blocks never import each other, so each block declares its own pydantic models. The runner links blocks by **field name**: it takes the output of one step with `model_dump()` and validates it into the next block's `input_model` (`$step.field` in `usecase.yaml`). A renamed field fails at run time, not at review time. So the field names, types and allowed values below are binding. Copy the models in section 3 into each block that uses them; do not import them from anywhere.

## 1. Rules

| # | Rule |
|---|---|
| 1 | Field names and enum values in this file are exact. Do not rename, do not change a type. |
| 2 | A block may **add** optional fields to a model it produces (extra fields are ignored by blocks that do not know them). It never removes or renames one. |
| 3 | Settings are not in this file: each block's `manifest.yaml` lists its own. |
| 4 | Money is `float`, rounded to 2 decimals, in INR. Compute in `decimal.Decimal` inside one function, then convert. Reason: `results.json` must hold a number (pydantic writes `Decimal` as a string, which the judges' scorer may not read) and the pass test compares within 1%. |
| 5 | Timestamps are timezone-aware `datetime` (ISO 8601 with offset in the data). Dates are `date`. Never compare naive and aware values. |
| 6 | Lists in CSV cells are `a\|b\|c`; inside models they are `list[str]`. |
| 7 | Every model that leaves a block carries `evidence: list[Evidence]` where a statement requires a citation. |
| 8 | Blocks never read `_key/`. Nothing in this file comes from the answer key; the key's fields are listed in section 7 only to show how results map to it. |

## 2. Value lists

| Name | Values |
|---|---|
| `ServiceCode` | `relabel`, `restack`, `shrink_wrap`, `rush_crossdock`, `storage_past_free_days`, `dock_time_past_free_time`, `after_hours_receiving` |
| `Unit` | `per_pallet`, `per_pallet_per_day`, `per_started_hour`, `per_trailer` (fixed per service, see table below) |
| `EventKind` | `task`, `dock`, `storage`, `note` |
| `Reason` | `billable`, `warehouse_fault`, `within_free_time`, `excluded_client`, `already_billed` (these five match the answer key); internal only: `no_clause`, `unclear`, `evidence_failed`, `routine` |
| `Route` | `auto_added`, `analyst` |
| `DecidedBy` | `rules`, `agent`, `fallback` |
| `NoteFlag` | `fault`, `injection_suspected`, `same_as_task`, `ambiguous_client`, `ambiguous_pallets` |
| `Tag` | `minimum_charge`, `business_hours`, `warehouse_fault`, `same_event_twice`, `rate_change`, `injection` |

Fixed unit per service (binding in the statement):

| `ServiceCode` | `Unit` |
|---|---|
| `relabel`, `restack`, `shrink_wrap`, `rush_crossdock` | `per_pallet` |
| `storage_past_free_days` | `per_pallet_per_day` |
| `dock_time_past_free_time` | `per_started_hour` |
| `after_hours_receiving` | `per_trailer` |

Event references: `task:<task_id>`, `dock:<dock_event_id>`, `storage:<pallet_id>`, `note:<note_id>`. Clause references are exactly as numbered in the contract, for example `§3.2`. For a table with no single id column the id is the key columns joined with `|`.

## 3. The models

```python
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ServiceCode = Literal[
    "relabel", "restack", "shrink_wrap", "rush_crossdock",
    "storage_past_free_days", "dock_time_past_free_time", "after_hours_receiving",
]
Unit = Literal["per_pallet", "per_pallet_per_day", "per_started_hour", "per_trailer"]
EventKind = Literal["task", "dock", "storage", "note"]
Reason = Literal[
    "billable", "warehouse_fault", "within_free_time", "excluded_client",
    "already_billed", "no_clause", "unclear", "evidence_failed", "routine",
]
Route = Literal["auto_added", "analyst"]
DecidedBy = Literal["rules", "agent", "fallback"]


class Evidence(BaseModel):
    """Same as contract.scoring.Evidence."""
    source: str                 # table or file: "task_log", "contracts/C01.md", "invoice_lines"
    id: str                     # row id or clause ref: "T000123", "§3.2"
    quote: str | None = None    # exact text the reader can find, or None


class ClauseRule(BaseModel):
    """One billable clause of one client's contract, read from the contract text."""
    client_id: str
    clause_ref: str                         # "§3.2", exactly as numbered
    service_code: ServiceCode
    unit: Unit
    rate: float                             # INR per unit
    free_allowance: float | None = None     # days or hours, per allowance_unit
    allowance_unit: Literal["days", "hours"] | None = None
    minimum_charge: float | None = None     # INR per event
    business_hours_only: bool = False       # free time counts business hours only
    exclusions: list[str] = Field(default_factory=list)   # plain-text conditions that void the clause
    effective_from: date | None = None      # set on a dated (rate-change) clause
    replaces: str | None = None             # clause_ref whose rate this clause replaces
    text: str                               # the clause as written, for quotes and search
    source_file: str                        # "contracts/C01.md"


class Event(BaseModel):
    """One candidate unit of billable work. Produced by find_log_events and read_notes."""
    event_ref: str                          # "task:T1", "dock:D9", "storage:P3", "note:N7"
    source_refs: list[str]                  # every reference describing the same work
    kind: EventKind
    client_id: str | None                   # None only for a note that names no client yet
    warehouse_id: str
    start_ts: datetime                      # task ts, arrived_at, received_at, or note ts
    service_code: ServiceCode | None        # None when a note's service is not yet known
    pallet_id: str | None = None
    trailer_id: str | None = None
    pallets: int | None = None              # task row = 1; note states its count
    minutes_total: int | None = None        # dock: arrived_at to unload_end
    minutes_business: int | None = None     # dock: part inside business hours
    storage_days: int | None = None         # storage: shipped/as_of date minus received date
    after_hours: bool | None = None         # dock: arrived_at outside business hours
    flags: list[str] = Field(default_factory=list)        # NoteFlag values
    evidence: list[Evidence] = Field(default_factory=list)
    detail: dict[str, Any] = Field(default_factory=dict)  # free extras, never relied on by others


class Decision(BaseModel):
    """What was decided about one event. Produced by price_event and billing_judge_agent."""
    event_ref: str
    source_refs: list[str]
    client_id: str | None
    billable: bool
    reason: Reason
    service_code: ServiceCode | None = None
    clause_ref: str | None = None
    clause_count: int = 0                   # clauses in force that matched
    quantity: float | None = None           # billable units after free allowance and rounding up
    charge: float = 0.0                     # INR, 2 decimals; 0 when not billable
    calculation: str = ""                   # "3 pallets x 120.00 = 360.00; minimum 500.00 applies -> 500.00"
    decided_by: DecidedBy = "rules"
    confidence: float | None = None         # 0..1, only where a model gave one
    unclear_why: str | None = None          # set when reason == "unclear"
    evidence: list[Evidence] = Field(default_factory=list)


class Line(BaseModel):
    """One invoice line we would add. This is the `lines` record in results.json."""
    event_ref: str                          # any of the event's source_refs
    client_id: str
    service_code: ServiceCode
    clause_ref: str
    charge: float
    route: Route
    evidence: list[Evidence]
    # optional extras the workbench uses; the judges' scorer ignores them
    source_refs: list[str] = Field(default_factory=list)
    reason: str = ""                        # why this route
    calculation: str = ""
    decided_by: DecidedBy = "rules"
```

## 4. Tables in the store

Raw tables are `raw.<file>` exactly as generated (binding columns in the statement). Blocks write the layers below with `ctx.store.write(...)` or `ctx.store.write_query(...)`. A column listed here must exist; a block may add columns.

### Clean layer (`load_tables`)

| Table | Columns |
|---|---|
| `clean.task_log` | `task_id, event_ref, warehouse_id, client_id, ts, ts_utc, task_code, service_code, pallet_id, labour_minutes, operator_id` |
| `clean.dock_events` | `dock_event_id, event_ref, trailer_id, client_id, warehouse_id, arrived_at, arrived_at_utc, door, unload_start, unload_end, unload_end_utc` |
| `clean.storage` | `pallet_id, event_ref, client_id, warehouse_id, received_at, shipped_at` |
| `clean.supervisor_notes` | `note_id, event_ref, ts, ts_utc, warehouse_id, author, text` |
| `clean.invoice_lines` | `invoice_line_id, client_id, period, service_code, qty, rate, amount, source_ref` |
| `clean.warehouses` | `warehouse_id, tz, open_time, close_time, holidays` |
| `clean.clients` | `client_id, name, contract_file` |

`ts`, `arrived_at` and the other original columns keep the string as generated (with offset). `*_utc` is the same instant in UTC. `service_code` on `clean.task_log` is filled from the task-code map in `data/SCHEMA.md`, empty for routine codes.

### KPI layer (`compute_kpis`)

| Table | Columns |
|---|---|
| `kpi.task_minutes` | `task_id, event_ref, client_id, service_code, labour_minutes` |
| `kpi.dock_time` | `dock_event_id, event_ref, client_id, warehouse_id, minutes_total, minutes_business, hours_total, after_hours` |
| `kpi.storage_days` | `pallet_id, event_ref, client_id, warehouse_id, days, still_in_storage` |

## 5. How blocks connect

Output fields of one step become input fields of the next. All names below are exact.

| Block | Reads (store / documents) | Takes (input fields) | Returns (output fields) | Writes |
|---|---|---|---|---|
| `load_tables` | `raw.*` | none | `tables: dict[str,int]` (row counts) | `clean.*` |
| `compute_kpis` | `clean.*` | none | `counts: dict[str,int]` | `kpi.*` |
| `business_hours_clock` | (helper) | `intervals`, `calendar` | `minutes_in_hours`, `is_after_hours` | none |
| `contract_to_rules` | documents `contracts` | none | `rules: list[ClauseRule]`, `repairs: int`, `failed: list[str]` | none |
| `build_graph` | `clean.clients`, `clean.warehouses` | `rules: list[ClauseRule]` | `graph: GraphFile` (`contract.graph`) | none |
| `find_log_events` | `clean.*`, `kpi.*` | `rules: list[ClauseRule]` | `events: list[Event]` | none |
| `read_notes` | `clean.supervisor_notes` | `rules: list[ClauseRule]` (needed only by `model_with_clauses`) | `events: list[Event]`, `skipped: int`, `stats: dict[str,int]` | none |
| `link_and_dedupe` | `clean.invoice_lines` | `log_events: list[Event]`, `note_events: list[Event]` | `events: list[Event]`, `dropped: list[Decision]` (already billed) | none |
| `price_event` | none | `events: list[Event]`, `rules: list[ClauseRule]` | `settled: list[Decision]`, `unclear: list[Decision]` | none |
| `billing_judge_agent` | store, graph tools | `unclear: list[Decision]`, `rules: list[ClauseRule]`, `graph: GraphFile` | `resolved: list[Decision]`, `capped: int`, `fallbacks: int` | none |
| `verify_evidence` | `clean.*`, documents | `settled: list[Decision]`, `resolved: list[Decision]`, `rules: list[ClauseRule]` | `verified: list[Decision]`, `downgraded: int` | none |
| `route_by_limits` | `meta` (`auto_add_limit_inr`) | `verified: list[Decision]`, `dropped: list[Decision]` | `lines: list[Line]`, `rejected: list[Decision]` | none |
| `write_invoice_lines` | none | `lines: list[Line]` | `files: list[str]` | outbox only |
| `recovery_report` | none | `lines: list[Line]`, `rejected: list[Decision]` | `summary: str`, `by_client: list[dict]`, `by_clause: list[dict]` | none |

Notes on the wiring:

- `usecase.yaml` cannot concatenate two lists, so a block that needs two sets takes both (`verify_evidence` takes `settled` and `resolved`, `route_by_limits` takes `verified` and `dropped`) and merges them inside.
- `build_graph` returns a `GraphFile`. The runner loads `ctx.graph` only from a file in the data folder, so the agent block builds `Graph` from the `graph` input itself (`from contract.graph import Graph`, allowed because `contract/` is not a block). Check this in A4.
- `price_event` puts an event in `unclear` when zero or more than one clause matches, a note's service or client is missing, or a fault statement is ambiguous. It sets `unclear_why`.
- `route_by_limits` sets `auto_added` only if `charge <= auto_add_limit_inr` (read from `meta.json`), `clause_count == 1`, `reason == "billable"`, `decided_by != "fallback"` and the evidence was verified. Everything else billable is `analyst`.
- `results:` in `usecase.yaml` maps `lines: $route.lines`.

## 6. Example objects

A clause, an event, a decision and the resulting line (values are made up):

```json
{"client_id": "C03", "clause_ref": "§4.2", "service_code": "restack", "unit": "per_pallet",
 "rate": 140.0, "free_allowance": null, "allowance_unit": null, "minimum_charge": 500.0,
 "business_hours_only": false, "exclusions": ["damage caused by the warehouse"],
 "effective_from": null, "replaces": null,
 "text": "§4.2 Restacking of palletised loads is charged at INR 140 per pallet, minimum INR 500.",
 "source_file": "contracts/C03.md"}
```

```json
{"event_ref": "note:N0412", "source_refs": ["note:N0412", "task:T088812"], "kind": "note",
 "client_id": "C03", "warehouse_id": "W1", "start_ts": "2026-11-18T10:42:00+05:30",
 "service_code": "restack", "pallet_id": "P4471", "pallets": 3, "flags": ["same_as_task"],
 "evidence": [{"source": "supervisor_notes", "id": "N0412", "quote": "restacked 3 pallets for acme, crushed on arrival"}]}
```

```json
{"event_ref": "note:N0412", "source_refs": ["note:N0412", "task:T088812"], "client_id": "C03",
 "billable": true, "reason": "billable", "service_code": "restack", "clause_ref": "§4.2",
 "clause_count": 1, "quantity": 3, "charge": 500.0,
 "calculation": "3 pallets x 140.00 = 420.00; minimum 500.00 applies -> 500.00",
 "decided_by": "rules",
 "evidence": [{"source": "contracts/C03.md", "id": "§4.2", "quote": "minimum INR 500"},
              {"source": "supervisor_notes", "id": "N0412", "quote": "restacked 3 pallets"}]}
```

```json
{"event_ref": "note:N0412", "client_id": "C03", "service_code": "restack", "clause_ref": "§4.2",
 "charge": 500.0, "route": "auto_added",
 "evidence": [{"source": "contracts/C03.md", "id": "§4.2", "quote": "minimum INR 500"},
              {"source": "supervisor_notes", "id": "N0412", "quote": "restacked 3 pallets"}]}
```

## 7. How results map to the answer key

| Our `Line` field | Key `events` field | How it is compared |
|---|---|---|
| `event_ref` | `source_refs` (contains it) | pairing: a line pairs with the key event whose `source_refs` contain its `event_ref`; a second line for the same event is double billing |
| `service_code` | `service_code` | exact match |
| `clause_ref` | `clause_ref` | exact match, written as `§n.m` |
| `charge` | `expected_charge` | within 1% |
| `client_id` | `client_id` | exact match |
| (a line exists) | `billable` | a line for a key event with `billable: false` is a non-billable line |

`research/eval.py` uses `ID_FIELDS = {"lines": ["event_ref"]}` but pairs by `source_refs` like the judges.

## 8. Open items that need `data/SCHEMA.md`

These change field values, not names. Fill them in when the schema is agreed with the other team.

| Item | Affects |
|---|---|
| `task_code` → `service_code` map and routine codes | `clean.task_log.service_code`, `find_log_events` |
| Pallet, trailer, client id formats | `Event.pallet_id`, `trailer_id`, `client_id`, note parsing |
| How an excluded client or an excluded service is written in a contract | `ClauseRule.exclusions`, and whether the key's empty `clause_ref` means "no clause" or "exclusion clause" |
| Dated rate-change wording | `ClauseRule.effective_from`, `replaces` |
| Business hours across midnight and holidays; offset format | `business_hours_clock`, `minutes_business` |
| Rounding and tie-break (mentor signs) | `price_event` |

## 9. Changing this file

1. Open a pull request that changes this file and every block that uses the changed model, together.
2. Bump the version at the top.
3. Every owner of an affected block approves.
4. Run `make check` and the end-to-end test (G4) before merging.

Suggested check (add with A4): a test that reads the code block in section 3, builds the models, and validates each block's `input_model` and `output_model` field names and types against them.
