"""recommend_actions_agent: what to do next in each business and subject area, with the reason.

Code first collects facts: figures the run already computed, each with an id. An agent reads
them with the area's problem, may look up more with a read-only query, and answers with two
kinds of recommendation. A `data` one cites the facts it rests on; a `general` one is good
practice that does not depend on the data and is labelled so. Code then checks every one: the
cited facts exist, every number and id in the text is in those facts, a general one holds no
figures, and none asks to change a finding, an amount or a limit. An answer that fails is sent
back to be corrected, and what still fails is dropped. With no model, the rules' suggestions
from the same facts are the result. Nothing here changes a finding, an amount or a filing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from contract.agent import Agent, Tool
from contract.block import Block, BlockContext, BlockResult

from .facts import (
    GENERAL,
    QUESTIONS,
    Priority,
    fact_text,
    idents_in,
    inr,
    numbers_in,
    shown,
)
from .sqlguard import check_sql

Kind = Literal["data", "general"]
Origin = Literal["agent", "rules"]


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


class ComputedKpi(BaseModel):
    id: str
    name: str
    business_area: str
    subject_area: str
    unit: str
    value: float | None
    rows: int
    table: str


class AreaScope(BaseModel):
    key: str = ""
    business_area: str
    subject_area: str
    description: str = ""
    problem: str = ""
    tables: list[str] = Field(default_factory=list)
    user: str = ""


class Fact(BaseModel):
    id: str
    table: str
    text: str


class Recommendation(BaseModel):
    kind: Kind
    action: str
    why: str = ""
    priority: Priority = "medium"
    origin: Origin = "rules"
    evidence: list[Fact] = Field(default_factory=list)


class AreaRecommendations(BaseModel):
    key: str
    business_area: str
    subject_area: str
    source: Origin = "rules"
    fingerprint: str = ""
    reused: bool = False
    items: list[Recommendation] = Field(default_factory=list)
    note: str = ""


class RecommendActionsAgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semantic: SemanticModel
    kpis: list[ComputedKpi] = Field(default_factory=list)


class RecommendActionsAgentOutput(BaseModel):
    areas: list[AreaRecommendations] = Field(default_factory=list)
    agent_areas: int = 0
    dropped: int = 0
    summary: str = ""


class RecommendActionsAgentSettings(BaseModel):
    use_model: bool = True
    include_general: bool = True
    max_data: int = 5
    max_general: int = 3
    max_agent_areas: int = 6
    max_steps: int = 8
    max_repairs: int = 2
    rows_per_question: int = 3
    max_action_chars: int = 160
    max_chars: int = 400
    house_rules: str = ""
    withheld_columns: list[str] = Field(
        default_factory=lambda: ["rep_notes", "note_quote", "reference_text"]
    )
    blocked_phrases: list[str] = Field(
        default_factory=lambda: [
            "change the finding",
            "override the finding",
            "raise the filing limit",
            "increase the filing limit",
            "raise the limit",
            "file automatically",
            "file it automatically",
            "without review",
            "skip the review",
        ]
    )
    areas: list[str] = Field(default_factory=list)
    previous: str = ""
    force_agent: bool = False


# What the agent answers with.
class DataAdvice(BaseModel):
    action: str
    why: str
    priority: Priority = "medium"
    facts: list[str]


class GeneralAdvice(BaseModel):
    action: str
    why: str
    priority: Priority = "low"


class Advice(BaseModel):
    data: list[DataAdvice] = Field(default_factory=list)
    general: list[GeneralAdvice] = Field(default_factory=list)


def read_areas(raw: list[str]) -> list[AreaScope]:
    found = []
    for item in raw:
        try:
            found.append(AreaScope.model_validate(json.loads(item)))
        except ValueError:
            continue
    return found


def read_previous(raw: str) -> dict[str, AreaRecommendations]:
    """The sets the app kept from the last run, by area. Anything unreadable is ignored."""
    try:
        data = json.loads(raw) if raw else []
        sets = [AreaRecommendations.model_validate(x) for x in data]
    except (ValueError, TypeError):
        return {}
    return {x.key: x for x in sets}


class Facts:
    """The facts of one area, numbered as they are found."""

    def __init__(self) -> None:
        self.by_id: dict[str, Fact] = {}

    def add(self, table: str, text: str) -> Fact:
        for fact in self.by_id.values():
            if fact.text == text:
                return fact
        fact = Fact(id=f"F{len(self.by_id) + 1}", table=table, text=text)
        self.by_id[fact.id] = fact
        return fact


def tidy(row: dict[str, Any], withheld: set[str]) -> dict[str, Any]:
    """Free text from outside (a rep's note, a retailer's reference) never reaches the model:
    the columns that hold it are left out, and so is any long text under another name."""
    return {
        k: "(long text withheld)" if isinstance(v, str) and len(v) > 80 else v
        for k, v in row.items()
        if k.lower() not in withheld and not isinstance(v, list | dict)
    }


def area_tables(area: AreaScope, semantic: SemanticModel) -> list[str]:
    have = [e.table for e in semantic.entities]
    return [t for t in area.tables if t in have] if area.tables else have


def collect(
    ctx: BlockContext,
    area: AreaScope,
    semantic: SemanticModel,
    kpis: list[ComputedKpi],
    s: RecommendActionsAgentSettings,
) -> tuple[Facts, list[Recommendation]]:
    """The area's facts, and the rules' suggestions drawn from them."""
    facts, advice = Facts(), []
    tables = area_tables(area, semantic)
    withheld = {c.lower() for c in s.withheld_columns}
    asked: set[str] = set()
    for q in QUESTIONS:
        if q.table not in tables:
            continue
        asked.add(q.table)
        try:
            rows = ctx.store.query(f"{q.sql} LIMIT {int(s.rows_per_question)}")
        except Exception as exc:  # another data layout: the fact is left out
            ctx.note(f"{q.title}: not read ({type(exc).__name__})")
            continue
        for i, row in enumerate(rows):
            fact = facts.add(q.table, fact_text(q.title, tidy(row, withheld)))
            if i or not q.action:
                continue
            cells = {k: shown(k, v) for k, v in row.items()}
            advice.append(
                Recommendation(
                    kind="data",
                    action=q.action.format(**cells),
                    why=q.why.format(**cells),
                    priority=q.priority,
                    evidence=[fact],
                )
            )
    # A table with no question of its own (one a person added) still gives its measures
    by_name = {e.name: e for e in semantic.entities}
    for m in semantic.measures:
        entity = by_name.get(m.entity)
        if entity is None or entity.table not in tables or entity.table in asked:
            continue
        try:
            rows = ctx.store.query(
                f"SELECT {m.expression} AS measured FROM {entity.table}"
            )
        except Exception:
            continue
        value = rows[0]["measured"] if rows else None
        if isinstance(value, int | float) or hasattr(value, "quantize"):
            text = inr(value) if m.unit.upper() == "INR" else shown("", value)
            unit = "" if m.unit.upper() == "INR" else f" {m.unit}".rstrip()
            facts.add(entity.table, f"{m.description or m.name}: {text}{unit}")
    for k in kpis:
        same = (k.business_area, k.subject_area) == (
            area.business_area,
            area.subject_area,
        )
        if same and k.rows == 1 and k.value is not None:
            text = inr(k.value) if k.unit.upper() == "INR" else shown("", k.value)
            unit = "" if k.unit.upper() == "INR" else f" {k.unit}".rstrip()
            facts.add(k.table, f"Approved KPI {k.name}: {text}{unit}")
    order = {"high": 0, "medium": 1, "low": 2}
    advice.sort(key=lambda r: order[r.priority])
    return facts, advice


def general_advice(tables: list[str], limit: int) -> list[Recommendation]:
    pool = [x for t in tables for x in GENERAL.get(t, ())] + list(GENERAL[""])
    return [
        Recommendation(kind="general", action=a, why=w, priority="low")
        for a, w in pool[:limit]
    ]


def fingerprint(
    area: AreaScope, facts: Facts, s: RecommendActionsAgentSettings, schema_hash: str
) -> str:
    """Changes when the area, its figures or the settings change: then the agent is asked again."""
    said = [
        area.model_dump(),
        [f.text for f in facts.by_id.values()],
        [s.max_data, s.max_general, s.include_general, s.max_action_chars, s.max_chars],
        s.house_rules,
        sorted(s.blocked_phrases),
        schema_hash,
    ]
    return hashlib.sha256(json.dumps(said, sort_keys=True).encode()).hexdigest()[:24]


def problems_of(
    action: str,
    why: str,
    cited: list[str] | None,
    facts: Facts,
    s: RecommendActionsAgentSettings,
) -> list[str]:
    """What is wrong with one recommendation, in words; empty when it may be shown.
    cited: the fact ids of a data one, None for a general one."""
    text = f"{action} {why}"
    found = []
    if not action.strip():
        found.append("it has no action")
    if len(action) > s.max_action_chars:
        found.append(f"keep the action under {s.max_action_chars} characters")
    if len(why) > s.max_chars:
        found.append(f"keep the why under {s.max_chars} characters")
    low = " ".join(text.lower().split())
    found += [f"it may not say {p!r}" for p in s.blocked_phrases if p.lower() in low]
    if cited is None:
        if numbers_in(text) or idents_in(text):
            found.append("a general recommendation holds no figures and no ids")
        return found
    known = [facts.by_id[i] for i in cited if i in facts.by_id]
    unknown = [i for i in cited if i not in facts.by_id]
    if unknown:
        found.append(f"no such fact: {', '.join(unknown)}")
    if not known:
        found.append("cite at least one fact id")
    given = " ".join(f.text for f in known)
    loose = sorted(numbers_in(text) - numbers_in(given))
    if loose:
        found.append(f"these numbers are not in the facts it cites: {', '.join(loose)}")
    strangers = sorted(idents_in(text) - idents_in(given))
    if strangers:
        found.append(f"these ids are not in the facts it cites: {', '.join(strangers)}")
    return found


def agent_tools(
    ctx: BlockContext,
    semantic: SemanticModel,
    area: AreaScope,
    facts: Facts,
    s: RecommendActionsAgentSettings,
) -> list[Tool]:
    class Nothing(BaseModel):
        pass

    class Sql(BaseModel):
        sql: str

    tables = set(area_tables(area, semantic))
    withheld = {c.lower() for c in s.withheld_columns}

    def describe(_: Nothing) -> object:
        return [
            {
                "table": e.table,
                "meaning": e.description,
                "rows": e.row_count,
                "columns": [
                    c.name for c in e.columns if c.name.lower() not in withheld
                ],
            }
            for e in semantic.entities
            if e.table in tables
        ]

    def look_up(args: Sql) -> object:
        problems = check_sql(args.sql, tables)
        named = {w.lower() for w in re.findall(r"\w+", args.sql)} & withheld
        if named:
            problems.append(f"free text is withheld: {', '.join(sorted(named))}")
        if problems:
            return {"problems": problems}
        text = args.sql.strip().rstrip(";").strip()
        try:
            rows = ctx.store.query(f"SELECT * FROM ({text}) AS q LIMIT 10")
        except Exception as exc:  # the database's own message says what is wrong
            return {"problems": [" ".join(str(exc).split())[:300]]}
        used = sorted(t for t in tables if re.search(rf"\b{re.escape(t)}\b", text))
        return [
            facts.add(
                used[0] if used else "", fact_text("Looked up", tidy(r, withheld))
            ).model_dump(include={"id", "text"})
            for r in rows
        ] or "no rows"

    return [
        Tool(
            "describe_tables",
            "The tables of this area with their meaning and columns.",
            Nothing,
            describe,
        ),
        Tool(
            "look_up",
            "Run one SELECT over this area's clean.* or kpi.* tables. At most 10 rows come "
            "back, each as a fact with an id you may cite.",
            Sql,
            look_up,
        ),
    ]


def ask_agent(
    ctx: BlockContext,
    semantic: SemanticModel,
    area: AreaScope,
    facts: Facts,
    s: RecommendActionsAgentSettings,
) -> tuple[list[Recommendation], int, str] | None:
    """The agent's recommendations that passed the checks, how many were dropped, and why it
    stopped. None when it gave no answer."""
    assert ctx.model is not None
    sent_back = 0

    class CheckedAdvice(Advice):
        """The loop hands a failed answer back to the agent with these words."""

        @model_validator(mode="after")
        def holds(self) -> CheckedAdvice:
            nonlocal sent_back
            wrong = [
                f"data[{i}]: {p}"
                for i, d in enumerate(self.data)
                for p in problems_of(d.action, d.why, d.facts, facts, s)
            ] + [
                f"general[{i}]: {p}"
                for i, g in enumerate(self.general)
                for p in problems_of(g.action, g.why, None, facts, s)
            ]
            if wrong and sent_back < s.max_repairs:
                sent_back += 1
                raise ValueError("; ".join(wrong))
            return self

    agent = Agent(
        ctx.model,
        system=Path(__file__).with_name("prompt.md").read_text(encoding="utf-8"),
        tools=agent_tools(ctx, semantic, area, facts, s),
        answer_model=CheckedAdvice,
        max_steps=s.max_steps,
    )
    task = json.dumps(
        {
            "business_area": area.business_area,
            "subject_area": area.subject_area,
            "user": area.user,
            "problem": area.problem or area.description,
            "house_rules": s.house_rules,
            "facts": [{"id": f.id, "fact": f.text} for f in facts.by_id.values()],
            "want_data_at_most": s.max_data,
            "want_general_at_most": s.max_general if s.include_general else 0,
        },
        ensure_ascii=False,
    )
    try:
        run = agent.run(task)
    except ValidationError as exc:  # never stops the run
        ctx.note(f"the agent's answer for {area.subject_area} could not be read: {exc}")
        return None
    if run.answer is None:
        ctx.note(f"the agent gave no answer for {area.subject_area}: {run.stop_reason}")
        return None
    kept: list[Recommendation] = []
    dropped = 0
    for d in run.answer.data:
        wrong = problems_of(d.action, d.why, d.facts, facts, s)
        if wrong:
            dropped += 1
            ctx.note(f"dropped one for {area.subject_area}: {'; '.join(wrong)[:200]}")
            continue
        kept.append(
            Recommendation(
                kind="data",
                action=d.action.strip(),
                why=d.why.strip(),
                priority=d.priority,
                origin="agent",
                evidence=[facts.by_id[i] for i in dict.fromkeys(d.facts)],
            )
        )
    kept = kept[: s.max_data]
    general: list[Recommendation] = []
    for g in run.answer.general if s.include_general else []:
        wrong = problems_of(g.action, g.why, None, facts, s)
        if wrong:
            dropped += 1
            ctx.note(f"dropped one for {area.subject_area}: {'; '.join(wrong)[:200]}")
            continue
        general.append(
            Recommendation(
                kind="general",
                action=g.action.strip(),
                why=g.why.strip(),
                priority=g.priority,
                origin="agent",
            )
        )
    return kept + general[: s.max_general], dropped, run.stop_reason


class RecommendActionsAgent(
    Block[RecommendActionsAgentInput, RecommendActionsAgentOutput]
):
    name = "recommend_actions_agent"
    input_model = RecommendActionsAgentInput
    output_model = RecommendActionsAgentOutput
    settings_model = RecommendActionsAgentSettings

    def run(
        self, inputs: RecommendActionsAgentInput, ctx: BlockContext
    ) -> BlockResult[RecommendActionsAgentOutput]:
        s = RecommendActionsAgentSettings.model_validate(ctx.settings)
        semantic = inputs.semantic
        areas = read_areas(s.areas) or [
            AreaScope(key="all", business_area="All", subject_area="All data")
        ]
        previous = read_previous(s.previous)
        model_ready = s.use_model and ctx.model is not None
        out: list[AreaRecommendations] = []
        asked = reused = dropped = 0
        for area in areas:
            key = area.key or f"{area.business_area}/{area.subject_area}"
            facts, advice = collect(ctx, area, semantic, inputs.kpis, s)
            stamp = fingerprint(area, facts, s, semantic.schema_hash)
            kept = previous.get(key)
            # The same figures give the same advice: a run does not pay the model to repeat
            # itself. Rules' advice is replaced as soon as a model is available.
            if (
                kept is not None
                and kept.fingerprint == stamp
                and kept.source == "agent"
                and not (s.force_agent and model_ready)
            ):
                reused += 1
                out.append(kept.model_copy(update={"reused": True}))
                ctx.decide(key, f"{len(kept.items)} kept", "the figures did not change")
                continue
            found = None
            if model_ready and asked < s.max_agent_areas:
                asked += 1
                found = ask_agent(ctx, semantic, area, facts, s)
            items: list[Recommendation] = []
            if found is not None:
                items, lost, _ = found
                dropped += lost
            source: Origin = "agent" if items else "rules"
            if not items:
                items = advice[: s.max_data]
                if s.include_general:
                    items += general_advice(area_tables(area, semantic), s.max_general)
            note = (
                ""
                if any(i.kind == "data" for i in items)
                else "The run has no figures for this area that support a recommendation."
            )
            out.append(
                AreaRecommendations(
                    key=key,
                    business_area=area.business_area,
                    subject_area=area.subject_area,
                    source=source,
                    fingerprint=stamp,
                    items=items,
                    note=note,
                )
            )
            ctx.decide(
                key,
                f"{len(items)} recommended",
                "by the agent, checked against the facts"
                if source == "agent"
                else "by the rules, from the same facts",
            )
        total = sum(len(a.items) for a in out)
        summary = (
            f"{total} recommendation(s) for {len(out)} area(s) ({asked} asked of the agent, "
            f"{reused} kept from before, {dropped} dropped by the checks); advice only"
        )
        ctx.note(summary)
        return ctx.result(
            RecommendActionsAgentOutput(
                areas=out, agent_areas=asked, dropped=dropped, summary=summary
            )
        )
