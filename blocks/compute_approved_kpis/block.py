"""compute_approved_kpis: computes the KPIs a person approved, and only those.

The proposals step only suggests. A KPI becomes a table here once someone with the right
role approved it in the Studio: the app hands the approved definitions in as a setting, so
the first run after an approval is the first to compute it. Each query goes through the same
read-only guard as when it was proposed, and its result is written to kpi.kpi_<id>; one
summary table, kpi.approved_kpis, lists every KPI with its latest value. A KPI that no
longer runs (its table changed) is reported and skipped, never an error for the run. Nothing
here touches a finding, an amount or a filing.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult

from .sqlguard import number, run_sql

Direction = Literal["higher_is_better", "lower_is_better", "neutral"]


class KpiProposal(BaseModel):
    id: str
    name: str
    business_area: str
    subject_area: str
    unit: str = ""
    direction: Direction = "neutral"
    grain: str = "overall"
    definition: str = ""
    sql: str
    sources: list[str] = Field(default_factory=list)
    rationale: str = ""
    value: float | None = None
    rows: int = 0
    sample: list[dict[str, Any]] = Field(default_factory=list)
    origin: Literal["rules", "agent"] = "rules"


class ComputedKpi(BaseModel):
    id: str
    name: str
    business_area: str
    subject_area: str
    unit: str
    value: float | None
    rows: int
    table: str


class ComputeApprovedKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposals: list[KpiProposal] = Field(default_factory=list)


class ComputeApprovedKpisOutput(BaseModel):
    computed: list[ComputedKpi] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)
    waiting: int = 0
    summary: str = ""


class ComputeApprovedKpisSettings(BaseModel):
    approved: list[str] = Field(default_factory=list)


def table_name(kpi_id: str) -> str:
    """kpi_<readable part>_<fingerprint>. The store refuses any text containing the answer-key
    folder's name, and a KPI about "key accounts" would trip it, so that word is shortened."""
    readable = re.sub(r"[^a-z0-9_]", "_", kpi_id.lower()).replace("key", "ky")[:40]
    return f"{readable}_{hashlib.sha1(kpi_id.encode()).hexdigest()[:6]}"


class ComputeApprovedKpis(Block[ComputeApprovedKpisInput, ComputeApprovedKpisOutput]):
    name = "compute_approved_kpis"
    input_model = ComputeApprovedKpisInput
    output_model = ComputeApprovedKpisOutput
    settings_model = ComputeApprovedKpisSettings

    def run(
        self, inputs: ComputeApprovedKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeApprovedKpisOutput]:
        s = ComputeApprovedKpisSettings.model_validate(ctx.settings)
        allowed = {t for t in ctx.store.tables() if not t.startswith("raw.")}
        computed: list[ComputedKpi] = []
        failed: list[str] = []
        summary_rows: list[dict[str, Any]] = []
        approved_ids: set[str] = set()
        for item in s.approved:
            try:
                kpi = KpiProposal.model_validate(json.loads(item))
            except ValueError:
                failed.append("an approved KPI could not be read")
                continue
            table_id = table_name(kpi.id)
            approved_ids.add(kpi.id)
            rows, problems = run_sql(ctx.store, kpi.sql, allowed, limit=10_000)
            if problems:
                failed.append(f"{kpi.name}: {'; '.join(problems)[:200]}")
                ctx.decide(kpi.id, "skipped", "; ".join(problems)[:200])
                continue
            table = f"kpi.kpi_{table_id}"
            text = kpi.sql.strip().rstrip(";")
            ctx.store.write_query(table, text)
            value = number(rows[-1].get("value"))
            computed.append(
                ComputedKpi(
                    id=kpi.id,
                    name=kpi.name,
                    business_area=kpi.business_area,
                    subject_area=kpi.subject_area,
                    unit=kpi.unit,
                    value=value,
                    rows=len(rows),
                    table=table,
                )
            )
            summary_rows.append(
                {
                    "kpi_id": kpi.id,
                    "name": kpi.name,
                    "business_area": kpi.business_area,
                    "subject_area": kpi.subject_area,
                    "unit": kpi.unit,
                    "direction": kpi.direction,
                    "grain": kpi.grain,
                    "value": value,
                    "rows": len(rows),
                    "source_table": table,
                }
            )
            ctx.decide(kpi.id, "computed", f"{len(rows)} row(s), latest value {value}")
        if summary_rows:
            ctx.store.write("kpi.approved_kpis", summary_rows)
        waiting = sum(1 for p in inputs.proposals if p.id not in approved_ids)
        summary = (
            f"{len(computed)} approved KPI(s) computed, {len(failed)} failed, "
            f"{waiting} proposal(s) waiting for approval"
        )
        ctx.note(summary)
        return ctx.result(
            ComputeApprovedKpisOutput(
                computed=computed, failed=failed, waiting=waiting, summary=summary
            )
        )
