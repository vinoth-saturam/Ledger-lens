/*
 * What the use case produced: the report from the latest run (KPIs with their change, a trend, breakdowns, the
 * summary), the cases waiting for a person, and its sandbox and live runs. The figures come from the service
 * (src/lib/backend.ts); this file shapes them for the screens.
 */
import { kpis as catalogKpis } from "@/data/studio-mock";
import { allSubjectAreas, areaOf } from "@/data/taxonomy";
import { activity, api, type ServerDecision, type ServerSlotRun } from "@/lib/backend";
import { runOrder, defOf, type FlowNode, type Graph } from "@/lib/flow";
import { kpisOf, type FlowKpi } from "@/lib/intake";
import type { Spec } from "@/lib/spec";

export type Period = "week" | "month" | "quarter";
export const periodLabel: Record<Period, string> = { week: "Latest full week", month: "Latest full month", quarter: "Latest full quarter" };
/** How a KPI is shown, from its name */
export type Unit = "pct" | "money" | "ratio" | "days" | "weeks" | "count";
export function unitOf(name: string): Unit {
  const n = name.toLowerCase();
  if (/%|rate|ctr|share|sell-through|margin vs|vs plan|vs forecast|vs budget|uplift|depth|engagement/.test(n)) return "pct";
  if (/roas|multiplier/.test(n)) return "ratio";
  if (/sales|cac|clv|cost|spend|deducted|disputable/.test(n)) return "money";
  if (/days/.test(n)) return "days";
  if (/weeks/.test(n)) return "weeks";
  return "count";
}
/** KPIs where going down is the good news: a cost, a spend (spend vs budget going up is going over), a loss */
export const lowerIsBetter = (name: string) => /^deducted|^held|cac|bounce|unsubscribe|refund|churn|cost|spend|days in transit|weeks of cover|discount depth|fatigue/i.test(name);

export function fmtValue(v: number, unit: Unit, name = "") {
  switch (unit) {
    case "pct":
      return /vs |uplift/i.test(name) ? `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)} pts` : `${v.toFixed(1)}%`;
    case "ratio":
      return `${v.toFixed(2)}×`;
    case "money":
      return v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(2)} L` : `₹${new Intl.NumberFormat("en-IN").format(Math.round(v))}`;
    case "days":
      return `${v.toFixed(1)} days`;
    case "weeks":
      return `${v.toFixed(1)} wks`;
    default:
      return new Intl.NumberFormat("en").format(Math.round(v));
  }
}

export type KpiFigure = FlowKpi & {
  unit: Unit;
  value: string;
  /** The change against the comparison, in words: "+1.2 pts" or "−3.4%" */
  delta: string;
  /** Going down is the good news (CAC, spend vs budget): what decides the colour of a change */
  lowerIsBetter: boolean;
  good: boolean;
  direction: "up" | "down";
  series: number[];
  compare: number[];
  labels: string[];
};

/** A change in words: percent for money and counts */
function changeOf(now: number, before: number, name: string) {
  const up = now >= before;
  const delta = before ? `${up ? "+" : "−"}${Math.abs(((now - before) / before) * 100).toFixed(1)}%` : now ? "new" : "0.0%";
  return { delta, direction: up ? ("up" as const) : ("down" as const), good: lowerIsBetter(name) ? !up : up };
}

export type Breakdown = { by: string; kpi: string; rows: { label: string; value: string; share: number; delta: string; direction: "up" | "down"; good: boolean }[] };

/** The flow's steps that make each part of the report, so the report can point back to them */
export type Sources = { read?: FlowNode; shape?: FlowNode; compare?: FlowNode; explain?: FlowNode; check?: FlowNode; output?: FlowNode; approval?: FlowNode; write?: FlowNode };

function activePath(graph: Graph): FlowNode[] {
  const reached = new Set<string>();
  const visit = (id: string) => {
    if (reached.has(id)) return;
    reached.add(id);
    if (graph.nodes.find((n) => n.id === id)?.off) return;
    graph.edges.filter((e) => e.from === id).forEach((e) => visit(e.to));
  };
  graph.nodes.filter((n) => defOf(n).kind === "trigger" && !n.off).forEach((n) => visit(n.id));
  return runOrder(graph).filter((n) => reached.has(n.id) && !n.off);
}

export function sourcesOf(graph: Graph): Sources {
  const on = activePath(graph);
  const step = (id: string) => on.find((n) => n.type === `sg-${id}`);
  return {
    read: step("load"),
    shape: step("kpis"),
    compare: step("rules"),
    // The summary is written by code from the ledger's figures; no model writes it
    explain: step("outcomes"),
    check: step("verify"),
    approval: on.find((n) => defOf(n).kind === "approval"),
    write: step("file"),
  };
}

export type Recommendation = { id: string; title: string; detail: string; impact: string; primary: string; secondary: string };

export type Report = {
  title: string;
  areaName: string;
  subjects: string[];
  kpis: KpiFigure[];
  breakdowns: Breakdown[];
  narrative: string[];
  compareLabel: string;
  /** The one comparison label every change on the page uses: "vs period before" */
  vs: string;
  recipients: string[];
  channel: string;
  /** The trigger's schedule; null until it has one */
  schedule: string | null;
  /** The schedule the spec asks for, for when the trigger isn't set yet */
  planned: string | null;
  sources: Sources;
  recommendations: Recommendation[];
  waiting: number;
  /** Where the figures come from, in a sentence */
  basis: string;
  /** What's missing for the flow to produce this report, each with where it's fixed (see the Studio's showFix) */
  gaps: { text: string; fix: string }[];
};

const str = (v: unknown) => (typeof v === "string" ? v : "");

export function reportOf(spec: Spec, graph: Graph, period: Period): Report {
  const area = areaOf(spec.area);
  const subjects = (area?.subjectAreas ?? []).filter((s) => spec.subjects.includes(s.id));
  const server = activity().report;
  const data = server.periods[period];
  // The cards are the KPIs the service measured, in the order of its series: not the first Subject Area's list, which
  // is whichever area the library happens to put first
  const names = data?.kpis ?? catalogKpis.map((k) => k.title);
  const asked = kpisOf(spec);
  const owner = (name: string) => allSubjectAreas.find((s) => s.kpis.includes(name))?.name ?? null;

  const kpis: KpiFigure[] = data
    ? names.map((name, i) => {
        const series = data.series[i];
        const compare = data.compare[i];
        const unit = unitOf(name);
        const base = asked.find((k) => k.name === name) ?? { name, id: name.toLowerCase().replace(/ /g, "_"), from: owner(name), asked: false };
        const now = series[series.length - 1];
        return { ...base, unit, value: fmtValue(now, unit, name), ...changeOf(now, compare[compare.length - 1], name), lowerIsBetter: lowerIsBetter(name), series, compare, labels: data.labels };
      })
    : [];

  const breakdowns: Breakdown[] = (data?.breakdowns ?? []).map((b) => {
    const max = Math.max(1, ...b.rows.map((r) => r.value));
    return { by: b.by, kpi: b.kpi, rows: b.rows.map((r) => ({ label: r.label, value: fmtValue(r.value, "money"), share: r.value / max, ...changeOf(r.value, r.before, b.kpi) })) };
  });

  const sources = sourcesOf(graph);
  const trigger = graph.nodes.find((n) => defOf(n).kind === "trigger");
  const compareLabel = "Period before";

  const gaps: Report["gaps"] = [];
  if (!server.source) gaps.push({ text: "No run yet: start a test run to fill this report", fix: "test" });
  if (!sources.read) gaps.push({ text: "Nothing reads data yet: add “Load the data”", fix: "blocks" });
  // A forecast or notification flow can finish without filing. Only a flow with filing
  // follow-up steps is incomplete when the filing step itself is absent.
  if (!sources.write && activePath(graph).some((n) => ["sg-rollback", "sg-outcomes"].includes(n.type)))
    gaps.push({ text: "Nothing files the disputes: add “File disputes”", fix: "blocks" });

  return {
    title: spec.title,
    areaName: area?.name ?? "",
    subjects: subjects.map((s) => s.name),
    kpis,
    breakdowns,
    narrative: server.narrative,
    compareLabel,
    vs: `vs ${compareLabel.toLowerCase()}`,
    recipients: ["Local outbox", "Analyst queue"],
    channel: "Files on this machine; nothing is sent",
    schedule: str(trigger?.config.when) || null,
    planned: str(spec.values.frequency) || str(spec.values.cadence) || null,
    sources,
    recommendations: server.decisions,
    waiting: server.waiting,
    basis: server.source
      ? `From the latest ${server.source.mode} run on “${server.source.dataset}”, ${new Date(server.source.at).toLocaleString()}.${server.source.current === false ? " The canvas changed since: run it again to refresh." : ""}`
      : "Nothing has run yet.",
    gaps,
  };
}

/** A person's answer to a held case: Approve files the dispute; Reject accepts the deduction */
export function decide(id: string, answer: "primary" | "secondary") {
  const d: ServerDecision | undefined = activity().report.decisions.find((x) => x.id === id);
  if (!d) return Promise.reject(new Error("This case is no longer waiting. Reload the report and try again."));
  const action = d.actions[answer === "primary" ? 0 : 1];
  const label = answer === "primary" ? d.primary : d.secondary;
  return api(`/cases/${id}/actions`, "POST", { action, version: d.version, note: `${label} (decided in the Report)` }).then(() => undefined);
}

/* ---------- Sandbox and live runs ---------- */

export type SandboxRun = { id: string; slot: Date; status: "passed" | "held" | "waiting"; ms: number; note: string };

const slots = (runs: ServerSlotRun[]): SandboxRun[] => runs.map((r) => ({ ...r, slot: new Date(r.slot) }));

/** Dry runs made when it was promoted to the sandbox, newest first */
export const sandboxRunsOf = (_spec: Spec, _graph: Graph, since: number | undefined): SandboxRun[] => (since ? slots(activity().sandboxRuns) : []);

/** Runs that filed for real, newest first */
export const liveRunsOf = (): SandboxRun[] => slots(activity().liveRuns);
