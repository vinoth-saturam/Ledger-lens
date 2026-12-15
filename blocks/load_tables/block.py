"""load_tables: typed, checked raw tables become clean tables, with a quality report.

Reads `raw.<table>`, casts every listed column, checks formats, value lists, ranges and
references, and writes `clean.<table>`. A row that fails any check is kept out of the
clean table and listed in `clean.load_issues` (table, row_id, column, problem): nothing is
dropped silently. The work is done inside DuckDB (`ctx.store.write_query`), so it stays
fast on the weekly sales table. No model, no files, no other block.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from contract.block import Block, BlockContext, BlockResult

SQL_TYPES = {
    "varchar": "VARCHAR",
    "date": "DATE",
    "integer": "BIGINT",
    "decimal": "DECIMAL(12,2)",
    "double": "DOUBLE",
    "boolean": "BOOLEAN",
}
TWO_CHECKS_MAX_VALUES = 5000


@dataclass
class Col:
    name: str
    type: str = "varchar"
    required: bool = True
    pattern: str | None = None
    allowed: tuple[str, ...] | None = None
    min: float | None = None
    max: float | None = None
    gt: float | None = None
    ref: str | None = None  # "clean_table.column": the value must exist there
    ref_list: str | None = None  # pipe-separated list, every item must exist there


@dataclass
class Table:
    name: str
    key: tuple[str, ...]
    cols: tuple[Col, ...]
    output: tuple[str, ...]
    derived: dict[str, str] = field(default_factory=dict)
    checks: tuple[
        tuple[str, str, str], ...
    ] = ()  # (column, problem, SQL on typed columns)


REGIONS = ("north", "south", "east", "west", "central")
BRANDS = (
    "Sunvale",
    "Crestmoor",
    "Pebblewood",
    "Tamarind Lane",
    "Ravenfield",
    "Orchidmere",
)
CATEGORIES = (
    "biscuits",
    "snacks",
    "beverages",
    "dairy",
    "breakfast",
    "confectionery",
    "personal_care",
    "home_care",
)


def table_specs(as_of: str | None) -> dict[str, Table]:
    after_as_of = (
        [("date", f"after as_of_date {as_of}", f"date > DATE '{as_of}'")]
        if as_of
        else []
    )
    return {
        "retailers": Table(
            "retailers",
            ("retailer_id",),
            (Col("retailer_id", pattern=r"R\d{2}"), Col("name")),
            ("retailer_id", "name"),
        ),
        "stores": Table(
            "stores",
            ("store_id",),
            (
                Col("store_id", pattern=r"S\d{3}"),
                Col("retailer_id", ref="retailers.retailer_id"),
                Col("region", allowed=REGIONS),
                Col("cluster", pattern=r"R\d{2}-[NSEWC]\d"),
            ),
            ("store_id", "retailer_id", "region", "cluster"),
        ),
        "products": Table(
            "products",
            ("product_id",),
            (
                Col("product_id", pattern=r"P\d{3}"),
                Col("brand", allowed=BRANDS),
                Col("category", allowed=CATEGORIES),
                Col("list_price", "decimal", gt=0),
            ),
            ("product_id", "brand", "category", "list_price"),
        ),
        "deductions": Table(
            "deductions",
            ("deduction_id",),
            (
                Col("deduction_id", pattern=r"D\d{4}"),
                Col("retailer_id", ref="retailers.retailer_id"),
                Col("invoice_id", pattern=r"INV-\d{6}"),
                Col("date", "date"),
                Col("period_start", "date"),
                Col("period_end", "date"),
                Col("amount", "decimal", gt=0),
                Col("stores_cited", ref_list="stores.store_id"),
                Col("reference_text"),
            ),
            (
                "deduction_id",
                "retailer_id",
                "invoice_id",
                "date",
                "period_start",
                "period_end",
                "month",
                "amount",
                "stores_cited",
                "reference_text",
            ),
            derived={"month": "strftime(period_start, '%Y-%m')"},
            checks=(
                (
                    "period_start",
                    "not the first day of a month",
                    "date_trunc('month', period_start) <> period_start",
                ),
                (
                    "period_end",
                    "not the last day of the period_start month",
                    "last_day(period_start) <> period_end",
                ),
                ("date", "not after period_end", "date <= period_end"),
                *after_as_of,
            ),
        ),
        "visits": Table(
            "visits",
            ("visit_id",),
            (
                Col("visit_id", pattern=r"V\d{5}"),
                Col("store_id", ref="stores.store_id"),
                Col("date", "date"),
                Col("display_present", "boolean", required=False),
                Col("shelf_share_pct", "double", required=False, min=0, max=100),
                Col("promo_price_seen", "boolean", required=False),
                Col("out_of_stock", "boolean", required=False),
                Col("rep_notes", required=False),
            ),
            (
                "visit_id",
                "store_id",
                "date",
                "month",
                "display_present",
                "shelf_share_pct",
                "promo_price_seen",
                "out_of_stock",
                "rep_notes",
            ),
            derived={"month": "strftime(date, '%Y-%m')"},
            checks=tuple(after_as_of),
        ),
        "sales_weekly": Table(
            "sales_weekly",
            ("week", "store_id", "product_id"),
            (
                Col("week", "date"),
                Col("store_id", ref="stores.store_id"),
                Col("product_id", ref="products.product_id"),
                Col("units", "integer", min=0),
                Col("price", "decimal", gt=0),
            ),
            ("week", "store_id", "product_id", "units", "price"),
            checks=(("week", "not a Monday", "dayofweek(week) <> 1"),),
        ),
    }


def sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sql_list(values: list[str]) -> str:
    return "[" + ", ".join(sql_str(v) for v in values) + "]"


def conditions(
    t: Table, known: dict[str, list[str]], retailer_of_store: dict[str, str]
) -> list[tuple[str, str, str]]:
    """(column, problem, SQL condition on the typed columns r_<col> / <col>)."""
    out: list[tuple[str, str, str]] = []
    for c in t.cols:
        r = f"r_{c.name}"
        n = f'"{c.name}"'
        if c.required:
            out.append((c.name, "missing", f"{r} IS NULL"))
        if c.type != "varchar":
            out.append(
                (c.name, f"not a valid {c.type}", f"{r} IS NOT NULL AND {n} IS NULL")
            )
        if c.pattern:
            out.append(
                (
                    c.name,
                    f"does not match {c.pattern}",
                    f"{r} IS NOT NULL AND NOT regexp_full_match({r}, {sql_str(c.pattern)})",
                )
            )
        if c.allowed:
            out.append(
                (
                    c.name,
                    "not in the value list: " + ", ".join(c.allowed),
                    f"{r} IS NOT NULL AND {r} NOT IN ({', '.join(sql_str(a) for a in c.allowed)})",
                )
            )
        if c.min is not None:
            out.append(
                (c.name, f"below {c.min:g}", f"{n} IS NOT NULL AND {n} < {c.min}")
            )
        if c.max is not None:
            out.append(
                (c.name, f"above {c.max:g}", f"{n} IS NOT NULL AND {n} > {c.max}")
            )
        if c.gt is not None:
            out.append(
                (c.name, f"not above {c.gt:g}", f"{n} IS NOT NULL AND {n} <= {c.gt}")
            )
        if c.ref:
            ids = known.get(c.ref, [])
            out.append(
                (
                    c.name,
                    f"not found in {c.ref}",
                    f"{r} IS NOT NULL AND NOT list_contains({sql_list(ids)}, {r})",
                )
            )
        if c.ref_list:
            ids = known.get(c.ref_list, [])
            out.append(
                (
                    c.name,
                    f"cites a value not found in {c.ref_list}",
                    f"{r} IS NOT NULL AND len(list_filter(string_split({r}, '|'), "
                    f"lambda x: NOT list_contains({sql_list(ids)}, x))) > 0",
                )
            )
    for column, problem, sql in t.checks:
        out.append((column, problem, f"COALESCE(({sql}), false)"))
    if t.name == "deductions" and retailer_of_store:
        pairs = ", ".join(
            f"{sql_str(k)}: {sql_str(v)}" for k, v in retailer_of_store.items()
        )
        out.append(
            (
                "stores_cited",
                "cites a store of another retailer",
                f"r_stores_cited IS NOT NULL AND len(list_filter(string_split(r_stores_cited, '|'), "
                f"lambda x: element_at(MAP {{{pairs}}}, x)[1] IS DISTINCT FROM r_retailer_id)) > 0",
            )
        )
    out.append(("", "duplicate key", "dup_n > 1"))
    return out


def typed_select(t: Table) -> str:
    parts = []
    for c in t.cols:
        raw = f"NULLIF(trim(CAST(\"{c.name}\" AS VARCHAR)), '')"
        parts.append(f"{raw} AS r_{c.name}")
    typed = []
    for c in t.cols:
        if c.type == "varchar":
            typed.append(f'r_{c.name} AS "{c.name}"')
        else:
            typed.append(f'TRY_CAST(r_{c.name} AS {SQL_TYPES[c.type]}) AS "{c.name}"')
    keys = ", ".join(f"r_{k}" for k in t.key)
    inner = f"SELECT {', '.join(parts)} FROM raw.{t.name}"
    return (
        f"SELECT *, row_number() OVER (PARTITION BY {keys} ORDER BY {keys}) AS dup_n FROM "
        f"(SELECT s.*, {', '.join(typed)} FROM ({inner}) s)"
    )


class LoadTablesInput(BaseModel):
    """No inputs: this block starts the chain."""


class LoadTablesOutput(BaseModel):
    tables: dict[str, int] = Field(description="Clean rows written, per table")
    issues: int = Field(description="Rows kept out of the clean tables")
    summary: str = ""


class LoadTablesSettings(BaseModel):
    tables: list[str] = Field(
        default_factory=lambda: [
            "retailers",
            "stores",
            "products",
            "deductions",
            "visits",
            "sales_weekly",
        ],
        description="Tables to load, in dependency order",
    )
    check_as_of: bool = Field(
        default=True, description="Flag visits and deductions dated after as_of_date"
    )
    required_tables: list[str] = Field(
        default_factory=lambda: ["deductions"],
        description="Tables that must keep at least one clean row, or the run stops",
    )


class LoadTables(Block[LoadTablesInput, LoadTablesOutput]):
    name = "load_tables"
    input_model = LoadTablesInput
    output_model = LoadTablesOutput
    settings_model = LoadTablesSettings

    def run(
        self, inputs: LoadTablesInput, ctx: BlockContext
    ) -> BlockResult[LoadTablesOutput]:
        settings = LoadTablesSettings.model_validate(ctx.settings)
        as_of = (
            str(ctx.store.meta.get("as_of_date") or "") if settings.check_as_of else ""
        )
        specs = table_specs(as_of or None)
        unknown = [name for name in settings.tables if name not in specs]
        if unknown:
            raise ValueError(f"load_tables has no spec for {unknown}")
        counts: dict[str, int] = {}
        issue_selects: list[str] = []
        known: dict[str, list[str]] = {}
        retailer_of_store: dict[str, str] = {}
        for name in settings.tables:
            t = specs[name]
            self._check_columns(ctx, t)
            conds = conditions(t, known, retailer_of_store)
            typed = typed_select(t)
            bad = " OR ".join(f"COALESCE(({sql}), false)" for _c, _p, sql in conds)
            keyexpr = " || '|' || ".join(f"COALESCE(r_{k}, '')" for k in t.key)
            cols = ", ".join(
                f'"{c}"' if c not in t.derived else f'{t.derived[c]} AS "{c}"'
                for c in t.output
            )
            order = ", ".join(f'"{k}"' for k in t.key)
            counts[name] = ctx.store.write_query(
                f"clean.{name}",
                f"SELECT {cols} FROM ({typed}) WHERE NOT ({bad}) ORDER BY {order}",
            )
            for column, problem, sql in conds:
                issue_selects.append(
                    f'SELECT {sql_str(name)} AS "table", {keyexpr} AS row_id, '
                    f'{sql_str(column)} AS "column", {sql_str(problem)} AS problem '
                    f"FROM ({typed}) WHERE COALESCE(({sql}), false)"
                )
            self._remember(ctx, name, t, known, retailer_of_store)
        empty = [n for n in settings.required_tables if n in counts and counts[n] == 0]
        if empty:
            raise ValueError(
                f"load_tables kept no rows of {empty}: every row failed the checks "
                "(see data/SCHEMA.md for id formats, dates and value lists), so the "
                "run stops here instead of reporting success on nothing"
            )
        n_issues = ctx.store.write_query(
            "clean.load_issues",
            "SELECT * FROM (" + " UNION ALL ".join(issue_selects) + ") "
            'ORDER BY "table", row_id, "column"',
        )
        rows_in = {
            name: int(ctx.store.query(f"SELECT count(*) AS n FROM raw.{name}")[0]["n"])
            for name in settings.tables
        }
        for name in settings.tables:
            lost = rows_in[name] - counts[name]
            if lost:
                sample = ctx.store.query(
                    'SELECT row_id, "column", problem FROM clean.load_issues '
                    f"WHERE \"table\" = '{name}' ORDER BY row_id LIMIT 3"
                )
                why = "; ".join(
                    f"{s['row_id']} {s['column']}: {s['problem']}" for s in sample
                )
                ctx.decide(name, f"kept out {lost} of {rows_in[name]} rows", why)
            ctx.note(f"clean.{name}: {counts[name]} of {rows_in[name]} rows")
        summary = (
            f"loaded {sum(counts.values())} rows into {len(counts)} clean tables; "
            f"{n_issues} problems listed in clean.load_issues"
        )
        return ctx.result(
            LoadTablesOutput(tables=counts, issues=n_issues, summary=summary)
        )

    @staticmethod
    def _check_columns(ctx: BlockContext, t: Table) -> None:
        have = {
            r["column_name"]
            for r in ctx.store.query(
                "SELECT column_name FROM information_schema.columns "
                f"WHERE table_schema = 'raw' AND table_name = '{t.name}'"
            )
        }
        if not have:
            raise ValueError(f"raw.{t.name} is not loaded")
        missing = [c.name for c in t.cols if c.name not in have]
        if missing:
            raise ValueError(f"raw.{t.name} lacks columns {missing}")

    @staticmethod
    def _remember(
        ctx: BlockContext,
        name: str,
        t: Table,
        known: dict[str, list[str]],
        retailer_of_store: dict[str, str],
    ) -> None:
        """Keep the clean ids that later tables refer to."""
        if name in ("retailers", "stores", "products"):
            key = t.key[0]
            rows: list[dict[str, Any]] = ctx.store.query(
                f"SELECT * FROM clean.{name} ORDER BY {key}"
            )
            known[f"{name}.{key}"] = [str(r[key]) for r in rows]
            if name == "stores":
                retailer_of_store.update(
                    {str(r["store_id"]): str(r["retailer_id"]) for r in rows}
                )
