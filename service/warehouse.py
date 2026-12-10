"""The warehouse: a second PostgreSQL database that keeps what each run built.

One set of schemas per dataset, named after it (dataset "out" gives ds_out_raw, ds_out_clean,
ds_out_kpi and ds_out_semantic):

  raw       the data as it arrived, one table per CSV
  clean     the checked, typed tables the blocks built
  kpi       the KPI tables: the compliance figures, the ledger, and one table per approved KPI
  semantic  one view per described table, built from the semantic layer

A run's tables are copied here from the run's in-memory DuckDB store when the run ends
(`sync`), in one transaction, so a reader never sees half of a run. Nothing here is needed to
run the pipeline: with no warehouse configured every call says so and does nothing.

Only trusted identifiers reach SQL: schema names are built from a slug of the dataset name,
table and column names come from the store and are checked against a strict pattern.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, text

from contract.store import Store

logger = logging.getLogger("shelfguard.warehouse")
LAYERS = ("raw", "clean", "kpi", "semantic")
IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
BATCH = 5000


class WarehouseError(RuntimeError):
    pass


def slug(dataset_name: str) -> str:
    """ds_<name> with only a-z, 0-9 and _ (so it is safe as a schema name)."""
    body = re.sub(r"[^a-z0-9]+", "_", dataset_name.lower()).strip("_") or "data"
    return f"ds_{body}"[:40]


def schema(dataset: str, layer: str) -> str:
    if layer not in LAYERS:
        raise WarehouseError(f"no layer {layer!r}")
    return f"{slug(dataset)}_{layer}"


def ident(name: str) -> str:
    fixed = re.sub(r"[^a-z0-9_]", "_", str(name).lower())
    fixed = fixed if re.match(r"[a-z_]", fixed) else f"_{fixed}"
    if not IDENT.match(fixed):
        raise WarehouseError(f"cannot use {name!r} as a name")
    return f'"{fixed}"'


def pg_type(duck: str) -> str:
    kind = duck.upper()
    if kind.startswith("DECIMAL"):
        return kind.replace("DECIMAL", "numeric")
    for prefix, out in (
        ("BIGINT", "bigint"),
        ("HUGEINT", "numeric"),
        ("INTEGER", "integer"),
        ("SMALLINT", "smallint"),
        ("TINYINT", "smallint"),
        ("DOUBLE", "double precision"),
        ("FLOAT", "double precision"),
        ("REAL", "double precision"),
        ("BOOLEAN", "boolean"),
        ("DATE", "date"),
        ("TIMESTAMP", "timestamp"),
    ):
        if kind.startswith(prefix):
            return out
    return "text"


@dataclass(frozen=True)
class SyncResult:
    dataset: str
    tables: int
    rows: int
    views: int
    skipped: tuple[str, ...] = ()

    def line(self) -> str:
        text = (
            f"Warehouse: {self.tables} tables ({self.rows:,} rows) and {self.views} "
            f"semantic views written for {self.dataset}"
        )
        if self.skipped:
            text += f"; skipped {len(self.skipped)}: " + "; ".join(self.skipped)[:300]
        return text


class Warehouse:
    def __init__(self, url: str) -> None:
        self.url = url
        self.engine: Engine | None = (
            create_engine(url, pool_pre_ping=True) if url else None
        )

    @property
    def configured(self) -> bool:
        return self.engine is not None

    def _need(self) -> Engine:
        if self.engine is None:
            raise WarehouseError(
                "the warehouse is not configured (WAREHOUSE_DATABASE_URL)"
            )
        return self.engine

    def close(self) -> None:
        if self.engine is not None:
            self.engine.dispose()

    def status(self) -> dict[str, Any]:
        if self.engine is None:
            return {
                "connected": False,
                "detail": "Not configured. Run `make warehouse-db`, then restart the service.",
            }
        try:
            with self.engine.connect() as conn:
                name = conn.execute(text("select current_database()")).scalar()
                schemas = [
                    r[0]
                    for r in conn.execute(
                        text(
                            "select schema_name from information_schema.schemata "
                            "where schema_name like 'ds\\_%' order by 1"
                        )
                    )
                ]
            datasets = sorted({s.rsplit("_", 1)[0] for s in schemas})
            return {
                "connected": True,
                "detail": f"Database {name}",
                "datasets": datasets,
            }
        except Exception as exc:
            return {
                "connected": False,
                "detail": f"Cannot connect: {type(exc).__name__}",
            }

    def init(self) -> None:
        with self._need().begin() as conn:
            conn.execute(
                text(
                    "create table if not exists public.sync_log ("
                    "id serial primary key, dataset text not null, run_id integer, "
                    "at timestamptz not null default now(), tables integer not null, "
                    "rows bigint not null)"
                )
            )

    # --- writing -----------------------------------------------------------------------

    def sync(
        self,
        dataset: str,
        store: Store,
        *,
        run_id: int | None = None,
        semantic: dict[str, Any] | None = None,
        partial: bool = False,
    ) -> SyncResult:
        """Write the run's tables, in one transaction.

        A whole run replaces the dataset's schemas, so nothing from an older run is left behind.
        A partial run (it stopped after some step) only refreshes the tables it built and leaves
        the others, so a quick run never removes what a full run made."""
        engine = self._need()
        tables = [t for t in store.tables() if t.split(".", 1)[0] in LAYERS]
        total = 0
        with engine.begin() as conn:
            for layer in LAYERS:
                name = schema(dataset, layer)
                if partial:
                    conn.execute(text(f"create schema if not exists {name}"))
                    continue
                conn.execute(text(f"drop schema if exists {name} cascade"))
                conn.execute(text(f"create schema {name}"))
            raw_conn = conn.connection.driver_connection
            assert raw_conn is not None
            skipped: list[str] = []
            kept = 0
            for table in tables:
                # One table that cannot be copied must not undo the others: a savepoint each
                try:
                    with conn.begin_nested():
                        if partial:
                            layer, name = table.split(".", 1)
                            conn.execute(
                                text(
                                    "drop table if exists "
                                    f"{schema(dataset, layer)}.{ident(name)} cascade"
                                )
                            )
                        total += self._copy_table(raw_conn, dataset, store, table)
                    kept += 1
                except Exception as exc:
                    logger.warning("warehouse skipped %s: %s", table, exc)
                    skipped.append(f"{table} ({type(exc).__name__})")
            views = self._semantic_views(conn, dataset, semantic or {})
            conn.execute(
                text(
                    "insert into public.sync_log (dataset, run_id, tables, rows) "
                    "values (:d, :r, :t, :n)"
                ),
                {"d": slug(dataset), "r": run_id, "t": kept, "n": total},
            )
        return SyncResult(slug(dataset), kept, total, views, tuple(skipped))

    def _copy_table(self, raw_conn: Any, dataset: str, store: Store, table: str) -> int:
        layer, name = table.split(".", 1)
        target = f"{schema(dataset, layer)}.{ident(name)}"
        columns = store.query(f"DESCRIBE {table}")
        names = [str(c["column_name"]) for c in columns]
        ddl = ", ".join(
            f"{ident(c['column_name'])} {pg_type(str(c['column_type']))}"
            for c in columns
        )
        with raw_conn.cursor() as cur:
            cur.execute(f"create table {target} ({ddl})")
            rows = store.query(f"SELECT * FROM {table}")
            if not rows:
                return 0
            marks = ", ".join(ident(n) for n in names)
            with cur.copy(f"copy {target} ({marks}) from stdin") as copy:
                for row in rows:
                    copy.write_row([_cell(row[n]) for n in names])
        return len(rows)

    def _semantic_views(self, conn: Any, dataset: str, semantic: dict[str, Any]) -> int:
        made = 0
        target = schema(dataset, "semantic")
        for entity in semantic.get("entities", []):
            layer, _, table = str(entity.get("table", "")).partition(".")
            if layer not in ("clean", "kpi") or not IDENT.match(table):
                continue
            cols = [
                c["name"]
                for c in entity.get("columns", [])
                if IDENT.match(str(c["name"]))
            ]
            name = str(entity.get("name", ""))
            if not cols or not IDENT.match(name):
                continue
            select = ", ".join(ident(c) for c in cols)
            conn.execute(text(f"drop view if exists {target}.{ident(name)}"))
            conn.execute(
                text(
                    f"create view {target}.{ident(name)} as select {select} "
                    f"from {schema(dataset, layer)}.{ident(table)}"
                )
            )
            comment = str(entity.get("description", "")).replace("'", "''")[:500]
            if comment:
                conn.execute(
                    text(f"comment on view {target}.{ident(name)} is '{comment}'")
                )
            made += 1
        return made

    # --- reading -----------------------------------------------------------------------

    def catalog(self, dataset: str) -> list[dict[str, Any]]:
        """Every table of the dataset with its columns and row count."""
        engine = self._need()
        prefix = slug(dataset)
        found: list[dict[str, Any]] = []
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "select table_schema, table_name, column_name, data_type "
                    "from information_schema.columns where table_schema like :p "
                    "order by table_schema, table_name, ordinal_position"
                ),
                {"p": f"{prefix}\\_%"},
            ).all()
            tables: dict[tuple[str, str], list[dict[str, str]]] = {}
            for sch, tab, col, typ in rows:
                tables.setdefault((sch, tab), []).append({"name": col, "type": typ})
            for (sch, tab), cols in tables.items():
                layer = sch.removeprefix(f"{prefix}_")
                if layer not in LAYERS:
                    continue
                count = conn.execute(
                    text(f'select count(*) from {sch}."{tab}"')
                ).scalar()
                found.append(
                    {
                        "layer": layer,
                        "table": tab,
                        "schema": sch,
                        "rows": int(count or 0),
                        "columns": cols,
                    }
                )
        order = {name: i for i, name in enumerate(LAYERS)}
        return sorted(found, key=lambda t: (order[t["layer"]], t["table"]))

    def query(self, dataset: str, sql: str, limit: int = 100) -> list[dict[str, Any]]:
        """Run one read-only SELECT over the dataset. `raw.`, `clean.`, `kpi.` and `semantic.`
        mean the dataset's own schemas. Read-only is enforced by the database itself."""
        engine = self._need()
        statement = sql.strip().rstrip(";")
        if ";" in statement or statement.split(None, 1)[0].lower() not in (
            "select",
            "with",
        ):
            raise WarehouseError("one SELECT statement only")
        for layer in LAYERS:
            statement = re.sub(
                rf"\b{layer}\.", f"{schema(dataset, layer)}.", statement, flags=re.I
            )
        with engine.connect() as conn:
            conn.execute(text("set transaction read only"))
            result = conn.execute(
                text(f"select * from ({statement}) q limit {int(limit)}")
            )
            return [dict(r._mapping) for r in result]

    def last_sync(self, dataset: str) -> dict[str, Any] | None:
        engine = self._need()
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "select run_id, at, tables, rows from public.sync_log "
                    "where dataset = :d order by id desc limit 1"
                ),
                {"d": slug(dataset)},
            ).first()
        if row is None:
            return None
        return {
            "runId": row[0],
            "at": row[1].isoformat(),
            "tables": row[2],
            "rows": row[3],
        }


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Iterable) and not isinstance(value, bytes | bytearray):
        return str(list(value))
    return (
        value
        if hasattr(value, "isoformat") or hasattr(value, "as_tuple")
        else str(value)
    )
