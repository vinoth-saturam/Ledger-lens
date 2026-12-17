# ShelfGuard on ROIzor: architecture alignment

How our Statement 3 use case lines up with the platform that runs ROIzor use cases, so that our blocks plug in through one adapter instead of a rewrite (handbook §3).

Source read: `/home/ubuntu/saturam-agent-framework` (Saturam's EnterpriseGPT, built on the `egpt` framework, an Agno fork). That repo has no module named ROIzor: `roizor` appears only in the layout checker's list of client company names. Its use-case engine (`platform/egpt_app`) is what this document maps to. Where a detail differs from the starter contract, the handbook and the starter contract win for the hackathon, and this document says how the two meet.

---

## 1. How the platform runs a use case

| Piece | Where in the platform | What it does |
|---|---|---|
| Use case shapes | `egpt_app/contracts/use_case.py` | Four shapes by side effect: Inform, Alert, Recommend, **Act**. Each shape has a fixed list of slots the spec must fill |
| Templates | same file, `UseCaseTemplate` | A sequence within a shape. `document_to_record` is the Act sequence for documents: receive, screen, extract, resolve, guard, build, cap, write |
| Compiler | `egpt_app/orchestration/compiler.py` | Turns a spec into a workflow by walking the stage table. **No model is consulted.** Refuses a write that has no hard limits, per-run cap or rollback point |
| Stage kinds | `StageKind` in the compiler | `executor` (deterministic), `branch` (deterministic, decides what continues), `model` (one model step), `gate` (a person decides) |
| Executors | `egpt_app/executors/*.py` | `async def <verb>_<object>(step_input: StepInput) -> StepOutput`. Resolved by function name in one flat registry; a duplicate name silently runs the wrong step (`contracts/EXECUTOR_REGISTRY.md`) |
| Rule | `EXECUTOR_REGISTRY.md` | "An executor must not call a model." Anything that permits or blocks is an executor |
| Skills | `egpt_app/skills/SKILL_TEMPLATE.md` | The prompt of one model step, in 8 sections: header (identifier, version, model tier, writes, output schema, owner), identity, inputs, phases, rules, output, worked example, refusal and uncertainty |
| Model tiers | `TIER_FOR_ROLE` | extraction → frontier, proposal → frontier, explanation → small |
| Write guards | `egpt_app/executors/act.py` | `apply_hard_limits`, `apply_per_run_cap`, `write_to_target`, `record_rollback_point`. Guards **hold** a failing record as an exception and the run goes on |
| Resolve | `executors/documents.py::resolve_entities` | Scored matching in a fixed order of attempts; below threshold is an exception with the closest candidate, never a guess |
| Provenance | `executors/provenance.py::record_provenance` | Reads, writes, model tier and run id for every run |
| Data layers | platform nouns | landing → raw → clean → gold. Our raw / clean / KPI map to raw / clean / gold |
| Industry content | `verticals/<industry>/` | Ontology, KPI catalogue, domain wording. Never imported by the platform; read through config |
| Layer rules | `.agents/repository-layers.md` | Configuration over code; no company names in shared code; made-up data only |

## 2. Starter contract → platform

| Starter repo (what we build) | Platform (what the adapter maps it to) |
|---|---|
| `Block.run(inputs, ctx)` with typed input, output, settings | An executor `def <block_name>(step_input) -> StepOutput`; settings become spec slots |
| `manifest.yaml` (`use_when`, `not_for`, `data_needed`, `writes`, `needs_approval`, `use_case_types`) | What the use-case builder reads to choose a step; `use_case_types: [process_automation]` = Act shape |
| `ctx.model.complete(schema=...)` inside a block | A `model` stage with a skill prompt and an output schema |
| `contract.agent.Agent` inside a block | An agent step (the Act shape's "Propose" stage), with a skill prompt |
| `ctx.store` raw / clean / KPI tables | raw / clean / gold |
| `ctx.outbox` | `write_to_target` (our target is the outbox; nothing is sent) |
| `ctx.graph` / `GraphFile` | The ontology and graph the platform reads from the vertical |
| Run record (reads, writes, model calls, cost, decisions) | `record_provenance` |
| `type: approval` step | `gate` stage. We use none: Process Automation is an exception route |
| `usecase/usecase.yaml` chain | A spec of shape `act`, its slots filled (section 4) |

## 3. Stage map: our blocks in the platform's Act order

| Platform stage (kind) | Our block | Our kind | Platform executor it lines up with |
|---|---|---|---|
| Receive (executor) | `load_tables` | executor | `receive_messages` (rows instead of messages) |
| Screen (branch) | `parse_agreement_terms` | branch | `screen_documents` |
| Extract (model, extraction) | `extract_agreement_terms` | model | model step, role `extraction` |
| (build terms) | `consolidate_amendments` | executor | none: ours |
| (knowledge) | `build_graph`, `classify_rep_notes`, `compute_compliance_kpis` | executor | gold / KPI build; the graph from the vertical |
| Resolve (branch) | `match_deductions` | branch | `resolve_entities` (same rule: below threshold → exception with closest candidates) |
| Extract (model) for unclear references | `read_deduction_references` | model | model step, role `extraction` |
| Check | `apply_finding_rules` | branch | none: ours (domain rules) |
| Propose (model, proposal) | `review_unclear_cases` | agent | model step, role `proposal`: proposes, limits decide |
| Apply hard limits (branch, guards write) | `verify_evidence`, `route_by_limits` | branch | `apply_hard_limits` |
| Apply per-run cap (branch, guards write) | `cap_filings_per_run` | branch | `apply_per_run_cap` |
| Build record + Write (executor) | `file_disputes` | executor | `build_record` + `write_to_target` |
| Record rollback point (guards write) | `record_dispute_rollback` | executor | `record_rollback_point` |
| (ledger) | `record_dispute_outcomes` | executor | none: ours |
| Record provenance | the contract's run record | n/a | `record_provenance` |
| Notify | analyst queue file in `file_disputes` | n/a | `deliver_in_app` / `send_email` |

The platform's compiler refuses an Act write without limits, a per-run cap and a rollback point. That is why `cap_filings_per_run` and `record_dispute_rollback` exist even though Statement 3 does not ask for them. The cap is **off in `make eval`**, because it would lower the "auto-filed" pass-test line; it is a production setting.

## 4. The use case as a platform spec

Shape `act`. The closest template is `document_to_record`; ours reads rows and documents together, so the adapter would register it as a new template with the same write-side slots.

| Slot | ShelfGuard value |
|---|---|
| master data | agreements (effective terms), stores, retailers, products |
| extraction template | agreement terms schema; deduction reference schema |
| match thresholds | fuzzy accept and reject scores (settings of `match_deductions`) |
| guardrails | finding is invalid or partial; `disputable_amount ≤ params.auto_file_limit_inr`; evidence check passed; valid never filed |
| per-run cap | number of automatic filings per run (off in eval) |
| write target | outbox: one evidence pack per dispute |
| rollback | withdraw the dispute (one row per filing) |
| recipient | deductions analyst (exception queue); key account manager (summary) |
| schedule | each new deductions file (monthly close) |

## 5. Rules we adopt from the platform

| Platform rule | How we follow it |
|---|---|
| `<verb>_<object>` names, globally unique | All 30 block names checked against the platform's executors: none exists. `track_outcomes` **does** exist there (`executors/recommend.py`), so ours is `record_dispute_outcomes` |
| An executor never calls a model | Every model call is in its own `model` or `agent` block: `extract_agreement_terms`, `read_deduction_references`, `review_unclear_cases`. Four more (with `recommend_actions_agent`, app only, added after hand-in) call the model for app-only or headline text (`build_semantic_layer`, `propose_kpis`, `rank_revenue_opportunities`) and change no finding; the other 24 blocks have no model |
| Anything that permits or blocks is deterministic | Rules, evidence check, limit, cap: all code. The agent only proposes corrected inputs |
| Below threshold is an exception, never a guess | `match_deductions` returns `unclear` with the closest candidates |
| Guards hold, the run goes on | Every failing case becomes an exception with a closed reason; the other cases continue |
| Closed exception classes | `NO_AGREEMENT`, `INSUFFICIENT_EVIDENCE`, `MATCH_UNCLEAR`, `TERMS_NEEDS_REVIEW`, `AGENT_CAP`, `AGENT_UNDECIDED`, `MODEL_ERROR`, `EVIDENCE_CHECK_FAILED`, `OVER_LIMIT`, `PER_RUN_CAP` |
| Skill prompts in 8 sections, with tier and output schema | `prompt.md` in each model/agent block |
| Model tiers by role | Recorded in each `prompt.md` header for the platform. The starter runner gives every step one model, so there is no split here |
| Configuration over code | Limit from `meta.json`; thresholds, caps, phrase lists, tiers as settings |
| Industry words stay out of shared mechanisms | Generic block names where the job is generic (`load_tables`, `build_graph`, `verify_evidence`, `route_by_limits`, `cap_filings_per_run`); CPG words only where the job is CPG |
| Made-up data only | The generator only; no real retailers or brands |

## 6. Code files

Required by the starter contract for every block: `block.py`, `manifest.yaml`, `test_block.py`. Extra files are block-local helpers (allowed: "a block's folder may hold its own helper modules").

```text
blocks/
  load_tables/                block.py  manifest.yaml  test_block.py
  parse_agreement_terms/      block.py  manifest.yaml  test_block.py  patterns.py
  extract_agreement_terms/    block.py  manifest.yaml  test_block.py  prompt.md  schema.py
  consolidate_amendments/     block.py  manifest.yaml  test_block.py
  build_graph/                block.py  manifest.yaml  test_block.py
  classify_rep_notes/         block.py  manifest.yaml  test_block.py
  compute_compliance_kpis/    block.py  manifest.yaml  test_block.py
  match_deductions/           block.py  manifest.yaml  test_block.py  normalise.py
  read_deduction_references/  block.py  manifest.yaml  test_block.py  prompt.md  schema.py
  apply_finding_rules/        block.py  manifest.yaml  test_block.py  rules.py
  review_unclear_cases/       block.py  manifest.yaml  test_block.py  prompt.md  tools.py  hooks.py  guardrails.py
  verify_evidence/            block.py  manifest.yaml  test_block.py
  route_by_limits/            block.py  manifest.yaml  test_block.py
  cap_filings_per_run/        block.py  manifest.yaml  test_block.py
  file_disputes/              block.py  manifest.yaml  test_block.py  pack_template.md
  record_dispute_rollback/    block.py  manifest.yaml  test_block.py
  record_dispute_outcomes/    block.py  manifest.yaml  test_block.py
graph/        ontology.yaml (retailer, store, cluster, product, agreement and their relations, and the KPI definitions: report_kpis, run_kpis, area_kpis)
usecase/      usecase.yaml (the chain, settings, results: mapping)
data/         generate.py  SCHEMA.md  gen/  templates/
research/     eval.py  scorecard.md  decision_note.md  testset/  attacks/  experiments/
demo/         command-line demo notes
docs/         BUILD_PLAN.md  INTERFACES.md  ROIZOR_ALIGNMENT.md
```

## 7. Changes made to the plan because of this check

| Change | Why |
|---|---|
| `track_outcomes` renamed `record_dispute_outcomes` | Name already used by a platform executor; the flat registry would run the wrong step |
| `extract_agreement_terms` split into `parse_agreement_terms` (branch) + `extract_agreement_terms` (model) | An executor never calls a model; mirrors Screen → Extract |
| `match_deductions` split into `match_deductions` (branch) + `read_deduction_references` (model) | Same rule; mirrors Resolve; the research methods become settings of the two blocks |
| `classify_rep_notes` is rules only; unclear notes go to the agent | No model in a deterministic block |
| Added `cap_filings_per_run` and `record_dispute_rollback` | The platform's Act shape requires a per-run cap and a rollback point before any write |
| Order changed to receive → extract → resolve → check → propose → limits → cap → write → rollback → ledger → provenance | The platform's Act stage order |
| Closed exception reasons; skill-shaped `prompt.md`; tier per role | Platform rules for exceptions and model steps |
