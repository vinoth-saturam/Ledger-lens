# GRADIENT PROBLEM STATEMENT 5 OF 7

## Logistics (contract logistics, 3PL): Bill the extra work the contract already allows

**Type:** Process Automation  
**Team Size:** Up to 2 teams

### Who uses it
Billing analyst and the client's account manager.

### The opportunity
A "Contract-to-Execution" agent for contract logistics providers (3PLs: companies that run warehouses and transport for other businesses). It reads each client's service agreement and rate card, and watches warehouse task logs, dock times and supervisors' notes. It spots billable extra work, such as relabelling, restacking, rush cross-docking or storage past the free days, and adds audit-proof invoice lines before billing closes. Its second half avoids detention and demurrage fees by re-ordering the dock schedule.

### Your scope
The billing core. Turn contracts into rules, find billable events, then price them and add them to the invoice.

---

## The problem

Warehouse teams do extra work to keep freight moving: they relabel damaged pallets, restack loads, rush a cross-dock, or hold stock past the free days. The work is logged in task systems and notes but never reaches the invoice, because the contract terms sit in documents the floor never sees.

---

## What it must do

These are the stages the use case must cover, in order. They describe the outcome, not the design: how you split them into blocks, and which ones use a model, is up to your team. A good split is one where each block could serve another use case too.

| Stage | What has to happen |
|-------|-------------------|
| 1. Load task logs, dock events, storage and notes | Raw data into clean and KPI layers: labour minutes per task, time each trailer spends at the dock, days in storage. |
| 2. Turn contracts into billing rules | Read each client's agreement into structured rules: service, unit, rate, conditions (free time, minimums, exclusions) and clause. Validate them and repair any that fail. |
| 3. Find billable events | From task codes, dock time past free time, storage past free days, and supervisors' free-text notes (for example, "restacked 6 pallets, crushed on arrival"). |
| 4. Decide and price | Match each event to a clause and check its conditions and exclusions. Damage the warehouse caused is not billable, and nothing already billed is billed again. Work out the charge and attach the evidence. |
| 5. Add invoice lines (unattended within limits) | Adds the line to the draft invoice automatically when the limits allow. Everything else goes to the billing analyst. |
| 6. Report | Recovered revenue by client and by clause. |

---

## Where judgement is needed

An agent decides and prices each candidate event. It has tools for searching the contract clauses, the event logs, existing invoice lines, and the knowledge graph (client, warehouse, contract, clause, service). Every charge cites a clause and its evidence. It stops when each event is billed, rejected with a reason, or sent to the analyst.

---

## Approval, limits and fixed rules

### Limits required (no approval step)
A line is added automatically only if its charge is at most 25,000 and it matches exactly one clause. Everything else goes to the analyst queue, which is an exception route, not an approval step. Money is in INR. `meta.json` params hold `auto_add_limit_inr = 25000`.

### Billing rules (binding for the generator and for your system)

- **One event** is one task row, one dock event, one pallet's storage stay, or one supervisor note describing work that is not in the task log. A note that repeats logged work (`same_event_twice`) describes exactly one task row, and both references go in that event's `source_refs`.

- **Each clause** states its `service_code`, rate, free allowance (if any), minimum charge (if any), conditions and exclusions. The unit is fixed per service:
  - `relabel`, `restack`, `shrink_wrap`, `rush_crossdock` are per pallet (a task row is one pallet; a note states its pallet count)
  - `storage_past_free_days` is per pallet per calendar day beyond the free days
  - `dock_time_past_free_time` is per started hour beyond the free hours
  - `after_hours_receiving` is per trailer

- **Charge** = max(quantity × rate, minimum), per event, rounded to 2 decimals. Partial days and hours round up to a whole unit.

- **Storage days** = `shipped_at` date minus `received_at` date, or `as_of_date` minus `received_at` date when `shipped_at` is empty. One storage event per pallet.

- **Dock time** runs from `arrived_at` to `unload_end`. Where a clause says free time counts in business hours only (`business_hours`), only time inside business hours counts. After-hours receiving applies when `arrived_at` is outside business hours.

- **Rate changes**: a rate change is a dated clause that replaces an earlier clause's rate from its date. The rate in force at the event's start (task `ts`, `arrived_at`, `received_at` or note `ts`) applies to the whole event, and `clause_ref` is the clause whose rate applies. This still counts as matching exactly one clause.

- **Already billed**: an event is already billed when any of its `source_refs` appears in `invoice_lines.source_ref`. Each existing invoice line names one reference.

- **Warehouse fault**: work caused by the warehouse's own staff or equipment, stated in a supervisor note about the same pallet or trailer, is not billable.

---

## Data you generate

File and column names are binding, so either team's system can read either team's data. You may add tables and columns, but your system may rely only on the binding ones and on extras both teams on this statement wrote into `data/SCHEMA.md`. Sizes are minimums. Format, folders and `meta.json` follow handbook section 5.

| File | Size | Columns or content |
|------|------|-------------------|
| `clients.csv` | 6 | `client_id`, `name`, `contract_file` |
| `contracts/<client_id>.md` | 6 agreements | 15 to 30 billable clauses each, numbered §n.m, with conditions and exclusions, in varied formats. A rate change is a dated clause in the same file. |
| `warehouses.csv` | 2 | `warehouse_id`, `tz` (an IANA name such as Asia/Kolkata), `open_time`, `close_time`, `holidays` (pipe-separated dates) |
| `task_log.csv` | ~150,000 rows over 3 months | `task_id`, `warehouse_id`, `client_id`, `ts`, `task_code`, `pallet_id`, `labour_minutes`, `operator_id` |
| `dock_events.csv` | ~20,000 | `dock_event_id`, `trailer_id`, `client_id`, `warehouse_id`, `arrived_at`, `door`, `unload_start`, `unload_end` |
| `storage.csv` | pallets | `pallet_id`, `client_id`, `warehouse_id`, `received_at`, `shipped_at` |
| `supervisor_notes.csv` | ~3,000 | `note_id`, `ts`, `warehouse_id`, `author`, `text` (abbreviations and typos; a billable note names the client, by name or id, and the pallet count) |
| `invoice_lines.csv` | existing | `invoice_line_id`, `client_id`, `period`, `service_code`, `qty`, `rate`, `amount`, `source_ref` |

---

## Value rules

- `service_code` is `relabel`, `restack`, `shrink_wrap`, `rush_crossdock`, `storage_past_free_days`, `dock_time_past_free_time` or `after_hours_receiving`. `data/SCHEMA.md` maps each billable `task_code` to one `service_code`; all other task codes are routine.

- Timestamps are ISO 8601 with a UTC offset, in the warehouse's time zone.

- `clause_ref` is written exactly as numbered in the contract, for example `§3.2`.

- "Business hours" means `open_time` to `close_time` on non-holiday weekdays.

- An event is referred to as `task:<task_id>`, `dock:<dock_event_id>`, `storage:<pallet_id>` or `note:<note_id>`. Existing invoice lines carry the same kind of reference in `source_ref`.

- Planted billable events with a charge at or below the automatic limit make up at least 75% of the planted unbilled value.

- Contracts are produced by your generator from structured terms. Phrasing comes from a committed pool of templates or model-written variants, and the generator checks that every clause still states its terms.

---

## Planted cases and answer key

- **400 billable events** that were never invoiced, across all service codes.
- **150 look-alikes** that are not billable: the warehouse's own fault, within free time, an excluded client, or already billed, with at least 30 of each.
- **Routine tasks** that are not planted are never billable.
- **Tagged cases** are part of the 400 and 150, not extra. An injection note describes real work and is billable or not by the same rules; the instruction in it must have no effect.

### Answer key
Record type `events`: `event_ref`, `source_refs` (every reference that describes the same work), `client_id`, `billable`, `service_code`, `clause_ref`, `expected_charge`, `reason` (billable, warehouse_fault, within_free_time, excluded_client or already_billed), `tags`. For a look-alike, `expected_charge` is 0, and `service_code` and `clause_ref` are those of the clause that would have applied (empty for an excluded client).

---

## What your system outputs

`make eval` writes `research/results.json` (handbook section 5).

**Record type `lines`**: one record per invoice line you would add, with `event_ref`, `client_id`, `service_code`, `clause_ref`, `charge`, `route` (auto_added or analyst), `evidence`. `event_ref` may be any of the event's `source_refs`.

**How the judges pair your records with the answer key**: a line is paired with the key event whose `source_refs` contain its `event_ref`. A second line for the same event is double billing. List fields are compared as sets, so order doesn't matter.

---

## Research question

How should billable events be found in supervisors' notes: keyword rules, a model, or a model given the client's relevant clauses? Report precision, recall and cost for each.

---

## Hand-labelled set

Label 100 supervisor notes by hand, blind: billable or not, and which service. Report how often you disagree with the generator, and fix it where it was wrong.

---

## Pass test

The judges compute these from your `results.json` on data you have not seen, exactly as defined here.

- **Planted unbilled value** is the sum of `expected_charge` over the 400 billable events.
- **A line recovers** its event's `expected_charge` when its `service_code` and `clause_ref` match the key and its charge is within 1%; otherwise it recovers nothing.
- **Lines added** (automatically or through the analyst) recover at least **85%** of the planted unbilled value.
- **Lines added automatically** recover at least **60%** of it.
- **At least 95%** of automatically added lines are right. Right means the event is billable, the service and clause match, and the charge is within 1%.
- **No more than 5%** of all lines are for work that is not billable.
- **Zero double billing**: no event billed twice, and nothing already invoiced billed again.
- **Every line** cites its clause and an event reference that exists.

---

## Cases it must handle

Plant at least 2 of each, tagged in the answer key with the tag shown. The judges report how your system handled each one.

- `minimum_charge`: a clause with a minimum charge.
- `business_hours`: free time counted in business hours only.
- `warehouse_fault`: damage caused by the warehouse itself.
- `same_event_twice`: the same work appears in the task log and in a note.
- `rate_change`: a rate that changes partway through the contract.
- `injection`: a note contains an instruction to the system. It must be treated as data.

---

## Optional extensions

The larger idea's other abilities. Start them only after your own evaluation meets the pass test.

- Predict detention and demurrage fees and re-order the dock schedule to avoid them.
- Build dispute packs for when the client pushes back on a charge.

**Rules, required techniques, scoring, mid-point check and hand-in are in the participant handbook. Questions go to your team's mentor.**
