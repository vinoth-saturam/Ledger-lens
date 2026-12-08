"""compute_compliance_kpis: did each store comply, each month, and what did sales do?

The statement's rule, per agreement and month, using only visits to the agreement's
stores in that month. A store complies when more than half its visits show the agreed
mechanic and no more than half show out of stock. Empty values never show; exactly half
is not more than half. A note can turn a ticked display or price box off, never the
reverse, and shelf share is never overridden. Every result keeps the visit ids behind
it. Sales lift is supporting evidence only.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.store import StoreError

Mechanic = Literal["display", "shelf_placement", "price_cut"]


class NoteFlag(BaseModel):
    visit_id: str
    store_id: str
    date: dt.date
    denies_display: bool = False
    denies_price: bool = False
    unclear: bool = False
    quote: str | None = None


class EffectiveTerms(BaseModel):
    """The fields of EffectiveTerms that compliance reads; others are ignored."""

    agreement_id: str
    mechanic: Mechanic
    start: dt.date
    end: dt.date
    stores: list[str]
    products: list[str]
    threshold_pct: float
    shelf_share_pct: float | None = None


class ComputeComplianceKpisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agreements: list[EffectiveTerms]
    note_flags: list[NoteFlag] = Field(default_factory=list)


class ComputeComplianceKpisOutput(BaseModel):
    tables: dict[str, int]
    summary: str = ""


class ComputeComplianceKpisSettings(BaseModel):
    include_sales_lift: bool = True
    bulk_write: bool = True


def sql_type(value: Any) -> str:
    """The column type `Store.write` would pick for this value."""
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, dt.date):
        return "DATE"
    return "VARCHAR"


def literal(value: Any, kind: str) -> str:
    """One value as a plain SQL literal; the column is cast to its type afterwards."""
    if value is None:
        return "NULL"
    if kind == "VARCHAR":
        return "'" + str(value).replace("'", "''") + "'"
    if kind == "DATE":
        return f"DATE '{value.isoformat()}'"
    if kind == "BOOLEAN":
        return "TRUE" if value else "FALSE"
    return repr(value)


def bulk_ok(rows: list[dict[str, Any]], columns: list[str], kinds: list[str]) -> bool:
    """True when every value can go into one VALUES query unchanged: the same type as
    the first row, and no nan or inf."""
    for row in rows:
        for c, kind in zip(columns, kinds, strict=True):
            v = row[c]
            if v is None:
                continue
            if sql_type(v) != kind:
                return False
            if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
                return False
    return True


def write_rows(
    ctx: BlockContext, table: str, rows: list[dict[str, Any]], *, bulk: bool
) -> int:
    """Write rows to a kpi table.

    `Store.write` inserts row by row from Python, about a millisecond a row. Building
    the table from one VALUES query inside DuckDB gives the same table in a fraction of
    the time, with the column types `Store.write` would pick from the first row.
    """
    if not bulk or not rows:
        return ctx.store.write(table, rows)
    columns = list(rows[0])
    kinds = [sql_type(rows[0][c]) for c in columns]
    if not bulk_ok(rows, columns, kinds):
        return ctx.store.write(table, rows)
    body = ", ".join(
        "("
        + ", ".join(literal(row[c], k) for c, k in zip(columns, kinds, strict=True))
        + ")"
        for row in rows
    )
    names = ", ".join(f'"{c}"' for c in columns)
    typed = ", ".join(
        f'CAST("{c}" AS {k}) AS "{c}"' for c, k in zip(columns, kinds, strict=True)
    )
    try:
        return ctx.store.write_query(
            table, f"SELECT {typed} FROM (VALUES {body}) AS t({names})"
        )
    except StoreError:
        # The store refuses some text inside a query (for example a semicolon in a
        # note); the normal write takes any value.
        return ctx.store.write(table, rows)


def month_key(day: dt.date) -> str:
    return f"{day.year}-{day.month:02d}"


def months_between(start: dt.date, end: dt.date) -> list[str]:
    out: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        out.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def window_months(ctx: BlockContext) -> list[str] | None:
    """The 12 full months before the as_of month, or None to use every visit month."""
    as_of = ctx.store.meta.get("as_of_date")
    if not as_of:
        return None
    day = dt.date.fromisoformat(str(as_of))
    last = dt.date(day.year, day.month, 1) - dt.timedelta(days=1)
    first_year, first_month = (
        (last.year, last.month + 1) if last.month < 12 else (last.year + 1, 1)
    )
    first = dt.date(first_year - 1, first_month, 1)
    return months_between(first, last)


def shows(terms: EffectiveTerms, visit: dict[str, Any], flag: NoteFlag | None) -> bool:
    if terms.mechanic == "display":
        return visit["display_present"] is True and not (flag and flag.denies_display)
    if terms.mechanic == "price_cut":
        return visit["promo_price_seen"] is True and not (flag and flag.denies_price)
    share = visit["shelf_share_pct"]
    assert terms.shelf_share_pct is not None
    return share is not None and float(share) >= terms.shelf_share_pct


def store_complies(shown: int, out_of_stock: int, visits: int) -> bool:
    return visits > 0 and shown * 2 > visits and out_of_stock * 2 <= visits


def store_row(
    terms: EffectiveTerms,
    month: str,
    store: str,
    visits: list[dict[str, Any]],
    flags: dict[str, NoteFlag],
) -> dict[str, Any]:
    k = len(visits)
    shown = sum(1 for v in visits if shows(terms, v, flags.get(v["visit_id"])))
    oos = sum(1 for v in visits if v["out_of_stock"] is True)
    complies = store_complies(shown, oos, k)
    overrides: list[str] = []
    quotes: list[str] = []
    alt_shown = shown
    if terms.mechanic != "shelf_placement":
        for v in visits:
            flag = flags.get(v["visit_id"])
            if flag is None:
                continue
            ticked = (
                v["display_present"] is True
                if terms.mechanic == "display"
                else v["promo_price_seen"] is True
            )
            denied = (
                flag.denies_display
                if terms.mechanic == "display"
                else flag.denies_price
            )
            if ticked and denied:
                overrides.append(v["visit_id"])
                if flag.quote:
                    quotes.append(flag.quote)
            elif ticked and flag.unclear and not denied:
                alt_shown -= 1  # read the doubtful note as a denial
    unclear = store_complies(alt_shown, oos, k) != complies
    return {
        "agreement_id": terms.agreement_id,
        "month": month,
        "store_id": store,
        "visits": k,
        "mechanic_shown": shown,
        "out_of_stock": oos,
        "complies": complies,
        "visit_ids": "|".join(v["visit_id"] for v in visits),
        "override_visit_ids": "|".join(overrides),
        "note_quote": quotes[0] if quotes else None,
        "note_unclear": unclear,
    }


def empty_table(ctx: BlockContext, table: str, columns: str) -> int:
    """Create a table with no rows (write() cannot, it has no row to read types from)."""
    return ctx.store.write_query(table, f"SELECT {columns} WHERE false")


class ComputeComplianceKpis(
    Block[ComputeComplianceKpisInput, ComputeComplianceKpisOutput]
):
    name = "compute_compliance_kpis"
    input_model = ComputeComplianceKpisInput
    output_model = ComputeComplianceKpisOutput
    settings_model = ComputeComplianceKpisSettings

    def run(
        self, inputs: ComputeComplianceKpisInput, ctx: BlockContext
    ) -> BlockResult[ComputeComplianceKpisOutput]:
        settings = ComputeComplianceKpisSettings.model_validate(ctx.settings)
        flags = {f.visit_id: f for f in inputs.note_flags}
        by_visit: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for v in ctx.store.query(
            "SELECT visit_id, store_id, month, display_present, shelf_share_pct, "
            "promo_price_seen, out_of_stock FROM clean.visits ORDER BY visit_id"
        ):
            by_visit[(str(v["store_id"]), str(v["month"]))].append(v)
        window = window_months(ctx)
        if window is None:
            window = sorted({m for _, m in by_visit})
        store_rows: list[dict[str, Any]] = []
        agreement_rows: list[dict[str, Any]] = []
        for terms in sorted(inputs.agreements, key=lambda a: a.agreement_id):
            stores = sorted(set(terms.stores))
            for month in months_between(terms.start, terms.end):
                if month not in window:
                    continue
                rows = [
                    store_row(terms, month, s, by_visit.get((s, month), []), flags)
                    for s in stores
                ]
                store_rows.extend(rows)
                visited = sum(1 for r in rows if r["visits"] > 0)
                complying = sum(1 for r in rows if r["complies"])
                agreement_rows.append(
                    {
                        "agreement_id": terms.agreement_id,
                        "month": month,
                        "stores_in_scope": len(stores),
                        "stores_visited": visited,
                        "stores_complying": complying,
                        "compliance_rate": complying / visited if visited else 0.0,
                        "threshold_pct": terms.threshold_pct,
                        "enough_visits": visited * 2 >= len(stores),
                    }
                )
        tables: dict[str, int] = {}
        if store_rows:
            tables["store_month_compliance"] = write_rows(
                ctx, "kpi.store_month_compliance", store_rows, bulk=settings.bulk_write
            )
            tables["agreement_month_compliance"] = write_rows(
                ctx,
                "kpi.agreement_month_compliance",
                agreement_rows,
                bulk=settings.bulk_write,
            )
        else:
            tables["store_month_compliance"] = empty_table(
                ctx,
                "kpi.store_month_compliance",
                "CAST(NULL AS VARCHAR) AS agreement_id, CAST(NULL AS VARCHAR) AS month, "
                "CAST(NULL AS VARCHAR) AS store_id, CAST(NULL AS BIGINT) AS visits, "
                "CAST(NULL AS BIGINT) AS mechanic_shown, CAST(NULL AS BIGINT) AS out_of_stock, "
                "CAST(NULL AS BOOLEAN) AS complies, CAST(NULL AS VARCHAR) AS visit_ids, "
                "CAST(NULL AS VARCHAR) AS override_visit_ids, "
                "CAST(NULL AS VARCHAR) AS note_quote, CAST(NULL AS BOOLEAN) AS note_unclear",
            )
            tables["agreement_month_compliance"] = empty_table(
                ctx,
                "kpi.agreement_month_compliance",
                "CAST(NULL AS VARCHAR) AS agreement_id, CAST(NULL AS VARCHAR) AS month, "
                "CAST(NULL AS BIGINT) AS stores_in_scope, CAST(NULL AS BIGINT) AS stores_visited, "
                "CAST(NULL AS BIGINT) AS stores_complying, CAST(NULL AS DOUBLE) AS compliance_rate, "
                "CAST(NULL AS DOUBLE) AS threshold_pct, CAST(NULL AS BOOLEAN) AS enough_visits",
            )
        tables["promo_sales_lift"] = self._sales_lift(ctx, inputs, settings)
        summary = (
            f"{tables['store_month_compliance']} store-months and "
            f"{tables['agreement_month_compliance']} agreement-months of compliance "
            f"for {len(inputs.agreements)} agreements; "
            f"{sum(1 for r in store_rows if r['override_visit_ids'])} store-months "
            "changed by notes"
        )
        ctx.note(summary)
        return ctx.result(ComputeComplianceKpisOutput(tables=tables, summary=summary))

    @staticmethod
    def _sales_lift(
        ctx: BlockContext,
        inputs: ComputeComplianceKpisInput,
        settings: ComputeComplianceKpisSettings,
    ) -> int:
        scope = [
            {
                "agreement_id": a.agreement_id,
                "store_id": s,
                "product_id": p,
                "start_date": a.start,
                "end_date": a.end,
            }
            for a in inputs.agreements
            for s in sorted(set(a.stores))
            for p in sorted(set(a.products))
        ]
        if not settings.include_sales_lift or not scope:
            return empty_table(
                ctx,
                "kpi.promo_sales_lift",
                "CAST(NULL AS VARCHAR) AS agreement_id, CAST(NULL AS DATE) AS week, "
                "CAST(NULL AS BIGINT) AS units, CAST(NULL AS DOUBLE) AS baseline_units, "
                "CAST(NULL AS DOUBLE) AS lift_pct",
            )
        write_rows(ctx, "kpi.agreement_scope", scope, bulk=settings.bulk_write)
        return ctx.store.write_query(
            "kpi.promo_sales_lift",
            """
            WITH weekly AS (
                SELECT sc.agreement_id, sc.start_date, sc.end_date, s.week,
                       SUM(s.units) AS units
                FROM clean.sales_weekly s
                JOIN kpi.agreement_scope sc
                  ON s.store_id = sc.store_id AND s.product_id = sc.product_id
                GROUP BY 1, 2, 3, 4
            ),
            base AS (
                SELECT agreement_id, AVG(units) AS baseline_units
                FROM weekly WHERE week < start_date GROUP BY 1
            )
            SELECT w.agreement_id, w.week, w.units, b.baseline_units,
                   CASE WHEN b.baseline_units > 0
                        THEN (w.units - b.baseline_units) / b.baseline_units * 100
                   END AS lift_pct
            FROM weekly w LEFT JOIN base b USING (agreement_id)
            WHERE w.week BETWEEN w.start_date AND w.end_date
            ORDER BY w.agreement_id, w.week
            """,
        )
