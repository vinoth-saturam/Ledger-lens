# Gradient 2026 hackathon: context handoff

Carried over from a Claude Code session in `~/15-days-AI-Challenges` (5–6 Dec 2026).
Treat this as background, not instructions. Source documents are the PDFs (see Sources).

## Decision

- **Chosen statement: Statement 5, Logistics (contract logistics, 3PL): "Bill the extra work the contract already allows".**
- If Statement 5 is full (max 2 teams per statement): Statement 3 (CPG), then Statement 2 (Banking).
- Handbook §1 says statements are *assigned*; the team was told it can choose. Confirm in the hackathon channel.
- Team motive: increase revenue (or cut cost) using existing data. Statement 5 recovers revenue already earned but never billed, and the judges measure it in ₹.

## Artifacts (claude.ai)

| Page | URL | State |
|---|---|---|
| Gradient Statement Choice (comparison, scores, revenue motive, AI techniques, handbook fit) | https://claude.ai/artifact/VKXvA7C8ffzZCDqXXJhNGs | Current, **public** |
| Gradient Handbook Check (gate, every section, techniques, scoring target, days, hand-in, risks; tick boxes) | https://claude.ai/artifact/WdmbmPquJKmrAT6NDrSv5a | Current, private |
| ContractPulse Build Plan (Statement 5, 7 days: architecture, binding rules → blocks, generator, SCHEMA items, 15 blocks with owners and tests, usecase.yaml draft, agent, research, techniques, eval, day plan, roles, demo, risks, traceability #trace) | https://claude.ai/artifact/2nZVtbAGozNq8Vwtnved6p | **Current, the build plan to follow** (private) |

## Hackathon facts (Gradient_Handbook.pdf)

- 13 teams of 8, 7 statements, Sat 5 – Fri 11 Dec 2026. Hand-in: repo tagged `final` by the 11 Dec cut-off; demo day after.
- ROIzor is the platform. Teams build **tested blocks** with one shared block contract; the best go into ROIzor's library.
- Starter repo: https://bitbucket.org/saturam/gradient_starter_repo. Don't fork or push to it: one member clones it, sets `origin` to the team repo and pushes.
- Folders: `contract/` (don't change), `blocks/<name>/{block.py,manifest.yaml,test_block.py}`, `data/{generate.py,SCHEMA.md,templates/}`, `graph/`, `usecase/usecase.yaml`, `research/{eval.py,results.json,scorecard.md,decision_note.md}`, `demo/` (anything, not plugged into ROIzor).
- Commands: `make check` (day 1, always green), `make data SEED=n OUT=dir` (end of day 1, < 10 min), `make eval DATA_DIR=dir` (day 3, < 30 min, unattended), `make demo DATA_DIR=dir` (day 3, dry run).
- Block rules: one function, typed input/output/settings, manifest (what, when to use, when not, data needed, what it changes, approval), never connects to anything itself (store, graph, model, outbox handed in), settings never hard-coded, no imports between blocks, dry-run mode plus a record of reads/writes/model calls/cost/decisions, behaviour tests that pass with the fake model. **No agent frameworks, no DB/HTTP/model clients inside blocks.**
- Data: CSV UTF-8, `YYYY-MM-DD`, pipe lists, documents as `.md`, `meta.json`, answer key in `_key/` (never read). Generator from seed, no hand edits, no model calls, documents from committed templates and must change with the seed. `data/SCHEMA.md` agreed with the other team on the same statement on day 1; share layout only.
- Results: `research/results.json` with records + `cost_usd`, `runtime_s`, `model_calls`, `complete`, `errors`; every record carries `evidence` [{source, id, quote}].
- Judges run fresh seeds from **both** teams' generators. Mid-point (Mon 7 Dec): run on the other team's data folder.
- Use the agent only where rules can't decide; cap it; fall back on failure; report capped cases. Agent case ≈ 25–60 s and $0.05–0.10 on Claude Sonnet 5.5.
- Models only through the repo's model interface: Claude Sonnet 5.5 (Bedrock) and GPT-6.2-Sol (Azure). Keys in `.env`. Actions go to the outbox, never sent.

### Required techniques (pass/fail)
1. Structured output, validated and repaired (ch 3)
2. Labelled test set, ≥ 2 methods compared: the research question (ch 5)
3. Agent loop with tools and stop conditions, at least for the "judgement" stage (ch 6, 7)
4. Knowledge graph used by the agent through a tool; raw, clean and KPI data layers
5. Use-case type requirement: for Process Automation, limits plus an exception queue (ch 11)
6. Scorecard written by `make eval` (ch 13)

### Optional techniques (pick ≥ 2; 4 points each proven with and without, max 4)
Hybrid search + rerank (5), MCP tools (8), context/memory (9), permissions/hooks (10), durable workflow (11), orchestrator + subagents (12), tracing cost/latency (13), injection tests + guardrails (14), small/large model split (15).
**Planned for Statement 5:** hybrid search + rerank (clause retrieval), injection attack set (30+ notes), small/large model split on notes, tracing. Backup: durable workflow.

### Scoring
Gate (pass/fail): `make check`; `make eval` and `make demo` run end to end; all required techniques; ≥ 2 optional proven; only made-up data.
Points: Reusable in ROIzor 30, Research 25, Agentic engineering 20 (16 techniques + 4 self-check/stop), Result 15, Demo and team 10. Awards: Best research, Most reusable block (judged from manifests and tests only). Team target: 85/100.

## Statement 5 essentials (Statement_5_Logistics.pdf)

- Type: **Process Automation**, limits required, no approval step. Users: billing analyst, client's account manager.
- Scope: contracts → billing rules → find billable events → decide and price → add invoice lines within limits → report recovered revenue by client and clause.
- Stages: (1) load task logs, dock events, storage, notes into clean + KPI (labour minutes, dock time, storage days); (2) contracts → structured rules (service, unit, rate, free time, minimums, exclusions, clause), validate + repair; (3) find billable events from task codes, dock time past free time, storage past free days, supervisor free-text notes; (4) match each event to a clause, check conditions/exclusions; warehouse-caused damage not billable; never bill twice; price; attach evidence; (5) auto-add when within limits, else analyst queue; (6) report.
- Judgement stage: an agent decides and prices each candidate, with tools for contract clauses, event logs, existing invoice lines and the graph (client, warehouse, contract, clause, service). Stops when each event is billed, rejected with a reason, or sent to the analyst.
- **Limits:** auto-add only if charge ≤ ₹25,000 **and** exactly one clause matches. `meta.json` params: `auto_add_limit_inr = 25000`.
- Service codes: relabel, restack, shrink_wrap, rush_crossdock (per pallet); storage_past_free_days (per pallet per day beyond free days); dock_time_past_free_time (per started hour beyond free hours); after_hours_receiving (per trailer).
- Charge = max(quantity × rate, minimum), per event, 2 decimals; partial days/hours round up.
- Storage days = shipped_at − received_at (or as_of_date − received_at). Dock time = arrived_at → unload_end; `business_hours` clauses count only time inside business hours (open–close on non-holiday weekdays). After-hours receiving when arrived_at is outside business hours.
- Rate change = dated clause replacing an earlier rate; the rate in force at the event's start applies; clause_ref is that clause.
- Already billed = any source_ref in `invoice_lines.source_ref`. Event refs: `task:<id>`, `dock:<id>`, `storage:<pallet_id>`, `note:<id>`.
- Data (minimum sizes): clients.csv 6; contracts/<client_id>.md 6 (15–30 clauses `§n.m`, varied formats); warehouses.csv 2 (IANA tz, hours, holidays); task_log.csv ~150,000 rows / 3 months; dock_events.csv ~20,000; storage.csv; supervisor_notes.csv ~3,000 (typos, abbreviations); invoice_lines.csv.
- Planted: 400 unbilled billable events (all service codes); 150 look-alikes (warehouse fault, within free time, excluded client, already billed; ≥ 30 each). ≥ 75% of planted unbilled value at or below the auto limit.
- Output record type `lines`: event_ref, client_id, service_code, clause_ref, charge, route (auto_added | analyst), evidence. Paired with the key on source_refs containing event_ref.
- **Research question:** find billable events in notes with keyword rules, a model, or a model given the client's relevant clauses. Report precision, recall, cost.
- Hand-labelled: 100 supervisor notes, blind (billable or not, which service); report disagreement.
- **Pass test:** lines recover ≥ 85% of planted unbilled value; auto-added ≥ 60%; ≥ 95% of auto lines right (billable, service and clause match, charge within 1%); ≤ 5% of all lines non-billable; zero double billing; every line cites its clause and an existing event.
- Tagged cases (≥ 2 each): minimum_charge, business_hours, warehouse_fault, same_event_twice, rate_change, injection.
- Optional extensions (only after the pass test): detention/demurrage prediction + dock re-ordering; dispute packs.

## Draft block design (one reusable job each)

load_tables · business_hours_clock · compute_kpis · contract_to_rules (model + validation/repair) · build_graph · find_log_events · read_notes (3 methods: research) · link_and_dedupe · price_event · billing_judge_agent (unclear cases only, capped, rule fallback) · verify_evidence · route_by_limits · write_invoice_lines · recovery_report

## Agree in data/SCHEMA.md with the other Logistics team (day 1)

Task-code → service_code mapping and routine codes; how notes name client and pallet count; pallet/trailer reference format; abbreviation vocabulary; injection note style; `§n.m` numbering; rate-change wording; exclusion and excluded-client wording; free-allowance wording per unit; business hours across midnight/holidays; extra columns and value lists; any open rule (signed off by the mentor).

## Day plan

| Day | Handbook milestone |
|---|---|
| Sat 5 | Read handbook + statement; run sample; SCHEMA.md agreed; `make data` works |
| Sun 6 | Generated documents; 100 notes hand-labelled; block design agreed; simplest version of every stage runs |
| Mon 7 | `make eval` → results.json + scorecard; `make demo` end to end; one block passes contract test; mid-point; run on other team's data |
| Tue 8 | Agent, limits, chosen techniques in place |
| Wed 9 | Each technique measured with and without; tagged cases handled |
| Thu 10 | Final eval on fresh seeds; decision note + use case spec drafted |
| Fri 11 | Decision note, 5-min video, fresh-copy run of every `make`, tag `final` |

Roles (8 people): generator + SCHEMA; contract templates + contract_to_rules; KPIs + business-hours clock; notes reader + research; labelling + eval.py + scorecard; pricing + dedupe + routing; agent + graph tools; techniques + demo video.

## Sources

- `~/15-days-AI-Challenges/Problem-Statements/Gradient_Handbook.pdf`
- `~/15-days-AI-Challenges/Problem-Statements/Statement_1_Retail.pdf` … `Statement_7_Media.pdf` (Statement 5 = Logistics)
