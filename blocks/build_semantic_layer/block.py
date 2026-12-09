"""build_semantic_layer: the business vocabulary over the clean tables.

Code reads the real tables (columns, types, keys, row counts, a few sample values) and
builds the structure, so the structure is always true. A model, when there is one, adds
what code cannot know: what each table and column means for this use case, which tables
serve which business and subject area, extra measures worth defining, and what data is
missing for the problem to be solved. Every model answer is checked against the tables
(names exist, measure expressions run); an answer that fails is repaired once or twice and
then dropped, and the rules' description stays. With no model the rules' model is the result.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.model import Message, ModelError, ModelOutputError

from .sqlguard import run_sql

Role = Literal["key", "dimension", "measure", "time", "flag", "text"]
LAYERS = ("clean", "kpi")
NUMERIC = ("INT", "DOUBLE", "FLOAT", "DECIMAL", "HUGEINT", "REAL")
MAX_DIMENSION_VALUES = 40
SUMMABLE = ("amount", "fee", "units", "revenue", "cost", "spend", "quantity")


class Column(BaseModel):
    name: str
    type: str
    role: Role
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


class AreaScope(BaseModel):
    """A business area and subject area the semantic layer has to serve."""

    business_area: str
    subject_area: str
    description: str = ""
    problem: str = ""
    tables: list[str] = Field(default_factory=list)
    user: str = ""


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


class BuildSemanticLayerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tables: dict[str, int] = Field(default_factory=dict)


class BuildSemanticLayerOutput(BaseModel):
    semantic: SemanticModel
    entities: int = 0
    measures: int = 0
    used_model: bool = False
    reused: bool = False
    schema_hash: str = ""
    draft: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""


class BuildSemanticLayerSettings(BaseModel):
    use_model: bool = True
    max_repairs: int = 1
    areas: list[str] = Field(default_factory=list)
    ontology: str = ""
    sample_values: int = 5
    previous: str = ""


# What the model may add: words and extra measures, never the structure.
class ColumnNote(BaseModel):
    column: str
    description: str
    role: Role | None = None


class EntityNote(BaseModel):
    table: str
    description: str
    columns: list[ColumnNote] = Field(default_factory=list)


class MeasureNote(BaseModel):
    name: str
    table: str
    expression: str
    unit: str = ""
    description: str = ""


class AreaNote(BaseModel):
    business_area: str
    subject_area: str
    tables: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class SemanticDraft(BaseModel):
    entities: list[EntityNote] = Field(default_factory=list)
    measures: list[MeasureNote] = Field(default_factory=list)
    areas: list[AreaNote] = Field(default_factory=list)
    glossary: dict[str, str] = Field(default_factory=dict)


def schema_hash(entities: list[Entity], areas: list[str], ontology: str) -> str:
    """Changes when the tables, their columns, the areas or the ontology change, and not otherwise."""
    shape = [(e.table, [(c.name, c.type) for c in e.columns]) for e in entities]
    text = json.dumps([shape, sorted(areas), ontology], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def reusable(
    previous: str, digest: str, entities: list[Entity], ctx: BlockContext
) -> SemanticDraft | None:
    """The model's earlier draft, when nothing it was based on has changed and it still checks out."""
    try:
        saved = json.loads(previous) if previous.strip() else {}
        if saved.get("hash") != digest:
            return None
        draft = SemanticDraft.model_validate(saved["draft"])
    except (ValueError, KeyError, TypeError):
        return None
    return None if check_draft(draft, entities, ctx) else draft


def human(name: str) -> str:
    return name.replace("_", " ").strip()


def slug(table: str) -> str:
    layer, name = table.split(".", 1)
    return name if layer == "clean" else f"{layer}_{name}"


def read_areas(raw: list[str]) -> list[AreaScope]:
    found = []
    for item in raw:
        try:
            found.append(AreaScope.model_validate(json.loads(item)))
        except ValueError:
            continue
    return found


def read_ontology(text: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def known_meanings(ontology: dict[str, Any]) -> dict[str, str]:
    """What the ontology already says about a table, by table name."""
    found: dict[str, str] = {}
    for name, spec in (ontology.get("entities") or {}).items():
        match = re.search(r"clean\.[a-z_]+", str(spec.get("from", "")))
        if match:
            props = ", ".join(spec.get("props") or [])
            found[match.group(0)] = f"A {name} ({props})." if props else f"A {name}."
    for spec in (ontology.get("run_kpis") or {}).values():
        if spec.get("table"):
            found[str(spec["table"])] = str(spec.get("definition", ""))
    return found


def role_of(table: str, name: str, type_: str, distinct: int, rows: int) -> Role:
    kind = type_.upper()
    if name.endswith("_id") or name == "id":
        return "key"
    if kind.startswith(("DATE", "TIMESTAMP")) or name in ("month", "week", "date"):
        return "time"
    if kind == "BOOLEAN":
        return "flag"
    if kind.startswith(NUMERIC):
        return "measure"
    if distinct <= MAX_DIMENSION_VALUES and distinct * 2 <= max(rows, 1):
        return "dimension"
    return "text"


def primary_key(table: str, columns: list[Column]) -> str:
    stem = table.split(".", 1)[1].rstrip("s")
    keys = [c.name for c in columns if c.role == "key"]
    for key in keys:
        if key == f"{stem}_id":
            return key
    return keys[0] if len(keys) == 1 and table.startswith("clean.") else ""


def describe_tables(
    ctx: BlockContext, samples: int, meanings: dict[str, str]
) -> list[Entity]:
    entities: list[Entity] = []
    for table in ctx.store.tables():
        layer, _ = table.split(".", 1)
        if layer not in LAYERS:
            continue
        rows = int(ctx.store.query(f"SELECT count(*) AS n FROM {table}")[0]["n"])
        columns: list[Column] = []
        for info in ctx.store.query(f"DESCRIBE {table}"):
            name, type_ = str(info["column_name"]), str(info["column_type"])
            distinct = 0
            shown: list[str] = []
            if type_.upper().startswith("VARCHAR") and rows:
                distinct = int(
                    ctx.store.query(
                        f'SELECT count(DISTINCT "{name}") AS n FROM {table}'
                    )[0]["n"]
                )
                got = ctx.store.query(
                    f'SELECT DISTINCT "{name}" AS v FROM {table} '
                    f'WHERE "{name}" IS NOT NULL ORDER BY 1 LIMIT {int(samples)}'
                )
                shown = [str(r["v"])[:60] for r in got]
            role = role_of(table, name, type_, distinct, rows)
            columns.append(
                Column(
                    name=name,
                    type=type_,
                    role=role,
                    description=human(name),
                    samples=shown if role in ("dimension", "text") else [],
                )
            )
        entities.append(
            Entity(
                name=slug(table),
                table=table,
                layer="clean" if layer == "clean" else "kpi",
                description=meanings.get(table, f"{human(table.split('.', 1)[1])}."),
                primary_key=primary_key(table, columns),
                row_count=rows,
                columns=columns,
            )
        )
    return entities


def relationships(entities: list[Entity]) -> list[Relationship]:
    owner = {e.primary_key: e for e in entities if e.primary_key and e.layer == "clean"}
    found = []
    for e in entities:
        for c in e.columns:
            target = owner.get(c.name)
            if c.role == "key" and target is not None and target.name != e.name:
                found.append(
                    Relationship(
                        from_entity=e.name,
                        from_column=c.name,
                        to_entity=target.name,
                        to_column=c.name,
                    )
                )
    return found


def basic_measures(entities: list[Entity]) -> list[Measure]:
    found = [
        Measure(
            name=f"{e.name}_rows",
            entity=e.name,
            expression="count(*)",
            unit="rows",
            description=f"Number of rows in {human(e.name)}.",
        )
        for e in entities
        if e.row_count
    ]
    for e in entities:
        for c in e.columns:
            if c.role == "measure" and e.layer == "clean":
                how = "sum" if c.name in SUMMABLE else "avg"
                found.append(
                    Measure(
                        name=f"{e.name}_{how}_{c.name}",
                        entity=e.name,
                        expression=f'{how}("{c.name}")',
                        unit="INR" if c.name in ("amount", "fee") else "",
                        description=(
                            f"{'Total' if how == 'sum' else 'Average'} {human(c.name)} "
                            f"in {human(e.name)}."
                        ),
                    )
                )
            if c.role == "measure" and e.layer == "kpi" and c.name not in ("visits",):
                found.append(
                    Measure(
                        name=f"{e.name}_avg_{c.name}",
                        entity=e.name,
                        expression=f'avg("{c.name}")',
                        description=f"Average {human(c.name)} in {human(e.name)}.",
                    )
                )
            if c.role == "flag":
                found.append(
                    Measure(
                        name=f"{e.name}_{c.name}_rate",
                        entity=e.name,
                        expression=f'avg(CASE WHEN "{c.name}" THEN 1.0 ELSE 0.0 END)',
                        unit="share",
                        description=f"Share of {human(e.name)} where {human(c.name)} is true.",
                    )
                )
    return found


def coverage_of(
    areas: list[AreaScope], entities: list[Entity], notes: list[AreaNote]
) -> list[AreaCoverage]:
    have = {e.table: e.name for e in entities}
    found = []
    for area in areas:
        wanted = area.tables or sorted(have)
        note = next(
            (
                n
                for n in notes
                if (n.business_area, n.subject_area)
                == (area.business_area, area.subject_area)
            ),
            None,
        )
        chosen = [t for t in wanted if t in have]
        extra = [
            t for t in (note.tables if note else []) if t in have and t not in chosen
        ]
        found.append(
            AreaCoverage(
                business_area=area.business_area,
                subject_area=area.subject_area,
                entities=[have[t] for t in [*chosen, *extra]],
                missing_tables=[t for t in wanted if t not in have],
                gaps=list(note.gaps) if note else [],
            )
        )
    return found


def check_draft(
    draft: SemanticDraft, entities: list[Entity], ctx: BlockContext
) -> list[str]:
    """What is wrong with a model's draft. Empty means every part of it can be used."""
    by_table = {e.table: e for e in entities}
    allowed = set(by_table)
    problems: list[str] = []
    for note in draft.entities:
        entity = by_table.get(note.table)
        if entity is None:
            problems.append(f"table {note.table!r} does not exist")
            continue
        names = {c.name for c in entity.columns}
        for column in note.columns:
            if column.column not in names:
                problems.append(f"{note.table} has no column {column.column!r}")
    for measure in draft.measures:
        entity = by_table.get(measure.table)
        if entity is None:
            problems.append(
                f"measure {measure.name!r}: table {measure.table!r} does not exist"
            )
            continue
        rows, bad = run_sql(
            ctx.store,
            f"SELECT {measure.expression} AS value FROM {entity.table}",
            allowed,
        )
        if bad:
            problems.append(f"measure {measure.name!r}: {'; '.join(bad)}")
        elif rows and rows[0]["value"] is None:
            problems.append(f"measure {measure.name!r} is empty on this data")
    return problems


def ask_model(
    ctx: BlockContext,
    entities: list[Entity],
    areas: list[AreaScope],
    ontology_text: str,
    repairs: int,
) -> tuple[SemanticDraft | None, list[str]]:
    assert ctx.model is not None
    system = Path(__file__).with_name("prompt.md").read_text(encoding="utf-8")
    tables = [
        {
            "table": e.table,
            "rows": e.row_count,
            "meaning_so_far": e.description,
            "columns": [
                {"name": c.name, "type": c.type, "role": c.role, "samples": c.samples}
                for c in e.columns
            ],
        }
        for e in entities
    ]
    request = {
        "tables": tables,
        "areas": [a.model_dump() for a in areas],
        "ontology": ontology_text[:6000],
    }
    messages = [
        Message(role="system", content=system),
        Message(role="user", content=json.dumps(request, default=str)),
    ]
    problems: list[str] = []
    for _ in range(repairs + 1):
        try:
            reply = ctx.model.complete(
                messages, schema=SemanticDraft, purpose="semantic layer"
            )
        except ModelOutputError as exc:
            problems = [str(exc)]
            continue
        except ModelError as exc:
            return None, [f"model error: {exc}"]
        problems = check_draft(reply.parsed, entities, ctx)
        if not problems:
            return reply.parsed, []
        messages.append(Message(role="assistant", content=reply.text))
        messages.append(
            Message(
                role="user",
                content="Fix these problems and reply with only the corrected JSON:\n- "
                + "\n- ".join(problems),
            )
        )
    return None, problems


def merge(
    entities: list[Entity], measures: list[Measure], draft: SemanticDraft
) -> None:
    """Put the model's words and extra measures into the rules' structure."""
    by_table = {e.table: e for e in entities}
    for note in draft.entities:
        entity = by_table[note.table]
        entity.description = note.description.strip() or entity.description
        by_name = {c.name: c for c in entity.columns}
        for column in note.columns:
            target = by_name[column.column]
            target.description = column.description.strip() or target.description
            if column.role and target.role not in ("key", "time"):
                target.role = column.role
    have = {m.name for m in measures}
    for measure in draft.measures:
        if measure.name in have:
            continue
        measures.append(
            Measure(
                name=measure.name,
                entity=by_table[measure.table].name,
                expression=measure.expression,
                unit=measure.unit,
                description=measure.description,
                source="model",
            )
        )


class BuildSemanticLayer(Block[BuildSemanticLayerInput, BuildSemanticLayerOutput]):
    name = "build_semantic_layer"
    input_model = BuildSemanticLayerInput
    output_model = BuildSemanticLayerOutput
    settings_model = BuildSemanticLayerSettings

    def run(
        self, inputs: BuildSemanticLayerInput, ctx: BlockContext
    ) -> BlockResult[BuildSemanticLayerOutput]:
        s = BuildSemanticLayerSettings.model_validate(ctx.settings)
        ontology = read_ontology(s.ontology)
        areas = read_areas(s.areas)
        entities = describe_tables(ctx, s.sample_values, known_meanings(ontology))
        links = relationships(entities)
        measures = basic_measures(entities)
        notes: list[AreaNote] = []
        glossary: dict[str, str] = {}
        source: Literal["rules", "model"] = "rules"
        problems: list[str] = []
        digest = schema_hash(entities, s.areas, s.ontology)
        kept: SemanticDraft | None = None
        reused = False
        if s.use_model and entities:
            kept = reusable(s.previous, digest, entities, ctx)
            reused = kept is not None
            if kept is None and ctx.model is not None:
                kept, problems = ask_model(
                    ctx, entities, areas, s.ontology, s.max_repairs
                )
        if s.use_model and entities and (kept is not None or ctx.model is not None):
            if kept is not None:
                merge(entities, measures, kept)
                notes, glossary, source = kept.areas, kept.glossary, "model"
            else:
                ctx.note(
                    "the model's semantic layer was not usable; the rules' version stays: "
                    + "; ".join(problems)[:300]
                )
        semantic = SemanticModel(
            entities=entities,
            relationships=links,
            measures=measures,
            coverage=coverage_of(areas, entities, notes),
            glossary=glossary,
            source=source,
            problems=problems if source == "rules" else [],
            schema_hash=digest,
        )
        missing = sum(len(c.missing_tables) for c in semantic.coverage)
        summary = (
            f"Semantic layer from {'the saved model draft' if reused else source}: "
            f"{len(entities)} tables, {len(links)} "
            f"relationships, {len(measures)} measures, {len(areas)} area(s)"
            + (f", {missing} requested table(s) missing" if missing else "")
        )
        ctx.decide("semantic_layer", source, summary)
        ctx.note(summary)
        return ctx.result(
            BuildSemanticLayerOutput(
                semantic=semantic,
                entities=len(entities),
                measures=len(measures),
                used_model=source == "model",
                reused=reused,
                schema_hash=digest,
                draft={"hash": digest, "draft": kept.model_dump()} if kept else {},
                summary=summary,
            )
        )
