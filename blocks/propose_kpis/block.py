"""propose_kpis: KPIs worth tracking for each business and subject area, ready to approve.

Rules first: every measure of the semantic layer, and every breakdown that fits a time or
category column, becomes a candidate KPI with a plain definition and a query. An agent then
reads the area's problem, picks the candidates that help solve it, and adds KPIs the rules
could not think of. The agent has tools to look at the tables and to try a query, and it
stops when it has its answer or runs out of steps. Code re-runs every query itself: a KPI is
proposed only if its query passes the guard and returns numbers. Nothing here is approved: the
people who own the area approve a proposal in the Studio, and only an approved KPI is computed
by the next steps. A proposal never changes a finding, an amount or a filing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.agent import Agent, Tool
from contract.block import Block, BlockContext, BlockResult

from .sqlguard import number, run_sql

Direction = Literal["higher_is_better", "lower_is_better", "neutral"]
LAYERS = ("clean", "kpi")
TIME_COLUMNS = ("month", "week")
BREAKDOWNS = ("region", "mechanic", "category", "retailer_id", "brand", "cluster")


class Column(BaseModel):
    name: str
    type: str
    role: Literal["key", "dimension", "measure", "time", "flag", "text"]
    description: str = ""
    samples: list[str] = Field(default_factory=list)


class Entity(BaseModel):
    name: str
    table: str
    layer: Literal["clean", "kpi"]
    description: str = ""
    primary_key: str = ""
    row_count: int = 0
    columns: list[Column] = Field(default_factory=list)


class Relationship(BaseModel):
    from_entity: str
    from_column: str
    to_entity: str
    to_column: str
    kind: Literal["many_to_one"] = "many_to_one"


class Measure(BaseModel):
    name: str
    entity: str
    expression: str
    unit: str = ""
    description: str = ""
    source: Literal["rules", "model"] = "rules"


class AreaCoverage(BaseModel):
    business_area: str
    subject_area: str
    entities: list[str] = Field(default_factory=list)
    missing_tables: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class SemanticModel(BaseModel):
    entities: list[Entity] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    measures: list[Measure] = Field(default_factory=list)
    coverage: list[AreaCoverage] = Field(default_factory=list)
    glossary: dict[str, str] = Field(default_factory=dict)
    source: Literal["rules", "model"] = "rules"
    problems: list[str] = Field(default_factory=list)
    schema_hash: str = ""


class AreaScope(BaseModel):
    business_area: str
    subject_area: str
    description: str = ""
    problem: str = ""
    tables: list[str] = Field(default_factory=list)
    user: str = ""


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


class ProposeKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semantic: SemanticModel


class ProposeKpisOutput(BaseModel):
    proposals: list[KpiProposal] = Field(default_factory=list)
    agent_areas: int = 0
    dropped: int = 0
    summary: str = ""


class ProposeKpisSettings(BaseModel):
    use_model: bool = True
    areas: list[str] = Field(default_factory=list)
    existing: list[str] = Field(default_factory=list)
    max_per_area: int = 8
    max_agent_areas: int = 6
    max_steps: int = 12
    skip_agent_for: str = ""
    force_agent: bool = False


# What the agent answers with.
class NewKpi(BaseModel):
    name: str
    unit: str = ""
    direction: Direction = "neutral"
    grain: str = "overall"
    definition: str
    sql: str
    rationale: str = ""


class KpiChoice(BaseModel):
    keep: list[str] = Field(default_factory=list)
    new: list[NewKpi] = Field(default_factory=list)


# Names and meanings for the figures this use case knows. Anything else gets a generic name.
KNOWN: dict[tuple[str, str, str], tuple[str, str, Direction, str, str]] = {
    ("clean.deductions", "amount", "sum"): (
        "Deducted amount",
        "INR",
        "neutral",
        "Total the retailers deducted from invoices for promotions.",
        "value",
    ),
    ("clean.deductions", "amount", "avg"): (
        "Average deduction",
        "INR",
        "neutral",
        "Average size of one promotion deduction line.",
        "value",
    ),
    ("clean.visits", "out_of_stock", "rate"): (
        "Out-of-stock visit rate",
        "%",
        "lower_is_better",
        "Share of store visits that found the product out of stock.",
        "value * 100",
    ),
    ("clean.visits", "display_present", "rate"): (
        "Display present rate",
        "%",
        "higher_is_better",
        "Share of store visits where the end-cap display was present.",
        "value * 100",
    ),
    ("clean.visits", "promo_price_seen", "rate"): (
        "Promo price seen rate",
        "%",
        "higher_is_better",
        "Share of store visits where the promotional price was on the shelf.",
        "value * 100",
    ),
    ("kpi.store_month_compliance", "complies", "rate"): (
        "Store compliance rate",
        "%",
        "higher_is_better",
        "Share of store-months that complied: more than half the visits show the agreed mechanic and no more than half are out of stock.",
        "value * 100",
    ),
    ("kpi.promo_sales_lift", "lift_pct", "avg"): (
        "Average promotion sales lift",
        "%",
        "higher_is_better",
        "Average weekly units during a promotion against the weeks before it. Supporting evidence only; it never decides a finding.",
        "value",
    ),
    ("kpi.agreement_month_compliance", "compliance_rate", "avg"): (
        "Average agreement compliance",
        "%",
        "higher_is_better",
        "Complying stores divided by visited stores, averaged over agreement months.",
        "value * 100",
    ),
    ("clean.sales_weekly", "units", "sum"): (
        "Units sold",
        "units",
        "higher_is_better",
        "Units sold in the covered stores across the weeks in the data.",
        "value",
    ),
    ("clean.load_issues", "*", "count"): (
        "Rows rejected at load",
        "rows",
        "lower_is_better",
        "Rows the load step set aside because they could not be read.",
        "value",
    ),
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:48] or "kpi"


def norm_sql(sql: str) -> str:
    return " ".join(sql.lower().replace(";", " ").split())


def area_key(area: AreaScope) -> str:
    return slug(f"{area.business_area}_{area.subject_area}")[:40]


def read_areas(raw: list[str]) -> list[AreaScope]:
    found = []
    for item in raw:
        try:
            found.append(AreaScope.model_validate(json.loads(item)))
        except ValueError:
            continue
    return found


def avoided(raw: list[str]) -> tuple[set[str], set[str]]:
    """Ids and names of KPIs already approved or turned down: they are not proposed again."""
    ids: set[str] = set()
    names: set[str] = set()
    for item in raw:
        try:
            data = json.loads(item)
        except ValueError:
            continue
        ids.add(str(data.get("id", "")))
        names.add(slug(str(data.get("name", ""))))
    return ids, names


def jsonable(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        number_ = number(value)
        out[key] = (
            number_ if number_ is not None else (None if value is None else str(value))
        )
    return out


def measure_of(
    semantic: SemanticModel, entity: Entity, expression: str
) -> tuple[str, str, str] | None:
    """(column, aggregate) read from an expression such as sum("amount")."""
    match = re.match(
        r'^(sum|avg|count)\("?([a-z_0-9]+|\*)"?\)$', expression.strip(), re.I
    )
    if match:
        return entity.table, match.group(2), match.group(1).lower()
    flag = re.search(r'CASE WHEN "([a-z_0-9]+)" THEN 1\.0', expression)
    if flag and expression.startswith("avg("):
        return entity.table, flag.group(1), "rate"
    return None


def candidates(semantic: SemanticModel) -> list[KpiProposal]:
    """Every KPI the rules can propose, curated names first. Area is filled in later."""
    by_name = {e.name: e for e in semantic.entities}
    found: list[tuple[int, KpiProposal]] = []
    for m in semantic.measures:
        entity = by_name.get(m.entity)
        if entity is None or (m.name.endswith("_rows") and entity.layer == "clean"):
            continue
        parsed = measure_of(semantic, entity, m.expression)
        known = KNOWN.get(parsed) if parsed else None
        scale = known[4] if known else "value"
        if known:
            name, unit, direction, definition, _ = known
        else:
            # A name people read: the measure's own name, never a long description
            readable = m.name.replace("_", " ").strip().capitalize()
            name, unit, direction, definition = (
                m.description.rstrip(".")
                if m.source == "rules" and m.description
                else readable,
                m.unit,
                "neutral",
                m.description,
            )
        value_sql = scale.replace("value", f"({m.expression})")
        base = f"SELECT {value_sql} AS value FROM {entity.table}"
        found.append(
            (
                0 if known else 2,
                KpiProposal(
                    id=slug(name),
                    name=name,
                    business_area="",
                    subject_area="",
                    unit=unit,
                    direction=direction,
                    grain="overall",
                    definition=definition,
                    sql=base,
                    sources=[entity.table],
                    rationale="Defined in the semantic layer"
                    + (" and known to this use case." if known else "."),
                ),
            )
        )
        time = next((c.name for c in entity.columns if c.name in TIME_COLUMNS), "")
        split = time or next(
            (c.name for c in entity.columns if c.name in BREAKDOWNS), ""
        )
        if split and entity.row_count:
            found.append(
                (
                    1 if known else 3,
                    KpiProposal(
                        id=slug(f"{name} by {split}"),
                        name=f"{name} by {split}",
                        business_area="",
                        subject_area="",
                        unit=unit,
                        direction=direction,
                        grain=split,
                        definition=f"{definition} Split by {split.replace('_', ' ')}.",
                        sql=(
                            f'SELECT "{split}" AS label, {value_sql} AS value '
                            f'FROM {entity.table} WHERE "{split}" IS NOT NULL '
                            f"GROUP BY 1 ORDER BY 1"
                        ),
                        sources=[entity.table],
                        rationale=f"Shows how {name.lower()} moves by {split}.",
                    ),
                )
            )
    found.sort(key=lambda pair: pair[0])
    return [p for _, p in found]


UNITS = {"percent": "%", "percentage": "%", "pct": "%"}


def plain(name: str) -> str:
    """A name people read: table words ("kpi", "pct") out, one space, first letter up."""
    text = re.sub(r"\bkpi\b\s*", "", name, flags=re.I)
    text = re.sub(r"\bpct\b", "percent", text, flags=re.I)
    text = " ".join(text.replace("_", " ").split())
    return text[:1].upper() + text[1:]


def tidy_unit(unit: str) -> str:
    return UNITS.get(unit.strip().lower(), unit.strip())


def tables_of(sql: str) -> list[str]:
    return sorted(
        {
            m.group(0).lower()
            for m in re.finditer(r"\b(?:clean|kpi)\.[a-z_][a-z0-9_]*\b", sql, re.I)
        }
    )


def verify(
    ctx: BlockContext, proposal: KpiProposal, allowed: set[str]
) -> KpiProposal | None:
    """Run the proposal's query for real and fill in its sample, or drop it."""
    rows, problems = run_sql(ctx.store, proposal.sql, allowed)
    if problems:
        ctx.note(f"dropped {proposal.id}: {'; '.join(problems)[:200]}")
        return None
    last = number(rows[-1].get("value"))
    proposal.unit = tidy_unit(proposal.unit)
    proposal.rows = len(rows)
    proposal.value = last
    proposal.sample = [jsonable(r) for r in rows[:5]]
    proposal.sources = tables_of(proposal.sql) or proposal.sources
    return proposal


def agent_tools(
    ctx: BlockContext, semantic: SemanticModel, area: AreaScope, allowed: set[str]
) -> list[Tool]:
    class Nothing(BaseModel):
        pass

    class Table(BaseModel):
        table: str

    class Sql(BaseModel):
        sql: str

    wanted = set(area.tables)
    tables = {e.table: e for e in semantic.entities}

    def describe(_: Nothing) -> object:
        return [
            {
                "table": e.table,
                "meaning": e.description,
                "rows": e.row_count,
                "columns": [
                    {"name": c.name, "role": c.role, "meaning": c.description}
                    for c in e.columns
                ],
            }
            for e in semantic.entities
            if not wanted or e.table in wanted
        ]

    def sample(args: Table) -> object:
        if args.table not in tables:
            return f"no table {args.table!r}; use one from describe_tables"
        return [
            jsonable(r) for r in ctx.store.query(f"SELECT * FROM {args.table} LIMIT 5")
        ]

    def try_sql(args: Sql) -> object:
        rows, problems = run_sql(ctx.store, args.sql, allowed, limit=8)
        return (
            {"problems": problems}
            if problems
            else {"rows": [jsonable(r) for r in rows]}
        )

    return [
        Tool(
            "describe_tables",
            "The tables for this area with their columns.",
            Nothing,
            describe,
        ),
        Tool("sample_rows", "Five rows of one table.", Table, sample),
        Tool(
            "try_sql",
            "Run a KPI query (one SELECT over clean.* or kpi.* returning a value column "
            "and optionally a label column) and see its first rows or what is wrong.",
            Sql,
            try_sql,
        ),
    ]


def agent_round(
    ctx: BlockContext,
    semantic: SemanticModel,
    area: AreaScope,
    pool: list[KpiProposal],
    taken: set[str],
    allowed: set[str],
    s: ProposeKpisSettings,
) -> list[KpiProposal] | None:
    """The agent's choice for one area, checked in code. None when it could not answer."""
    assert ctx.model is not None
    system = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
    agent = Agent(
        ctx.model,
        system=system,
        tools=agent_tools(ctx, semantic, area, allowed),
        answer_model=KpiChoice,
        max_steps=s.max_steps,
    )
    gaps = next(
        (
            c.gaps
            for c in semantic.coverage
            if (c.business_area, c.subject_area)
            == (area.business_area, area.subject_area)
        ),
        [],
    )
    task = json.dumps(
        {
            "business_area": area.business_area,
            "subject_area": area.subject_area,
            "user": area.user,
            "problem": area.problem or area.description,
            "known_data_gaps": gaps,
            "want_at_most": s.max_per_area,
            "candidates": [
                {
                    "id": p.id,
                    "name": p.name,
                    "definition": p.definition,
                    "grain": p.grain,
                }
                for p in pool
            ],
            "do_not_propose_names": sorted(taken),
        }
    )
    run = agent.run(task)
    if run.answer is None:
        ctx.note(f"the agent gave no answer for {area.subject_area}: {run.stop_reason}")
        return None
    by_id = {p.id: p for p in pool}
    chosen = [by_id[i] for i in run.answer.keep if i in by_id]
    for new in run.answer.new:
        chosen.append(
            KpiProposal(
                id=slug(new.name),
                name=new.name,
                business_area="",
                subject_area="",
                unit=new.unit,
                direction=new.direction,
                grain=new.grain,
                definition=new.definition,
                sql=new.sql,
                rationale=new.rationale,
                origin="agent",
            )
        )
    return chosen


class ProposeKpis(Block[ProposeKpisInput, ProposeKpisOutput]):
    name = "propose_kpis"
    input_model = ProposeKpisInput
    output_model = ProposeKpisOutput
    settings_model = ProposeKpisSettings

    def run(
        self, inputs: ProposeKpisInput, ctx: BlockContext
    ) -> BlockResult[ProposeKpisOutput]:
        s = ProposeKpisSettings.model_validate(ctx.settings)
        semantic = inputs.semantic
        allowed = {e.table for e in semantic.entities}
        areas = read_areas(s.areas) or [
            AreaScope(business_area="All", subject_area="All data")
        ]
        skip_ids, skip_names = avoided(s.existing)
        pool = candidates(semantic)
        # The agent is asked again only when the tables, areas or ontology changed since it was
        # last asked (or when a person asks for new suggestions): a run must not cost model
        # money to say what it said before.
        unchanged = (
            bool(semantic.schema_hash) and semantic.schema_hash == s.skip_agent_for
        )
        use_agent = (
            s.use_model and ctx.model is not None and (s.force_agent or not unchanged)
        )
        proposals: list[KpiProposal] = []
        dropped = used_agent = 0
        for area in areas:
            coverage = next(
                (
                    c
                    for c in semantic.coverage
                    if (c.business_area, c.subject_area)
                    == (area.business_area, area.subject_area)
                ),
                None,
            )
            mine = {
                e.table
                for e in semantic.entities
                if coverage is None or e.name in coverage.entities
            }
            key = area_key(area)
            fits = [p.model_copy(deep=True) for p in pool if set(p.sources) <= mine]
            fits = [
                p
                for p in fits
                if f"{key}_{p.id}" not in skip_ids and slug(p.name) not in skip_names
            ]
            chosen: list[KpiProposal] | None = None
            if use_agent and used_agent < s.max_agent_areas and fits:
                used_agent += 1
                chosen = agent_round(ctx, semantic, area, fits, skip_names, allowed, s)
            if chosen is None:
                chosen = fits
            made: list[KpiProposal] = []
            seen_sql: set[str] = set()
            seen_names: set[str] = set()
            for p in chosen:
                shown = plain(p.name)
                if (
                    slug(p.name) in skip_names
                    or slug(shown) in skip_names
                    or slug(shown) in seen_names
                    or norm_sql(p.sql) in seen_sql
                ):
                    continue
                checked = verify(ctx, p, allowed)
                if checked is None:
                    dropped += 1
                    continue
                seen_sql.add(norm_sql(p.sql))
                seen_names.add(slug(shown))
                checked.name = shown
                checked.business_area = area.business_area
                checked.subject_area = area.subject_area
                checked.id = f"{key}_{slug(p.name)}"[:80]
                made.append(checked)
                if len(made) >= s.max_per_area:
                    break
            proposals.extend(made)
            how = "agent" if any(p.origin == "agent" for p in made) else "rules"
            ctx.decide(
                f"{area.business_area} / {area.subject_area}",
                f"{len(made)} proposed",
                f"chosen with the agent ({how} candidates)"
                if chosen is not fits
                else "from the rules' candidates",
            )
        summary = (
            f"{len(proposals)} KPI(s) proposed for {len(areas)} area(s) "
            f"({used_agent} with the agent, {dropped} dropped by the checks); "
            "none is approved yet"
        )
        ctx.note(summary)
        return ctx.result(
            ProposeKpisOutput(
                proposals=proposals,
                agent_areas=used_agent,
                dropped=dropped,
                summary=summary,
            )
        )
