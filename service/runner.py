"""Run the use case for the app and save what it did.

The same blocks in every mode:
  step  a dry run that stops after one step, to look at what that step does.
  test  a dry run, exactly what `make demo` does. Nothing is written and no case or
        dispute is created.
  live  packs go to the local outbox, held cases become work items and filings enter the
        ledger. The ledger is handed back to the next live run as `dispute_history.csv`,
        the optional production input the filing block reads, so nothing is filed twice.

One run at a time, on a background thread.
"""

from __future__ import annotations

import csv
import datetime as dt
import logging
import re
import shutil
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from contract.store import Store, StoreError
from service import audit, canvas_flow, catalog, insights, lineage, notify, readiness
from service import studio_state as studio
from service.cases import add_event, outbox_dir
from service.config import ROOT, Config
from service.db import SessionFactory
from service.graphstore import GraphStore
from service.models import (
    OPEN_CASE_STATUSES,
    Case,
    Dataset,
    Dispute,
    Run,
    RunCompliance,
    RunFinding,
    RunSalesLift,
    RunStep,
    RunStoreCompliance,
    UseCase,
    utcnow,
)
from service.studio import OPTIONAL_STEPS, RECOMMEND
from service.warehouse import Warehouse
from usecase.model_guard import redact
from usecase.run import RunResult, run_tokens, run_usecase

logger = logging.getLogger("shelfguard.runner")
_STEP_LINE = re.compile(r"^\[(\d+)/(\d+)\] (\S+)\s+\S+\s+(\S+)")
HISTORY_FILE = "dispute_history.csv"
MAX_DECISIONS = 200
SAMPLE_ITEMS = 3
SAMPLE_INNER = 50  # lists inside a shown record, so a record is not seen cut short
SAMPLE_TEXT = 300
# The run's KPI tables the reports show; the in-memory store is discarded after the run.
KPI_TABLES: tuple[
    tuple[str, type[RunCompliance | RunStoreCompliance | RunSalesLift]], ...
] = (
    ("kpi.agreement_month_compliance", RunCompliance),
    ("kpi.store_month_compliance", RunStoreCompliance),
    ("kpi.promo_sales_lift", RunSalesLift),
)


def studio_graph(config: Config, spec: dict[str, Any]) -> Any:
    from service import studio as studio_module

    return studio_module.canvas_of(config, spec)


def _insight_steps() -> list[dict[str, Any]]:
    found = yaml.safe_load((ROOT / "usecase" / "insights.yaml").read_text("utf-8"))
    return list(found.get("steps", []))


def unsafe(run: Run) -> str:
    """Why a dry run does not allow filing for real, or "" when it does."""
    if run.status != "ok":
        return "the dry run did not finish"
    if run.summary.get("valid_auto_filed") != 0:
        return "the dry run would file a valid deduction"
    if run.summary.get("auto_filed_without_citation") != 0:
        return "the dry run would file without citing the agreement"
    return ""


def money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


class Runner:
    def __init__(
        self,
        config: Config,
        sessions: SessionFactory,
        warehouse: Warehouse | None = None,
        graphs: GraphStore | None = None,
    ) -> None:
        self.config = config
        self.sessions = sessions
        self.warehouse = warehouse or Warehouse("")
        self.graphs = graphs or GraphStore("", "", "")
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="run")

    def submit(self, run_id: int, force_agent: bool = False) -> None:
        """force_agent: ask the KPI agent again even if nothing changed (a person asked)."""
        if self.config.background_runs:
            self._pool.submit(self.execute, run_id, force_agent)
        else:
            self.execute(run_id, force_agent)

    def submit_gated(self, check_id: int, live_id: int) -> None:
        """A dry run first; the live run goes ahead only if that one is safe."""
        if self.config.background_runs:
            self._pool.submit(self._gated, check_id, live_id)
        else:
            self._gated(check_id, live_id)

    def _gated(self, check_id: int, live_id: int) -> None:
        self.execute(check_id)
        with self.sessions.begin() as db:
            check, live = db.get(Run, check_id), db.get(Run, live_id)
            if check is None or live is None:
                return
            problem = unsafe(check)
            if problem:
                live.status = "failed"
                live.finished_at = utcnow()
                live.errors = [f"not run: {problem}"]
                app = readiness.app_config(db)
                use_case = (
                    db.get(UseCase, live.use_case_id) if live.use_case_id else None
                )
                if use_case is None:  # a run started outside the Studio
                    app.live_enabled = False
                else:
                    studio.refused(use_case, f"Live run stopped: {problem}")
                    studio.sync_live(db, app)
                self._tell(db, live)
                return
        self.execute(live_id)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def recover(self) -> None:
        """Runs left over from a stopped service will never finish; say so."""
        with self.sessions.begin() as db:
            for run in db.scalars(
                select(Run).where(Run.status.in_(("queued", "running")))
            ):
                run.status = "failed"
                run.finished_at = utcnow()
                run.errors = [*run.errors, "the service stopped during this run"]

    def _tell_cards(
        self, db: Session, run: Run, outputs: dict[str, Any], outbox: Path
    ) -> None:
        """Emails that Email notify cards wrote during the run are sent like any other."""
        try:
            with db.begin_nested():
                notify.send_cards(db, self.config, run, outputs, outbox)
        except Exception:
            logger.error("card notification failed\n%s", traceback.format_exc())

    def _tell(self, db: Session, run: Run) -> None:
        """A notification that cannot be written never fails the run."""
        try:
            with db.begin_nested():
                notify.after_run(db, self.config, run)
        except Exception:
            logger.error("notification failed\n%s", traceback.format_exc())

    def execute(self, run_id: int, force_agent: bool = False) -> None:
        work = self.config.runs_root / "app" / str(run_id)
        try:
            self._execute(run_id, work, force_agent)
        except Exception as exc:  # the run is marked failed, the service goes on
            logger.error("run %s failed\n%s", run_id, traceback.format_exc())
            with self.sessions.begin() as db:
                run = db.get(Run, run_id)
                if run is not None:
                    run.status = "failed"
                    run.finished_at = utcnow()
                    run.errors = [*run.errors, f"{type(exc).__name__}: {exc}"]
                    self._tell(db, run)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _execute(self, run_id: int, work: Path, force_agent: bool = False) -> None:
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            if run is None:
                return
            dataset = db.get(Dataset, run.dataset_id)
            assert dataset is not None
            live = run.mode == "live"
            source = catalog.dataset_dir(self.config, dataset)
            dataset_name = dataset.name
            use_case = db.get(UseCase, run.use_case_id) if run.use_case_id else None
            overrides = dict(use_case.settings) if use_case else catalog.overrides(db)
            spec = yaml.safe_load(self.config.usecase_path.read_text("utf-8"))
            # The insight steps (semantic layer, KPI proposals, approved KPIs) follow the evaluated
            # pipeline in the app; make eval and make demo never run them.
            original = [s["id"] for s in spec["steps"]]
            if use_case is not None:
                spec["steps"] = [*spec["steps"], *_insight_steps()]
            canvas = studio_graph(self.config, use_case.spec) if use_case else None
            partial = False
            flow_note = ""
            if canvas:
                # What is drawn is what runs: the cards, and when each connection fires
                every = set(original)
                # The recovery forecast and the promotion ROI are Subject Areas of their own: a canvas
                # without them still runs the whole pipeline, with its findings
                required = every - set(OPTIONAL_STEPS)
                if use_case is not None and run.until_step == RECOMMEND:
                    # Asked for on its own, the advice still needs the figures its report shows
                    mine = insights.advice_areas(
                        db, insights.canvas_scope(use_case.spec)
                    )
                    canvas = lineage.feed(
                        self.config,
                        canvas,
                        RECOMMEND,
                        {t for a in mine for t in a["tables"]},
                    )
                spec["steps"] = canvas_flow.flow_steps(
                    spec["steps"], canvas, run.until_step or None
                )
                ids = [s["id"] for s in spec["steps"]]
                core = [i for i in ids if i in every]
                # A flow without every pipeline step (a subject area's starter flow) runs,
                # but its steps give no findings to file, so there are no results to write
                partial = bool(required - set(core)) and not run.until_step
                if partial or (
                    not run.until_step
                    and [i for i in core if i in required]
                    != [i for i in original if i in required]
                ):
                    flow_note = (
                        f"Flow: your canvas ({len(core)} steps), not the evaluated "
                        f"pipeline ({len(original)} steps). The scorecard's numbers "
                        "describe the evaluated pipeline."
                    )
                if run.until_step or partial:
                    spec.pop("results", None)
                    overrides = {k: v for k, v in overrides.items() if k in ids}
            elif run.until_step:
                ids = [s["id"] for s in spec["steps"]]
                spec["steps"] = spec["steps"][: ids.index(run.until_step) + 1]
                spec.pop("results", None)
                overrides = {
                    k: v for k, v in overrides.items() if k in ids[: len(spec["steps"])]
                }
            run_until = run.until_step
            run.status = "running"
            run.started_at = utcnow()
            run.steps_total = len(spec["steps"])
            run.current_step = spec["steps"][0]["id"]
            run.settings_used = overrides
            # What the app fills in for the insight steps: areas, saved model draft, decisions
            scope = insights.canvas_scope(use_case.spec if use_case else None)
            drawn_in = {
                d["step"]
                for x in spec["steps"]
                if canvas and x["id"] == RECOMMEND
                for d in x.get("after", [])
            }
            filled = insights.run_settings(
                db,
                dataset,
                # A person asked again, for the step the run goes up to
                force_agent=force_agent and run.until_step != RECOMMEND,
                force_recommend=force_agent and run.until_step == RECOMMEND,
                scope=scope,
                use_case_id=run.use_case_id,
                linked={
                    t
                    for t, by in lineage.built_by(self.config).items()
                    if by in drawn_in
                },
            )
            step_now = {x["id"] for x in spec["steps"]}
            overrides = {
                **overrides,
                **{
                    k: {**overrides.get(k, {}), **v}
                    for k, v in filled.items()
                    if k in step_now
                },
            }
            history = _history(db, dataset.id) if live else []
            outbox_path = Path(spec["outbox"])
            if live:
                outbox_path = outbox_dir(self.config, dataset)
                spec["outbox"] = str(outbox_path)

        work.mkdir(parents=True, exist_ok=True)
        usecase_path = work / "usecase.yaml"
        usecase_path.write_text(yaml.safe_dump(spec, sort_keys=False), "utf-8")
        data_dir = _stage(source, work / "data", history) if history else source
        lines: list[str] = [flow_note] if flow_note else []
        step_ids = [s["id"] for s in spec["steps"]]

        ended: dict[str, str] = {}
        with self.sessions.begin() as db:
            started = db.get(Run, run_id)
            if started is not None:
                # What this run will take, so the screens show every step waiting from the start
                started.progress = {
                    **(started.progress or {}),
                    "plan": step_ids,
                    "status": {},
                }

        def log(line: str) -> None:
            lines.append(line)
            match = _STEP_LINE.match(line)
            if match:
                done = int(match.group(1))
                ended[match.group(3)] = match.group(4)
                with self.sessions.begin() as db:
                    current = db.get(Run, run_id)
                    if current is not None:
                        current.steps_done = done
                        current.current_step = (
                            step_ids[done] if done < len(step_ids) else ""
                        )
                        current.progress = {
                            **(current.progress or {}),
                            "plan": step_ids,
                            "status": dict(ended),
                        }

        tables: dict[str, list[dict[str, Any]]] = {}
        held: list[Store] = []

        def keep(store: Store) -> None:
            held.append(store)  # the store lives as long as this list does
            if not run_until:  # a step run is only for looking at one step
                tables.update(read_kpis(store))

        result = run_usecase(
            usecase_path,
            data_dir=data_dir,
            dry_run=not live,
            # The use case has no approval step. If one ever appears, refuse it.
            approve="ask",
            ask=lambda _: "n",
            overrides=overrides,
            runs_dir=self.config.runs_root,
            log=log,
            on_store=keep,
        )
        # The warehouse and the knowledge graph keep what this run built. A run that stopped
        # after one step has only some of the tables, so only a run that reached the
        # insight steps (or all of the pipeline) is kept. Neither can fail the run.
        if held and (not run_until or run_until in insights.INSIGHT_IDS):
            lines.extend(
                self._keep_outside(
                    held[0],
                    dataset_name,
                    run_id,
                    result,
                    partial=bool(run_until) or partial,
                )
            )
        with self.sessions.begin() as db:
            run = db.get(Run, run_id)
            assert run is not None
            dataset = db.get(Dataset, run.dataset_id)
            assert dataset is not None
            ingest(db, self.config, run, dataset, source, result, partial=partial)
            save_kpis(db, run.id, tables)
            made = insights.persist(db, run, dataset, result.outputs, scope)
            if made["semantic"] or made["proposed"] or made["computed"]:
                lines.append(
                    f"Insights: semantic layer {'saved' if made['semantic'] else 'not built'}, "
                    f"{made['proposed']} new KPI suggestion(s), {made['computed']} approved "
                    f"KPI(s) computed, {made['advised']} recommendation(s)"
                )
            lines.extend(self._keep_graph_meta(db, dataset))
            run.log = redact("\n".join(lines).replace(str(work), "<run folder>"))
            db.flush()
            self._tell(db, run)
            self._tell_cards(db, run, result.outputs, outbox_path)
            audit.record(
                db,
                run.requested_by,
                f"run.{run.status}",
                "run",
                run.id,
                mode=run.mode,
                dataset=dataset.name,
            )

    def _keep_outside(
        self,
        store: Store,
        dataset: str,
        run_id: int,
        result: RunResult,
        partial: bool = False,
    ) -> list[str]:
        """Copy the run's tables to the warehouse and its graph to Neo4j. Returns log lines."""
        lines: list[str] = []
        semantic: Any = result.outputs.get("semantic")
        graph: Any = result.outputs.get("graph")
        if self.warehouse.configured:
            try:
                sem = semantic.semantic.model_dump(mode="json") if semantic else None
                lines.append(
                    self.warehouse.sync(
                        dataset, store, run_id=run_id, semantic=sem, partial=partial
                    ).line()
                )
            except Exception as exc:
                logger.error("warehouse sync failed\n%s", traceback.format_exc())
                lines.append(
                    f"Warehouse: not updated ({type(exc).__name__}: {str(exc)[:200]})"
                )
        else:
            lines.append("Warehouse: not connected, so this run's tables were not kept")
        if self.graphs.configured and graph is not None:
            try:
                counts = self.graphs.sync_instance(
                    warehouse_slug(dataset), run_id, graph.graph.model_dump(mode="json")
                )
                lines.append(
                    f"Neo4j: knowledge graph of {counts['nodes']} nodes and "
                    f"{counts['edges']} relationships written"
                )
            except Exception as exc:
                logger.error("graph sync failed\n%s", traceback.format_exc())
                lines.append(
                    f"Neo4j: not updated ({type(exc).__name__}: {str(exc)[:200]})"
                )
        elif not self.graphs.configured:
            lines.append("Neo4j: not connected, so the knowledge graph was not kept")
        return lines

    def _keep_graph_meta(self, db: Session, dataset: Dataset) -> list[str]:
        """The areas and the KPIs, as they are in the database now, into Neo4j."""
        if not self.graphs.configured:
            return []
        try:
            self.graphs.sync_areas(insights.graph_areas(db))
            self.graphs.sync_kpis(
                warehouse_slug(dataset.name), insights.graph_kpis(db, dataset)
            )
        except Exception as exc:
            logger.error("graph areas sync failed\n%s", traceback.format_exc())
            return [f"Neo4j: areas and KPIs not updated ({type(exc).__name__})"]
        return []


def warehouse_slug(dataset: str) -> str:
    from service.warehouse import slug

    return slug(dataset)


def read_kpis(store: Store) -> dict[str, list[dict[str, Any]]]:
    """The KPI tables a run built. One that was never built is left out."""
    out: dict[str, list[dict[str, Any]]] = {}
    built = set(store.tables())
    for name, _ in KPI_TABLES:
        if name not in built:  # this canvas does not build it: not an error
            logger.info("run built no %s", name)
            continue
        try:
            out[name] = store.query(f"SELECT * FROM {name}")  # fixed names above
        except StoreError:
            logger.info("run built no %s", name)
        except Exception:  # a missing report table never fails a run
            logger.warning("could not read %s\n%s", name, traceback.format_exc())
    return out


def save_kpis(
    db: Session, run_id: int, tables: dict[str, list[dict[str, Any]]]
) -> None:
    for name, model in KPI_TABLES:
        columns = {c.name for c in model.__table__.columns} - {"id", "run_id"}
        rows = [
            {
                "run_id": run_id,
                **{k: v for k, v in row.items() if k in columns},
                **(
                    {"note_quote": row["note_quote"] or ""}
                    if "note_quote" in row
                    else {}
                ),
            }
            for row in tables.get(name, [])
        ]
        if rows:
            db.execute(insert(model), rows)


def _history(db: Session, dataset_id: int) -> list[tuple[str, str]]:
    """What is already settled: filed disputes and deductions a person accepted."""
    rows = {
        case.deduction_id: "written_off"
        for case in db.scalars(
            select(Case).where(Case.dataset_id == dataset_id, Case.status == "accepted")
        )
    }
    for case, dispute in db.execute(
        select(Case, Dispute)
        .join(Dispute, Dispute.case_id == Case.id)
        .where(Case.dataset_id == dataset_id, Case.status == "dispute_filed")
    ):
        rows[case.deduction_id] = dispute.status
    return sorted(rows.items())


def _stage(source: Path, target: Path, history: list[tuple[str, str]]) -> Path:
    """The dataset plus dispute_history.csv, without ever touching _key/."""
    target.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        if entry.name.startswith((".", "_")) or entry.name == HISTORY_FILE:
            continue
        (target / entry.name).symlink_to(entry.resolve())
    with (target / HISTORY_FILE).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["deduction_id", "status"])
        writer.writerows(history)
    return target


def _forecast_rows(outputs: dict[str, BaseModel]) -> list[dict[str, Any]]:
    """The forecast of each held case, with the retailer, month and evidence the report shows. It is
    read from the step's own output, so a run of a smaller flow keeps it too."""
    forecasts = _dump(outputs.get("forecast")).get("forecasts", [])
    records = {
        r["deduction_id"]: r for r in _dump(outputs.get("cap")).get("records", [])
    }
    return [
        {
            **f,
            "retailer_id": records.get(f["deduction_id"], {}).get("retailer_id", ""),
            "month": records.get(f["deduction_id"], {}).get("month", ""),
            "evidence": records.get(f["deduction_id"], {}).get("evidence", []),
        }
        for f in forecasts
    ]


def _opportunity_rows(outputs: dict[str, BaseModel]) -> dict[str, Any]:
    """What the revenue opportunities steps found, read from their own outputs, so the report
    never depends on findings a smaller flow does not keep. A step that did not run is left out."""
    found: dict[str, Any] = {}
    if "score" in outputs:
        scored = _dump(outputs["score"])
        found["scores"] = {
            "rates": scored.get("rates", []),
            "outcomes_used": scored.get("outcomes_used", 0),
            "learned": scored.get("learned", False),
            "calibration": scored.get("calibration"),
            "expected_total": scored.get("expected_total", 0.0),
        }
    if "opportunities" in outputs:
        ranked = _dump(outputs["opportunities"])
        found["ranked"] = ranked.get("opportunities", [])
        found["headline"] = ranked.get("headline", "")
        found["headline_by"] = ranked.get("headline_by", "template")
        found["totals"] = ranked.get("totals", {})
        found["themes"] = ranked.get("themes", [])
        found["portfolio"] = ranked.get("portfolio", {})
    return found


def _dump(output: BaseModel | None) -> dict[str, Any]:
    return {} if output is None else output.model_dump(mode="json")


def _cut(value: Any, depth: int = 0) -> Any:
    """The first few records of each of a step's outputs, each shown whole. Whatever is
    left out says how much, so a preview is never mistaken for the data."""
    keep = SAMPLE_ITEMS if depth == 1 else SAMPLE_INNER
    if isinstance(value, list):
        shown = [_cut(v, depth + 1) for v in value[:keep]]
        if len(value) > keep:
            shown.append(f"... {len(value) - keep} more not shown")
        return shown
    if isinstance(value, dict):
        out = {k: _cut(value[k], depth + 1) for k in list(value)[:keep]}
        if len(value) > keep:
            out["..."] = f"{len(value) - keep} more not shown"
        return out
    if isinstance(value, str) and len(value) > SAMPLE_TEXT:
        return value[:SAMPLE_TEXT] + "..."
    return value


def sample_output(output: BaseModel | None) -> dict[str, Any] | None:
    if output is None:
        return None
    data = output.model_dump(mode="json")
    counts = {k: len(v) for k, v in data.items() if isinstance(v, list | dict)}
    return {"counts": counts, "sample": _cut(data)}


def ingest(
    db: Session,
    config: Config,
    run: Run,
    dataset: Dataset,
    source: Path,
    result: RunResult,
    *,
    partial: bool = False,
) -> None:
    record = result.record
    run.record_id = record.run_id
    run.model = record.model
    run.model_calls = record.total_model_calls
    run.cost_usd = Decimal(str(record.total_cost_usd))
    run.input_tokens, run.output_tokens = run_tokens(record)
    pricing = result.pricing
    run.price_in_per_mtok = Decimal(str(pricing.get("price_in_per_mtok", 0)))
    run.price_out_per_mtok = Decimal(str(pricing.get("price_out_per_mtok", 0)))
    run.price_is_placeholder = bool(pricing.get("placeholder", False))
    run.finished_at = utcnow()
    run.steps_done = sum(1 for s in record.steps if s.status == "ok")
    run.current_step = ""
    for position, step in enumerate(record.steps, start=1):
        block = step.record
        db.add(
            RunStep(
                run_id=run.id,
                position=position,
                step_id=step.step_id,
                block=step.block or "",
                status=step.status,
                seconds=step.seconds,
                model_calls=len(block.model_calls) if block else 0,
                cost_usd=Decimal(str(block.cost_usd if block else 0)),
                input_tokens=sum(c.input_tokens for c in block.model_calls)
                if block
                else 0,
                output_tokens=sum(c.output_tokens for c in block.model_calls)
                if block
                else 0,
                reads=[e.model_dump(mode="json") for e in block.reads] if block else [],
                writes=[e.model_dump(mode="json") for e in block.writes][:100]
                if block
                else [],
                notes=block.notes if block else [],
                decisions=[
                    d.model_dump(mode="json") for d in block.decisions[:MAX_DECISIONS]
                ]
                if block
                else [],
                decision_count=len(block.decisions) if block else 0,
                error=step.error or "",
                output=sample_output(result.outputs.get(step.step_id)),
            )
        )

    results = result.results
    errors = list(results.errors) if results else []
    if record.error and record.error not in errors:
        errors.append(record.error)
    run.errors = errors
    run.complete = record.status == "ok" and (
        bool(results and results.complete) or bool(run.until_step) or partial
    )
    run.runtime_s = (
        results.runtime_s if results else round(sum(s.seconds for s in record.steps), 3)
    )
    run.status = "ok" if run.complete else "failed"

    outputs = result.outputs
    run.agreements = _dump(outputs.get("agreements")).get("agreements", [])
    run.forecast = _forecast_rows(outputs)
    run.roi = _dump(outputs.get("roi")).get("estimates", [])
    run.reorder = _dump(outputs.get("reorder")).get("proposals", [])
    run.pass_through = _dump(outputs.get("passthrough")).get("estimates", [])
    run.opportunities = _opportunity_rows(outputs)
    records = (
        [r.model_dump(mode="json") for r in results.records.get("deductions", [])]
        if results
        else []
    )
    deductions: dict[str, dict[str, str]] = {}
    if records:
        with (source / "deductions.csv").open(encoding="utf-8", newline="") as handle:
            deductions = {r["deduction_id"]: r for r in csv.DictReader(handle)}
    findings: dict[str, RunFinding] = {}
    for item in records:
        raw = deductions.get(item["deduction_id"], {})
        finding = RunFinding(
            run_id=run.id,
            deduction_id=item["deduction_id"],
            retailer_id=item["retailer_id"],
            invoice_id=raw.get("invoice_id", ""),
            month=item["month"],
            deducted_on=dt.date.fromisoformat(item["date"]),
            amount_deducted=money(raw.get("amount")),
            stores_cited=raw.get("stores_cited", ""),
            reference_text=raw.get("reference_text", ""),
            agreement_ids=item["agreement_ids"],
            finding=item["finding"],
            reason=item["reason"],
            disputable_amount=money(item["disputable_amount"]),
            route=item["route"],
            exception=item.get("exception") or "",
            decided_by=item.get("decided_by", "rules"),
            deciding_file=item.get("deciding_file") or "",
            calculation=item.get("calculation") or "",
            evidence=item["evidence"],
        )
        db.add(finding)
        findings[finding.deduction_id] = finding
    db.flush()

    filed = _dump(outputs.get("file")).get("filed", [])
    run.summary = summarise(list(findings.values()), outputs, len(filed), run.mode)
    if run.mode != "live":
        return
    # Packs already written are recorded even if a later step failed.
    packs = {f["deduction_id"]: f for f in filed}
    if findings:
        _apply_to_cases(db, config, run, dataset, findings, packs)


def _apply_to_cases(
    db: Session,
    config: Config,
    run: Run,
    dataset: Dataset,
    findings: dict[str, RunFinding],
    packs: dict[str, dict[str, Any]],
) -> None:
    cases = {
        c.deduction_id: c
        for c in db.scalars(select(Case).where(Case.dataset_id == dataset.id))
    }
    folder = outbox_dir(config, dataset)
    for deduction_id, finding in findings.items():
        case = cases.get(deduction_id)
        pack = packs.get(deduction_id)
        if case is None:
            if finding.route == "none" or (finding.route == "auto_filed" and not pack):
                continue
            case = Case(
                dataset_id=dataset.id,
                deduction_id=deduction_id,
                status="open",
                **_latest(finding),
            )
            db.add(case)
            db.flush()
            add_event(db, case, "opened", run_id=run.id, note=_why(finding))
        elif case.status not in (*OPEN_CASE_STATUSES, "resolved"):
            continue  # a person or an earlier filing settled it; leave it alone
        else:
            before = (case.finding, case.exception, case.disputable_amount)
            for key, value in _latest(finding).items():
                setattr(case, key, value)
            after = (case.finding, case.exception, case.disputable_amount)
            if before != after:
                add_event(
                    db,
                    case,
                    "finding_changed",
                    run_id=run.id,
                    from_status=case.status,
                    note=_why(finding),
                )
        previous = case.status
        if finding.route == "auto_filed" and pack:
            case.status = "dispute_filed"
            path = folder / pack["pack_file"]
            db.add(
                Dispute(
                    case_id=case.id,
                    run_id=run.id,
                    amount=money(pack["amount"]),
                    pack_file=pack["pack_file"],
                    pack_text=path.read_text("utf-8") if path.is_file() else "",
                    idempotency_key=pack["idempotency_key"],
                )
            )
            add_event(
                db,
                case,
                "filed_automatically",
                run_id=run.id,
                from_status=previous,
                note="within the filing limit",
            )
        elif finding.route == "none" and case.status in OPEN_CASE_STATUSES:
            case.status = "resolved"
            add_event(
                db,
                case,
                "resolved_by_run",
                run_id=run.id,
                from_status=previous,
                note="this run found nothing to dispute",
            )
        elif finding.route == "analyst" and case.status == "resolved":
            case.status = "open"
            add_event(
                db, case, "opened", run_id=run.id, from_status=previous,
                note=_why(finding),
            )  # fmt: skip


def _latest(finding: RunFinding) -> dict[str, Any]:
    return {
        "retailer_id": finding.retailer_id,
        "month": finding.month,
        "finding_id": finding.id,
        "finding": finding.finding,
        "reason": finding.reason,
        "exception": finding.exception,
        "amount_deducted": finding.amount_deducted,
        "disputable_amount": finding.disputable_amount,
    }


def _why(finding: RunFinding) -> str:
    text = f"{finding.finding}"
    if finding.reason:
        text += f" ({finding.reason})"
    return f"{text}; held: {finding.exception}" if finding.exception else text


def _group(findings: list[RunFinding], key: str) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    amounts: dict[str, Decimal] = {}
    deducted: dict[str, Decimal] = {}
    for item in findings:
        name = str(getattr(item, key))
        counts[name] += 1
        amounts[name] = amounts.get(name, Decimal(0)) + item.disputable_amount
        deducted[name] = deducted.get(name, Decimal(0)) + item.amount_deducted
    return [
        {
            "key": name,
            "count": count,
            "disputable": float(amounts[name]),
            "deducted": float(deducted[name]),
        }
        for name, count in counts.most_common()
    ]


def summarise(
    findings: list[RunFinding],
    outputs: dict[str, BaseModel],
    filed: int,
    mode: str,
) -> dict[str, Any]:
    """The figures the Report screen shows, computed once when the run is saved."""
    agent = _dump(outputs.get("agent"))
    graph = _dump(outputs.get("graph"))
    autos = [f for f in findings if f.route == "auto_filed"]
    uncited = [
        f.deduction_id
        for f in autos
        if not set(f.agreement_ids)
        <= {e["id"].split("_amend_")[0] for e in f.evidence
            if e["source"] == "agreements"}
    ]  # fmt: skip
    return {
        "deductions": len(findings),
        "deducted": float(sum((f.amount_deducted for f in findings), Decimal(0))),
        "disputable": float(sum((f.disputable_amount for f in findings), Decimal(0))),
        "by_route": _group(findings, "route"),
        "by_finding": _group(findings, "finding"),
        "by_reason": _group([f for f in findings if f.reason], "reason"),
        "by_exception": _group([f for f in findings if f.exception], "exception"),
        "by_retailer": _group(findings, "retailer_id"),
        "by_month": sorted(_group(findings, "month"), key=lambda g: g["key"]),
        "packs_written": filed if mode == "live" else 0,
        "packs_planned": filed,
        "valid_auto_filed": sum(1 for f in autos if f.finding == "valid"),
        "auto_filed_without_citation": len(uncited),
        "agent": {
            key: agent.get(key, 0)
            for key in ("unclear", "asked", "capped", "fallbacks", "blocked_calls")
        },
        "graph": {
            "nodes": graph.get("nodes", 0),
            "edges": graph.get("edges", 0),
        },
    }
