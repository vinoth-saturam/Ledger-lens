/*
 * Configure → Data source. The way the data travels, as a flow you can click:
 *   data folder → raw → clean → KPI → quality checks → reports
 * A layer lists its tables; a table opens in full: its columns with types, and its rows, page by page. The quality
 * checks are made on the finished tables (service/quality.py, `finished`), so they come after the KPIs and before the
 * reports. A report, picked, draws only its own path from the raw tables (service/lineage.py).
 *
 * The Business map needs neither the warehouse nor Neo4j: it is drawn from the app's own
 * records, Business Areas → Subject Areas → KPIs → the tables they read, so the graph view
 * always has something to show.
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { ApiError } from "@/lib/backend";
import { insightsApi, type AreaTree, type GraphOverview, type Kpi, type ReportSource, type TablePage, type WarehouseCatalog, type WarehouseTable } from "@/lib/insights";
import { OpenAll, QualitySteps, type Check } from "./DataQuality";
import { QualdoLine } from "./Qualdo";
import { ForceGraph, type GGroup, type GLink, type GNode } from "./ForceGraph";

const LAYERS = ["raw", "clean", "kpi"] as const;
/** As a reader says them: "Kpi" is not a word */
const LAYER_NAME: Record<string, string> = { raw: "Raw", clean: "Clean", kpi: "KPI" };
const LAYER_TEXT: Record<string, string> = {
  raw: "As the files came in",
  clean: "Checked and joined",
  kpi: "The business measures",
};
const LAYER_COLOR: Record<string, string> = { raw: "#b45309", clean: "#2563eb", kpi: "#0f766e" };
const PAGE = 25;
type Shown = WarehouseTable & { layer: (typeof LAYERS)[number] };
const shownOnly = (tables: WarehouseTable[]) => tables.filter((t): t is Shown => (LAYERS as readonly string[]).includes(t.layer));
const n = (v: number) => v.toLocaleString("en-IN");

type Dataset = { name: string; asOf: string; rows: Record<string, number> };
type Pick = "source" | (typeof LAYERS)[number] | "quality" | "reports";

function useWarehouse() {
  const [data, setData] = useState<WarehouseCatalog | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    setError("");
    insightsApi.warehouse().then(setData, (e) => setError(e instanceof ApiError ? e.message : "Could not read the warehouse"));
  }, []);
  useEffect(load, [load]);
  return { data, error, load };
}

/* ---------- one table, in full ---------- */

function TableViewer({ table, siblings, onOpen }: { table: WarehouseTable; siblings: Shown[]; onOpen: (t: Shown) => void }) {
  const [tab, setTab] = useState<"rows" | "columns">("rows");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<TablePage | null>(null);
  const [error, setError] = useState("");
  const key = `${table.layer}.${table.table}`;
  useEffect(() => setOffset(0), [key]);
  useEffect(() => {
    setError("");
    setPage(null);
    insightsApi.tablePage(key, offset, PAGE, true).then(setPage, (e) => setError(e instanceof ApiError ? e.message : "Could not read the table"));
  }, [key, offset]);
  const cols = table.columns.map((c) => c.name);
  const last = page ? Math.min(offset + PAGE, page.total) : 0;
  return (
    <div className="ds-table">
      <div className="ds-table__head">
        <div>
          <h3 className="ds-table__name">{key}</h3>
          <span className="muted small">{`${n(table.rows)} rows · ${cols.length} columns`}</span>
        </div>
        <SegmentedControl
          size="sm"
          aria-label="What to show"
          value={tab}
          onChange={setTab}
          options={[{ value: "rows", label: "Rows" }, { value: "columns", label: "Columns", count: cols.length }]}
        />
      </div>
      {siblings.length > 1 && (
        <p className="ds-table__same small">
          <span className="muted">Same data in</span>
          {siblings.filter((s) => s.layer !== table.layer).map((s) => (
            <button key={s.layer} type="button" className="ds-chip" onClick={() => onOpen(s)}>{s.layer}</button>
          ))}
        </p>
      )}
      {error && <p className="small runs__err" role="alert">{error}</p>}
      {tab === "columns" && (
        <div className="ds-grid">
          <table>
            <thead><tr><th>#</th><th>Column</th><th>Type</th></tr></thead>
            <tbody>
              {table.columns.map((c, i) => (
                <tr key={c.name}><td className="muted">{i + 1}</td><td>{c.name}</td><td className="muted">{c.type}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tab === "rows" && (
        <>
          <div className="ds-grid">
            <table>
              <thead><tr><th>#</th>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
              <tbody>
                {!page && !error && <tr><td colSpan={cols.length + 1} className="muted">Loading…</td></tr>}
                {page?.rows.map((r, i) => (
                  <tr key={i}>
                    <td className="muted">{offset + i + 1}</td>
                    {cols.map((c) => {
                      const v = r[c];
                      const text = v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
                      return <td key={c} title={text}>{text === "" ? <span className="muted">–</span> : text}</td>;
                    })}
                  </tr>
                ))}
                {page && page.rows.length === 0 && <tr><td colSpan={cols.length + 1} className="muted">No rows.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="ds-pager">
            <span className="muted small">{page ? `${n(Math.min(offset + 1, page.total))}–${n(last)} of ${n(page.total)}` : ""}</span>
            <Button size="sm" variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</Button>
            <Button size="sm" variant="secondary" disabled={!page || last >= page.total} onClick={() => setOffset(offset + PAGE)}>Next</Button>
          </div>
        </>
      )}
    </div>
  );
}

/* ---------- the flow ---------- */

/** The checks on the finished tables, and the reports with what stands behind them */
function useFinished() {
  const [quality, setQuality] = useState<{ connected: boolean; passed: number; checks: Check[] } | null>(null);
  const [reports, setReports] = useState<ReportSource[] | null>(null);
  const [errors, setErrors] = useState({ quality: "", reports: "" });
  const loadQuality = useCallback(() => {
    setErrors((e) => ({ ...e, quality: "" }));
    setQuality(null);
    insightsApi.warehouseQuality().then(setQuality, (e) => setErrors((x) => ({ ...x, quality: e instanceof ApiError ? e.message : "Could not check the tables" })));
  }, []);
  useEffect(() => {
    loadQuality();
    insightsApi.reportSources().then((r) => setReports(r.reports), (e) => setErrors((x) => ({ ...x, reports: e instanceof ApiError ? e.message : "Could not list the reports" })));
  }, [loadQuality]);
  return { quality, reports, errors, loadQuality };
}

const QUALITY_COLOR = "#7c3aed";
const REPORT_COLOR = "#be185d";
const when = (at: string | null) => (at ? new Date(at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "");

/** `onQuality`: goes to the checks on the files, the Data quality part of the page */
/** `canvasDataset`: what the open use case reads, when that is not the active dataset */
export function DataSourceView({ dataset, canvasDataset, onQuality }: { dataset: Dataset | null; canvasDataset?: string; onQuality: () => void }) {
  const { data, error, load } = useWarehouse();
  const { quality, reports, errors, loadQuality } = useFinished();
  const [pick, setPick] = useState<Pick>("source");
  const [open, setOpen] = useState<Shown | null>(null);
  const [stepsOpen, setStepsOpen] = useState<Record<string, boolean>>({});
  const [reportId, setReportId] = useState<string | null>(null);
  const report = pick === "reports" ? (reports?.find((r) => r.id === reportId) ?? null) : null;
  const tables = shownOnly(data?.tables ?? []);
  const inLayer = (l: string) => tables.filter((t) => t.layer === l);
  const node = (id: Pick, title: string, line: string, tone?: string) => (
    <button type="button" className="ds-node" aria-pressed={pick === id} data-on={pick === id || undefined} style={tone ? ({ "--ds-tone": tone } as React.CSSProperties) : undefined} onClick={() => { setPick(id); setOpen(null); }}>
      <span className="ds-node__title">{title}</span>
      <span className="ds-node__line">{line}</span>
    </button>
  );
  const arrow = <span className="ds-arrow" aria-hidden>→</span>;
  const files = dataset ? Object.entries(dataset.rows) : [];
  const made = reports?.filter((r) => r.lastRun) ?? [];
  const built = !!quality?.checks.some((c) => c.state !== "skipped");
  const qualityLine = errors.quality ? "Could not be checked" : !quality ? "Checking…" : !quality.connected ? "Needs the warehouse" : built ? `${quality.passed} of ${quality.checks.length} passed on the finished tables` : "Nothing built yet";

  return (
    <div className="ds">
      {error && <p className="small runs__err" role="alert">{error} <Button size="sm" variant="ghost" onClick={load}>Try again</Button></p>}
      {data && !data.connected && <p className="muted small">The warehouse is not connected: run <code>make infra-up</code> and restart the service. The files of the active dataset are shown below.</p>}
      {canvasDataset && <p className="ds-note small">This part shows the active dataset, <strong>{dataset?.name}</strong>. The use case you have open reads <strong>{canvasDataset}</strong> instead, through the Upload file card on its canvas, so its KPIs and reports there are different.</p>}
      <div className="ds-flow" role="group" aria-label="How the data flows">
        {node("source", "Data source", dataset ? `${dataset.name} · ${files.length} files` : "No data folder")}
        {LAYERS.map((l) => (
          <span key={l} className="ds-flow__step">
            {arrow}
            {node(l, LAYER_NAME[l], data?.connected ? `${inLayer(l).length} tables · ${LAYER_TEXT[l]}` : LAYER_TEXT[l], LAYER_COLOR[l])}
          </span>
        ))}
        {arrow}
        {node("quality", "Quality checks", qualityLine, QUALITY_COLOR)}
        {arrow}
        {node("reports", "Reports", reports ? `${made.length} of ${reports.length} ready to read` : errors.reports ? "Could not be listed" : "Loading…", REPORT_COLOR)}
      </div>

      {pick === "source" && (
        <div className="ds-panel">
          <p className="small">{dataset ? `The data folder the runs read, as of ${dataset.asOf}. Its files become the raw tables.` : "No dataset is active."}</p>
          <div className="ds-cards">
            {files.map(([name, rows]) => {
              const raw = inLayer("raw").find((t) => t.table === name);
              return (
                <button key={name} type="button" className="ds-card" disabled={!raw} onClick={() => { if (raw) { setPick("raw"); setOpen(raw); } }}>
                  <span className="ds-card__name">{name}</span>
                  <span className="muted small">{`${n(rows)} ${name === "agreements" ? "files" : "rows"}`}</span>
                  {raw && <span className="small ds-card__go">Open raw table →</span>}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {(LAYERS as readonly string[]).includes(pick) && (
        <div className="ds-panel">
          <p className="small">{`${LAYER_TEXT[pick]}. ${inLayer(pick).length} tables. Click one to see it in full.`}</p>
          <div className="ds-cards">
            {inLayer(pick).map((t) => (
              <button key={t.table} type="button" className="ds-card" data-on={open?.table === t.table || undefined} onClick={() => setOpen(t)}>
                <span className="ds-card__name">{t.table}</span>
                <span className="muted small">{`${n(t.rows)} rows · ${t.columns.length} columns`}</span>
              </button>
            ))}
            {data?.connected && inLayer(pick).length === 0 && <p className="muted small">Nothing in this layer yet: run the flow once.</p>}
          </div>
          {open && <TableViewer table={open} siblings={tables.filter((t) => t.table === open.table)} onOpen={(t) => { setPick(t.layer); setOpen(t); }} />}
        </div>
      )}

      {pick === "quality" && (
        <div className="ds-panel">
          <div className="ds-panel__head">
            <p className="small">After every transformation, and before a report reads them: do the raw, clean and KPI tables of the last run hold together?</p>
            <span className="ds-panel__go">
              {quality && built && <OpenAll checks={quality.checks} opened={stepsOpen} onAll={setStepsOpen} />}
              <Button size="sm" variant="ghost" onClick={onQuality}>Checks on the files</Button>
              <Button size="sm" variant="secondary" disabled={!quality && !errors.quality} onClick={loadQuality}>Check again</Button>
            </span>
          </div>
          {errors.quality ? (
            <p className="small runs__err" role="alert">{errors.quality}</p>
          ) : !quality ? (
            <p className="muted small" role="status">Checking the tables…</p>
          ) : !quality.connected ? (
            <p className="muted small">These checks read the warehouse, which is not connected.</p>
          ) : built ? (
            <QualitySteps checks={quality.checks} opened={stepsOpen} onOpen={(id, on) => setStepsOpen((o) => ({ ...o, [id]: on }))} />
          ) : (
            <p className="muted small">No run has built tables for this dataset yet: run the flow once.</p>
          )}
          <QualdoLine />
        </div>
      )}

      {pick === "reports" && (
        <div className="ds-panel">
          <p className="small">Pick a report: the graph below then shows only the tables and KPIs it is made from.</p>
          {errors.reports && <p className="small runs__err" role="alert">{errors.reports}</p>}
          <div className="ds-cards">
            {[...made, ...(reports ?? []).filter((r) => !r.lastRun)].map((r) => (
              <button key={r.id} type="button" className="ds-card" aria-pressed={r.id === report?.id} data-on={r.id === report?.id || undefined} data-idle={!r.lastRun || undefined} onClick={() => setReportId(r.id === report?.id ? null : r.id)}>
                <span className="ds-card__name">{r.title}</span>
                <span className="muted small">{r.subject === r.title ? r.area : r.subject}</span>
                <span className="muted small">{r.lastRun ? `Run ${r.lastRun.id}${r.lastRun.at ? ` · ${when(r.lastRun.at)}` : ""}` : "Not run on this data yet"}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      <section className="ds-graph" aria-label="How the tables link">
        <div className="ds-panel__head">
          <h3>{report ? `What ${report.title} is made from` : "How the data links"}</h3>
          {report && <Button size="sm" variant="secondary" onClick={() => setReportId(null)}>Show the whole map</Button>}
        </div>
        {report ? <ReportMap key={report.id} report={report} tables={tables} /> : <GraphsView />}
      </section>
    </div>
  );
}

/* ---------- the graphs ---------- */

const TABLE_GROUPS: GGroup[] = LAYERS.map((l) => ({ id: l, label: LAYER_NAME[l], color: LAYER_COLOR[l] }));
const GRAPH_GROUPS: GGroup[] = [
  { id: "business", label: "Business Area", color: "#6d28d9", col: 0 },
  { id: "subject", label: "Subject Area", color: "#2563eb" },
  { id: "entity", label: "Entity type", color: "#0f766e", col: 2 },
  { id: "table", label: "Table", color: "#b45309" },
];

/** Tables as points: the same table through the layers, and a table pointing at the table its `x_id` column names */
function tableGraph(tables: Shown[]): { nodes: GNode[]; links: GLink[] } {
  const id = (t: WarehouseTable) => `${t.layer}.${t.table}`;
  const nodes = tables.map((t) => ({ id: id(t), label: t.table, group: t.layer, sub: `${n(t.rows)} rows` }));
  const links: GLink[] = [];
  const has = new Set(tables.map(id));
  for (const t of tables) {
    const next = LAYERS[LAYERS.indexOf(t.layer) + 1];
    if (next && has.has(`${next}.${t.table}`)) links.push({ from: id(t), to: `${next}.${t.table}`, label: "same data" });
    if (t.layer === "raw") continue;
    for (const c of t.columns) {
      if (!c.name.endsWith("_id")) continue;
      const stem = c.name.slice(0, -3);
      const dim = [`${stem}s`, `${stem}es`, stem].find((x) => x !== t.table && has.has(`${t.layer}.${x}`));
      if (dim) links.push({ from: id(t), to: `${t.layer}.${dim}`, label: c.name });
    }
  }
  return { nodes, links };
}

/** The Neo4j picture: entity types and how they relate, the tables behind them, the areas */
function neoGraph(o: GraphOverview): { nodes: GNode[]; links: GLink[] } {
  const nodes: GNode[] = [];
  const links: GLink[] = [];
  const have = new Set<string>();
  const add = (x: GNode) => {
    if (!have.has(x.id)) {
      have.add(x.id);
      nodes.push(x);
    }
  };
  const count = Object.fromEntries((o.nodes ?? []).map((x) => [x.type, x.n]));
  for (const e of o.ontology ?? []) {
    add({ id: `e:${e.name}`, label: e.name, group: "entity", sub: count[e.name] ? `${n(count[e.name])} in graph` : undefined });
    for (const t of e.tables) {
      add({ id: `t:${t}`, label: t, group: "table" });
      links.push({ from: `e:${e.name}`, to: `t:${t}`, label: "backed by" });
    }
  }
  for (const r of o.relations ?? []) if (have.has(`e:${r.from}`) && have.has(`e:${r.to}`)) links.push({ from: `e:${r.from}`, to: `e:${r.to}`, label: r.name });
  for (const a of o.areas ?? []) {
    add({ id: `b:${a.business}`, label: a.business, group: "business" });
    add({ id: `s:${a.key}`, label: a.subject, group: "subject" });
    links.push({ from: `b:${a.business}`, to: `s:${a.key}`, label: "has" });
  }
  return { nodes, links };
}

const MAP_GROUPS: GGroup[] = [
  { id: "business", label: "Business Area", color: "#6d28d9" },
  { id: "subject", label: "Subject Area", color: "#2563eb", col: 1 },
  { id: "kpi", label: "Approved KPI", color: "#0f766e" },
  { id: "suggested", label: "Suggested KPI", color: "#d97706", col: 2 },
  { id: "table", label: "Table", color: "#64748b", col: 3 },
];

/** The business map: who owns what, what is measured, and from which tables. From the app's own records */
function businessMap(areas: AreaTree, kpis: Kpi[]): { nodes: GNode[]; links: GLink[] } {
  const nodes: GNode[] = [];
  const links: GLink[] = [];
  const have = new Set<string>();
  const add = (x: GNode) => {
    if (!have.has(x.id)) {
      have.add(x.id);
      nodes.push(x);
    }
  };
  const table = (name: string) => {
    add({ id: `t:${name}`, label: name.replace(/^(clean|kpi|raw)\./, ""), group: "table", sub: name.split(".")[0] });
    return `t:${name}`;
  };
  for (const a of areas) {
    add({ id: `b:${a.key}`, label: a.name, group: "business", sub: `${a.subjects.length} Subject Areas` });
    for (const s of a.subjects) {
      const key = `${a.key}/${s.key}`;
      const mine = kpis.filter((k) => k.areaKey === key && k.status !== "rejected");
      add({ id: `s:${key}`, label: s.name, group: "subject", sub: `${mine.filter((k) => k.status === "approved").length} approved KPIs` });
      links.push({ from: `b:${a.key}`, to: `s:${key}`, label: "has" });
      for (const t of s.tables) links.push({ from: `s:${key}`, to: table(t), label: "uses" });
      for (const k of mine) {
        add({ id: `k:${k.id}`, label: k.name, group: k.status === "approved" ? "kpi" : "suggested", sub: k.status !== "approved" ? undefined : k.computed ? "has a value" : "no value yet" });
        links.push({ from: `s:${key}`, to: `k:${k.id}`, label: "measures" });
        for (const t of k.sources) links.push({ from: `k:${k.id}`, to: table(t), label: "reads" });
      }
    }
  }
  // A link to a table that is drawn twice (a Subject Area uses it, a KPI reads it) stays once
  const seen = new Set<string>();
  return { nodes, links: links.filter((l) => { const k = `${l.from}>${l.to}`; return !seen.has(k) && (seen.add(k), true); }) };
}

function useBusinessMap(on: boolean) {
  const [data, setData] = useState<{ areas: AreaTree; kpis: Kpi[] } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!on || data) return;
    Promise.all([insightsApi.areas(), insightsApi.activeKpis()]).then(
      ([a, k]) => setData({ areas: a.areas, kpis: k.kpis }),
      (e) => setError(e instanceof ApiError ? e.message : "Could not read the Business Areas"),
    );
  }, [on, data]);
  return { data, error };
}

const REPORT_GROUPS: GGroup[] = [
  { id: "raw", label: "Raw table", color: LAYER_COLOR.raw },
  { id: "clean", label: "Clean table", color: LAYER_COLOR.clean },
  { id: "kpi", label: "KPI table", color: LAYER_COLOR.kpi },
  { id: "derived", label: "Table built on KPIs", color: "#0891b2" },
  { id: "approved", label: "Approved KPI", color: "#d97706" },
  { id: "report", label: "Report", color: REPORT_COLOR },
];

/** One report's own path, in the order of the flow: raw → clean → KPI tables → approved KPIs → the report */
function reportGraph(r: ReportSource, kpis: Kpi[], tables: Shown[]): { nodes: GNode[]; links: GLink[] } {
  const rows = new Map(tables.map((t) => [`${t.layer}.${t.table}`, t.rows]));
  const mine = kpis.filter((k) => k.areaKey === r.areaKey && k.status === "approved");
  const links: GLink[] = [
    ...r.links,
    ...r.direct.map((t) => ({ from: t, to: r.id, label: "shown in" })),
    ...mine.flatMap((k) => [...k.sources.map((t) => ({ from: t, to: `k:${k.id}`, label: "measured from" })), { from: `k:${k.id}`, to: r.id, label: "shown in" }]),
  ];
  const names = [...new Set(links.flatMap((l) => [l.from, l.to]))].filter((x) => /^(raw|clean|kpi)\./.test(x)).sort();
  // A KPI table made from another one stands to its right, so the link between them can be seen
  const derived = new Set(r.links.filter((l) => l.from.startsWith("kpi.") && l.to.startsWith("kpi.")).map((l) => l.to));
  const nodes: GNode[] = [
    ...names.map((t) => {
      const [layer, name] = t.split(".");
      return { id: t, label: name, group: derived.has(t) ? "derived" : layer, sub: t === "raw.agreements" ? "files" : rows.has(t) ? `${n(rows.get(t) ?? 0)} rows` : undefined };
    }),
    ...mine.map((k) => ({ id: `k:${k.id}`, label: k.name, group: "approved" })),
    { id: r.id, label: r.title, group: "report", sub: r.subject === r.title ? undefined : r.subject },
  ];
  return { nodes, links };
}

function ReportMap({ report, tables }: { report: ReportSource; tables: Shown[] }) {
  const { data, error } = useBusinessMap(true);
  const g = useMemo(() => reportGraph(report, data?.kpis ?? [], tables), [report, data, tables]);
  return (
    <div className="ds">
      <p className="muted small">Left to right: the raw tables, what is made from them, and the report. Press a point to light up what it links to.</p>
      {error && <p className="small runs__err" role="alert">{error}</p>}
      <GraphSummary nodes={g.nodes} groups={REPORT_GROUPS} />
      <ForceGraph layout="columns" nodes={g.nodes} links={g.links} groups={REPORT_GROUPS} />
    </div>
  );
}

function GraphSummary({ nodes, groups }: { nodes: GNode[]; groups: GGroup[] }) {
  return (
    <ul className="ds-graphs__sum" aria-label="What the graph holds">
      {groups.map((g) => {
        const count = nodes.filter((x) => x.group === g.id).length;
        return count ? (
          <li key={g.id}>
            <span className="ds-graphs__dot" style={{ background: g.color }} aria-hidden />
            <strong>{count}</strong>
            <span className="muted small">{g.label}{count === 1 ? "" : "s"}</span>
          </li>
        ) : null;
      })}
    </ul>
  );
}

function GraphsView() {
  const { data } = useWarehouse();
  const [which, setWhich] = useState<"business" | "tables" | "neo4j">("business");
  const map = useBusinessMap(which === "business");
  const bg = useMemo(() => (map.data ? businessMap(map.data.areas, map.data.kpis) : { nodes: [], links: [] }), [map.data]);
  const [neo, setNeo] = useState<GraphOverview | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (which !== "neo4j" || neo) return;
    insightsApi.graphOverview().then(setNeo, (e) => setError(e instanceof ApiError ? e.message : "Could not read Neo4j"));
  }, [which, neo]);
  const tg = useMemo(() => tableGraph(shownOnly(data?.tables ?? [])), [data]);
  const ng = useMemo(() => (neo?.connected ? neoGraph(neo) : { nodes: [], links: [] }), [neo]);
  return (
    <div className="ds">
      <div className="ds-graphs__head">
        <SegmentedControl size="sm" aria-label="Which graph" value={which} onChange={setWhich} options={[{ value: "business", label: "Business map" }, { value: "tables", label: "Tables", count: tg.nodes.length || undefined }, { value: "neo4j", label: "Knowledge graph (Neo4j)" }]} />
        {which === "neo4j" && neo?.connected && (
          <span className="muted small">{(neo.kpis ?? []).map((k) => <Badge key={k.status}>{`${k.n} KPIs ${k.status}`}</Badge>)}</span>
        )}
      </div>
      {error && <p className="small runs__err" role="alert">{error}</p>}
      {which === "business" && (
        <>
          <p className="muted small">Business Areas, their Subject Areas, the KPIs each measures and the tables they read. Drag a node to move it; press one to light up what it links to.</p>
          {map.error ? (
            <p className="small runs__err" role="alert">{map.error}</p>
          ) : !map.data ? (
            <p className="muted small" role="status">Drawing the map…</p>
          ) : bg.nodes.length ? (
            <>
              <GraphSummary nodes={bg.nodes} groups={MAP_GROUPS} />
              <ForceGraph layout="columns" nodes={bg.nodes} links={bg.links} groups={MAP_GROUPS} />
            </>
          ) : (
            <p className="muted small">No Business Area yet. Add one from a canvas: pick a Business Area, then a Subject Area.</p>
          )}
        </>
      )}
      {which === "tables" && tg.nodes.length > 0 && <GraphSummary nodes={tg.nodes} groups={TABLE_GROUPS} />}
      {which === "tables" && (tg.nodes.length > 0 ? <ForceGraph nodes={tg.nodes} links={tg.links} groups={TABLE_GROUPS} /> : <p className="muted small">{data?.connected === false ? "The warehouse is not connected: run `make infra-up`." : "No tables yet."}</p>)}
      {which === "neo4j" && neo && !neo.connected && <p className="muted small">Neo4j is not connected: run `make infra-up` and restart the service.</p>}
      {which === "neo4j" && neo?.connected && (ng.nodes.length > 0 ? <ForceGraph nodes={ng.nodes} links={ng.links} groups={GRAPH_GROUPS} /> : <p className="muted small">The graph is empty: run the flow once.</p>)}
    </div>
  );
}
