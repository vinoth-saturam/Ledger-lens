/*
 * What this installation holds right now, as documents the Assistant can search: the KPIs (approved, suggested,
 * turned down) with their definitions and latest values, the reports of the Subject Area on screen, the latest run,
 * the cases held for a person, the datasets, the use cases, and what Configure and Monitor show.
 *
 * Everything here is read from the same service calls the screens make, so the Assistant quotes the numbers a person
 * can see. It never computes a business figure: it reads and repeats them. A call that fails leaves its documents
 * out; the Assistant then says it has nothing on that, rather than guessing.
 */
import { useEffect, useSyncExternalStore } from "react";

import { activity, api, onActivity } from "@/lib/backend";
import type { Graph } from "@/lib/flow";
import { rupees, when } from "@/lib/format";
import { insightsApi, type AreaTree, type InsightStatus, type Kpi } from "@/lib/insights";
import { reportOf } from "@/lib/report";
import type { Spec } from "@/lib/spec";
import { GUIDES } from "./guides";
import { buildIndex, type Doc, type Index, type PageId } from "./search";

/** The Subject Area on screen */
export type SubjectRef = { id: string; name: string; areaName: string; areaKey: string; custom?: boolean; problem?: string; tables?: string[] };

export type Scope = {
  where: PageId;
  useCase: number | null;
  subject: SubjectRef | null;
  spec: Spec | null;
  graph: Graph | null;
};

type ReportData = {
  id: string;
  title: string;
  source: string | null;
  stats: { label: string; value: number | null; type: string }[];
  sections: { id: string; title: string; text: string; columns: { key: string; label: string; type: string }[]; rows: Record<string, string | number | null>[] }[];
  note: string;
  empty: string;
};

export type Knowledge = {
  index: Index;
  /** What the service has for the canvas's Business Area and Subject Area(s) */
  kpis: Kpi[];
  status: InsightStatus | null;
  areas: AreaTree;
  reports: ReportData[];
  /** The run the report on screen comes from */
  runId: number | null;
  loadedAt: number;
};

/** Only the guides: for pages that have no live data to read, like the start screen */
export const NONE: Knowledge = { index: buildIndex(GUIDES), kpis: [], status: null, areas: [], reports: [], runId: null, loadedAt: 0 };

let current: Knowledge = NONE;
const listeners = new Set<() => void>();

export const knowledge = () => current;

function set(next: Knowledge) {
  current = next;
  listeners.forEach((l) => l());
}

export const useKnowledge = (): Knowledge =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => current,
  );

/* ---------- Saying numbers the way the screens do ---------- */

const num = (v: unknown) => (typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : String(v ?? "–"));
export const withUnit = (v: unknown, unit: string) => `${num(v)}${unit && unit !== "count" ? ` ${unit}` : ""}`;

function stat(v: number | null, type: string): string {
  if (v === null || v === undefined) return "–";
  if (type === "money") return rupees(v);
  if (type === "pct") return `${v.toLocaleString("en", { maximumFractionDigits: 1 })}%`;
  if (type === "time") return when(v);
  return v.toLocaleString("en-IN", { maximumFractionDigits: 1 });
}

/** Is this KPI's value from the run the report shows? (Approved KPIs are computed from the run after approval.) */
export function kpiState(k: Kpi, runId: number | null): "computed" | "stale" | "waiting" | "proposed" | "rejected" {
  if (k.status === "rejected") return "rejected";
  if (k.status === "proposed") return "proposed";
  if (!k.computed || k.value === null) return "waiting";
  return runId && k.computedRunId !== runId ? "stale" : "computed";
}

export function kpiValueText(k: Kpi, runId: number | null): string {
  const state = kpiState(k, runId);
  if (state === "rejected") return "Turned down, so it is not computed.";
  if (state === "proposed") return k.value === null ? "Suggested and not approved yet, so it is not computed in runs." : `Suggested, not approved yet. Its sample value is ${withUnit(k.value, k.unit)}; runs do not compute it until it is approved.`;
  if (state === "waiting") return "Approved, but not computed yet: run the flow again, because the first run after an approval is the first to compute it.";
  const head = k.rows > 1 ? `${k.rows.toLocaleString()} groups (${k.grain || "by group"})` : `Latest value ${withUnit(k.value, k.unit)}`;
  const rows = (k.sample as { label?: unknown; value?: unknown }[]).filter((r) => r && "value" in r).slice(-3);
  const tail = k.rows > 1 && rows.length ? `; latest rows: ${rows.map((r) => `${String(r.label ?? "")} ${withUnit(r.value, k.unit)}`).join(", ")}` : "";
  return `${head}${tail}${state === "stale" ? `, computed in run ${k.computedRunId}, not the latest run` : k.computedRunId ? `, computed in run ${k.computedRunId}` : ""}.`;
}

/* ---------- Documents ---------- */

const doc = (d: Doc): Doc => d;

function kpiDocs(kpis: Kpi[], runId: number | null): Doc[] {
  const out: Doc[] = kpis.map((k) =>
    doc({
      id: `kpi:${k.id}`,
      kind: "kpi",
      title: k.name,
      pages: ["report", "kpis"],
      tags: `kpi ${k.status} ${k.businessArea} ${k.subjectArea} value measure`,
      asOf: k.computedRunId ? `run ${k.computedRunId}` : undefined,
      text: [
        `${k.name} is a ${k.status} KPI of ${k.subjectArea} (${k.businessArea}).`,
        kpiValueText(k, runId),
        k.definition ? `Definition: ${k.definition}` : "",
        `Unit: ${k.unit || "count"}; ${k.direction ? `${k.direction} is better` : "no preferred direction"}${k.grain ? `; grain: ${k.grain}` : ""}.`,
        k.sources.length ? `Computed from ${k.sources.join(", ")}.` : "",
        k.rationale ? `Why it was suggested: ${k.rationale}` : "",
      ]
        .filter(Boolean)
        .join(" "),
      goto: [{ page: "kpis", label: "Open KPIs" }],
      follow: k.status === "proposed" ? ["How do I approve a KPI?"] : ["How are KPIs computed?"],
    }),
  );
  const by = (s: Kpi["status"]) => kpis.filter((k) => k.status === s);
  const names = (list: Kpi[]) => (list.length ? list.map((k) => k.name).join(", ") : "none");
  const groups = new Map<string, Kpi[]>();
  for (const k of kpis) groups.set(`${k.businessArea} / ${k.subjectArea}`, [...(groups.get(`${k.businessArea} / ${k.subjectArea}`) ?? []), k]);
  out.push(
    doc({
      id: "kpi:summary",
      kind: "kpi",
      title: "KPI availability",
      pages: ["report", "kpis"],
      tags: "kpis available how many approved suggested rejected waiting count list summary availability",
      text: kpis.length
        ? `${by("approved").length} approved, ${by("proposed").length} suggested and waiting for a decision, ${by("rejected").length} turned down. Approved: ${names(by("approved"))}. Suggested: ${names(by("proposed"))}.`
        : "No KPI exists yet for this Subject Area. Run the flow so the semantic layer and the KPI suggestions are built, then approve the ones you want.",
      points: [...groups].map(([area, list]) => `${area}: ${list.filter((k) => k.status === "approved").length} approved, ${list.filter((k) => k.status === "proposed").length} suggested`),
      goto: [{ page: "kpis", label: "Open KPIs" }],
      follow: ["How do I approve a KPI?", "How are KPIs computed?"],
    }),
  );
  return out;
}

function reportDocs(reports: ReportData[]): Doc[] {
  const out: Doc[] = [];
  for (const r of reports) {
    const figures = r.stats.map((s) => `${s.label}: ${stat(s.value, s.type)}`);
    out.push(
      doc({
        id: `report:${r.id}`,
        kind: "report",
        title: `${r.title} (live figures)`,
        pages: ["report"],
        tags: `${r.title} report figures numbers values`,
        asOf: r.source ?? undefined,
        text: [r.empty ? r.empty : figures.length ? `${r.title}: ${figures.join("; ")}.` : `${r.title} has no figures yet.`, r.note, r.source ? `Source: ${r.source}.` : ""].filter(Boolean).join(" "),
        points: r.sections.map((s) => `${s.title}: ${s.rows.length} row${s.rows.length === 1 ? "" : "s"}`),
      }),
    );
    for (const s of r.sections) {
      const cols = s.columns.slice(0, 4);
      const rows = s.rows.slice(0, 5).map((row) => cols.map((c) => `${c.label} ${typeof row[c.key] === "number" ? stat(row[c.key] as number, c.type) : (row[c.key] ?? "–")}`).join(", "));
      out.push(
        doc({
          id: `report:${r.id}:${s.id}`,
          kind: "report",
          title: `${r.title}: ${s.title}`,
          pages: ["report"],
          tags: `${r.title} ${s.title} table rows`,
          text: `${s.text} ${s.rows.length} row${s.rows.length === 1 ? "" : "s"}.${rows.length ? ` First rows: ${rows.join(" | ")}.` : ""}`,
        }),
      );
    }
  }
  return out;
}

function runDocs(): Doc[] {
  const a = activity();
  const out: Doc[] = [];
  const r = a.latest;
  if (r) {
    const filing = r.mode === "live" ? `${r.filed} filed` : `${r.wouldFile} would be filed automatically (${rupees(r.wouldFileAmount)})`;
    out.push(
      doc({
        id: "run:latest",
        kind: "run",
        title: "Latest run",
        pages: ["runs", "report", "manage", "overview", "monitor"],
        tags: "latest last run result summary status how many deductions filed held cost model",
        asOf: `run ${r.id}`,
        text:
          r.state === "failed"
            ? `Run ${r.id} (${r.mode}) failed: ${r.errors.join("; ") || "no reason was recorded"}.`
            : `Run ${r.id} (${r.mode}) is ${r.state}${r.state === "running" ? ` at step ${r.stepsDone} of ${r.stepsTotal}` : ""}: ${r.deductions} deductions, ${filing}, ${r.held} held for a person, ${r.modelCalls} model call${r.modelCalls === 1 ? "" : "s"}${r.costUsd ? ` costing $${r.costUsd.toFixed(2)}` : ""}.`,
        goto: [{ page: "runs", label: "Open Runs" }],
        follow: ["Why were cases held?", "When is a dispute filed automatically?"],
      }),
    );
  }
  const queue = a.report.queue ?? [];
  const cell = (s: string) => s.replace(/\|/g, "/");
  out.push(
    doc({
      id: "run:held",
      kind: "run",
      title: "Held cases waiting for a decision",
      pages: ["report", "runs", "manage", "overview"],
      tags: "held cases waiting analyst queue decide decision awaiting why held pending open which",
      asOf: a.report.source ? `run ${a.report.source.runId}` : undefined,
      text: a.report.waiting
        ? `${a.report.waiting} case${a.report.waiting === 1 ? " is" : "s are"} waiting for a person${r ? `; the latest run held ${r.held}` : ""}. ${queue.length < a.report.waiting ? `The table shows the ${queue.length} largest.` : "The table lists all of them, largest first."}`
        : "No case is waiting for a decision.",
      table: queue.length
        ? ["| Case | Retailer | Month | To decide | Amount | Why held |", "|---|---|---|---|---|---|", ...queue.map((c) => `| ${[c.id, c.retailer, c.month, c.decision, c.amount, c.held].map(cell).join(" | ")} |`)].join("\n")
        : undefined,
      follow: ["How do I decide a held case?", "When is a dispute filed automatically?"],
    }),
  );
  const d = a.dataset;
  if (d)
    out.push(
      doc({
        id: "data:active",
        kind: "data",
        title: "Active dataset",
        pages: ["configure", "design", "report", "overview"],
        tags: "dataset active data tables rows limit filing as of",
        text: `The active dataset is “${d.name}”, as of ${d.asOf}. ${d.limit != null ? `The filing limit is ${rupees(d.limit)}. ` : ""}Rows: ${Object.entries(d.rows).map(([k, v]) => `${k} ${v.toLocaleString("en-IN")}`).join(", ")}.`,
      }),
    );
  const cases = a.useCases;
  if (cases.length)
    out.push(
      doc({
        id: "usecase:all",
        kind: "usecase",
        title: "Use cases",
        pages: ["overview", "deployments", "manage"],
        tags: "use cases live draft sandbox stage paused list which deployed",
        text: `${cases.length} use case${cases.length === 1 ? "" : "s"}: ${cases.filter((c) => c.stage === "live").length} live, ${cases.filter((c) => c.stage === "sandbox").length} in the sandbox, ${cases.filter((c) => c.stage === "draft").length} draft.`,
        points: cases.map((c) => `${c.name || "Untitled"}: ${c.stage}${c.paused ? " (paused)" : ""}${c.owner ? `, owner ${c.owner}` : ", no owner"}${c.schedule ? `, ${c.schedule}` : ""}${c.last ? `; last run ${c.last.id} ${c.last.state}, ${c.last.held} held` : "; never run"}`),
        goto: [{ page: "deployments", label: "Open Deployments" }],
      }),
    );
  return out;
}

function overviewDoc(spec: Spec | null, graph: Graph | null): Doc[] {
  if (!spec || !graph || !activity().report.source) return [];
  try {
    const r = reportOf(spec, graph, "month");
    if (!r.kpis.length) return [];
    return [
      doc({
        id: "report:overview",
        kind: "report",
        title: "Overview figures (latest full month)",
        pages: ["report", "overview"],
        tags: "overview figures month deducted disputable auto filed held change trend",
        asOf: `run ${activity().report.source?.runId}`,
        text: `For the latest full month: ${r.kpis.map((k) => `${k.name} ${k.value} (${k.delta} ${r.vs})`).join("; ")}.`,
        points: r.breakdowns.slice(0, 3).map((b) => `${b.kpi} by ${b.by}: ${b.rows.slice(0, 3).map((x) => `${x.label} ${x.value}`).join(", ")}`),
      }),
    ];
  } catch {
    return [];
  }
}

function areaDocs(tree: AreaTree, status: InsightStatus | null): Doc[] {
  const out: Doc[] = [];
  for (const a of tree)
    for (const s of a.subjects)
      out.push(
        doc({
          id: `area:${a.key}:${s.key}`,
          kind: "area",
          title: `${s.name} (${a.name})`,
          pages: ["design", "report", "kpis"],
          tags: `subject area business area ${a.name} ${s.name} problem tables ${s.builtin ? "built in" : "custom added"}`,
          text: `${s.name} is a ${s.builtin ? "built-in" : "custom"} Subject Area of ${a.name}. It solves: ${s.problem}`,
          points: s.tables.length ? [`Tables: ${s.tables.join(", ")}`] : [],
        }),
      );
  if (status)
    out.push(
      doc({
        id: "data:stack",
        kind: "data",
        title: "Warehouse, graph and semantic layer status",
        pages: ["kpis", "design", "configure"],
        tags: "warehouse neo4j graph semantic layer connected status entities measures",
        text: `Warehouse: ${status.warehouse.connected ? "connected" : "not connected"}. Knowledge graph (Neo4j): ${status.neo4j.connected ? "connected" : "not connected"}. ${status.semantic ? `The semantic layer describes ${status.semantic.entities} tables and ${status.semantic.measures} measures (built in run ${status.semantic.runId}).` : "The semantic layer has not been built yet: run the flow."}`,
      }),
    );
  return out;
}

type Setup = { datasets: { name: string; asOf: string; active: boolean; rows: Record<string, number> }[]; model: string; email: { mode: string; allow: string[] }; signIn: string; users: { name: string; role: string; active: boolean }[] };
type Monitor = { runs: { id: number; mode: string; state: string; useCase: string; errors: string[] }[]; notifications: { subject: string; status: string; detail: string }[]; audit: unknown[] };

function configureDoc(c: Setup): Doc {
  const active = c.datasets.find((d) => d.active);
  return doc({
    id: "configure:setup",
    kind: "data",
    title: "How this installation is set up",
    pages: ["configure", "settings"],
    tags: "configure dataset active model email users sign in",
    text: `${c.datasets.length} dataset${c.datasets.length === 1 ? "" : "s"} found; active: ${active?.name ?? "none"}. Model: ${c.model || "none, so rules run offline"}. Email: ${c.email.mode === "smtp" ? "sent by SMTP to the allowed addresses" : "written to the outbox, not sent"}. Sign-in by ${c.signIn}.${c.users.length ? ` ${c.users.length} users: ${c.users.filter((u) => u.active).length} active.` : ""}`,
    points: c.datasets.map((d) => `${d.name}${d.active ? " (active)" : ""}, as of ${d.asOf}`),
  });
}

function monitorDoc(m: Monitor): Doc {
  const failed = m.runs.filter((r) => r.state === "failed");
  return doc({
    id: "monitor:runs",
    kind: "run",
    title: "Recent runs and notifications",
    pages: ["monitor"],
    tags: "monitor failed runs notifications emails audit recent",
    text: failed.length ? `${failed.length} of the last ${m.runs.length} runs failed. ${failed.slice(0, 3).map((r) => `Run ${r.id} (${r.useCase || "outside the Studio"}): ${r.errors.join("; ") || "no reason recorded"}`).join(" ")}` : `None of the last ${m.runs.length} runs failed.`,
    points: [`${m.notifications.length} recent notification${m.notifications.length === 1 ? "" : "s"}${m.notifications.some((n) => n.status === "failed") ? `, ${m.notifications.filter((n) => n.status === "failed").length} failed` : ""}`],
  });
}

/* ---------- Loading ---------- */

const ok = <T>(r: PromiseSettledResult<T>): T | null => (r.status === "fulfilled" ? r.value : null);

let token = 0;

function assemble(parts: { kpis: Kpi[]; status: InsightStatus | null; areas: AreaTree; reports: ReportData[]; extra: Doc[]; spec: Spec | null; graph: Graph | null }) {
  const runId = activity().report.source?.runId ?? null;
  const live = [...kpiDocs(parts.kpis, runId), ...reportDocs(parts.reports), ...runDocs(), ...overviewDoc(parts.spec, parts.graph), ...areaDocs(parts.areas, parts.status), ...parts.extra];
  set({ index: buildIndex([...GUIDES, ...live]), kpis: parts.kpis, status: parts.status, areas: parts.areas, reports: parts.reports, runId, loadedAt: Date.now() });
}

/** Read what the page needs and rebuild the index. A newer call replaces an older one that is still waiting */
export async function loadKnowledge(scope: Scope): Promise<void> {
  const mine = ++token;
  const keep = current;
  // What is already in memory is searchable at once: runs, datasets and use cases come from the activity
  assemble({ kpis: keep.kpis, status: keep.status, areas: keep.areas, reports: keep.reports, extra: [], spec: scope.spec, graph: scope.graph });
  const wantReports = scope.where === "report" && scope.useCase;
  const [kpis, status, areas, available, configure, monitor] = await Promise.allSettled([
    insightsApi.kpis(),
    insightsApi.status(),
    insightsApi.areas(),
    wantReports ? api<{ reports: { id: string; title: string }[] }>(`/studio/reports/available?useCase=${scope.useCase}`) : Promise.resolve({ reports: [] }),
    scope.where === "configure" || scope.where === "settings" ? api<Setup>("/studio/configure") : Promise.resolve(null),
    scope.where === "monitor" ? api<Monitor>("/studio/monitor") : Promise.resolve(null),
  ]);
  const list = ok(available)?.reports ?? [];
  const reports = (await Promise.allSettled(list.slice(0, 6).map((r) => api<ReportData>(`/studio/reports/${r.id}?useCase=${scope.useCase}`)))).flatMap((r) => ok(r) ?? []);
  if (mine !== token) return;
  const extra: Doc[] = [];
  const c = ok(configure);
  if (c) extra.push(configureDoc(c));
  const m = ok(monitor);
  if (m) extra.push(monitorDoc(m));
  assemble({
    kpis: ok(kpis)?.kpis ?? keep.kpis,
    status: ok(status) ?? keep.status,
    areas: ok(areas)?.areas ?? keep.areas,
    reports: wantReports ? reports : keep.reports,
    extra,
    spec: scope.spec,
    graph: scope.graph,
  });
}

/**
 * Keeps the Assistant's knowledge current while it is open: on opening, when the page or Subject Area changes, and
 * whenever a run ends or a case is decided.
 */
export function useKnowledgeLoader(open: boolean, scope: Scope) {
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}:${activity().report.waiting}:${activity().dataset?.id ?? ""}`);
  const key = `${scope.where}|${scope.useCase ?? ""}|${scope.subject?.id ?? ""}|${stamp}`;
  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => void loadKnowledge(scope), 120);
    return () => window.clearTimeout(t);
    // The scope's spec and graph change on every edit; the key says when what is read from the service could differ
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, key]);
}
