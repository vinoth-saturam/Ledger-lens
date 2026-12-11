/*
 * The approved KPIs of one Subject Area, as cards with their latest value: what the Report shows for the KPIs a person
 * approved on the canvas. Read again whenever a run ends. A KPI that is more than one number (by month, by
 * agreement) shows how many groups it has and its first few rows.
 */
import { useEffect, useState, useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { TileIcon } from "./Dashboard";
import { allSubjectAreas, businessAreas } from "@/data/taxonomy";
import { activity, onActivity } from "@/lib/backend";
import { rupees } from "@/lib/format";
import { CircleCheckIcon, GaugeIcon, WorkflowIcon, SparklesIcon, type IconData } from "@/lib/icons";
import { insightsApi, type Kpi } from "@/lib/insights";
import { useUseCase } from "@/lib/spec";

const num = (v: unknown) => (typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : String(v ?? "–"));
const withUnit = (v: unknown, unit: string) => `${num(v)}${unit && unit !== "count" ? ` ${unit}` : ""}`;

export function KpiSkeleton({ count = 3, className = "report__stats" }: { count?: number; className?: string }) {
  return (
    <div className={className} role="status" aria-label="Loading KPIs">
      {Array.from({ length: count }, (_, i) => (
        <div className="kpi-loading__card" key={i} aria-hidden="true">
          <span className="kpi-loading__line kpi-loading__line--label" />
          <span className="kpi-loading__line kpi-loading__line--value" />
          <span className="kpi-loading__line kpi-loading__line--detail" />
        </div>
      ))}
    </div>
  );
}

function KpiLoadError({ error, retry }: { error: string; retry: () => void }) {
  return <div role="alert" className="kpi-loading__error"><span>Could not load KPIs: {error}</span><Button size="sm" variant="secondary" onClick={retry}>Retry</Button></div>;
}

function useKpis(areaKey?: string) {
  const [kpis, setKpis] = useState<Kpi[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const useCase = useUseCase().spec?.id;
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => {
    let current = true;
    setKpis(null);
    setError("");
    insightsApi.kpis().then(
      (r) => current && setKpis(areaKey ? r.kpis.filter((k) => k.areaKey === areaKey) : r.kpis),
      (e: unknown) => current && setError(e instanceof Error ? e.message : "The request failed"),
    );
    return () => { current = false; };
  }, [areaKey, useCase, stamp, attempt]);
  return { kpis, error, retry: () => setAttempt((n) => n + 1) };
}

function Rows({ kpi }: { kpi: Kpi }) {
  const rows = (kpi.sample as { label?: unknown; value?: unknown }[]).filter((r) => r && "value" in r).slice(-5);
  if (kpi.rows <= 1 || !rows.length) return null;
  return (
    <ul className="muted small" style={{ margin: "6px 0 0", padding: 0, listStyle: "none" }}>
      {rows.map((r, i) => (
        <li key={i} style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{String(r.label ?? "")}</span>
          <span className="mono">{withUnit(r.value, kpi.unit)}</span>
        </li>
      ))}
    </ul>
  );
}

export function ApprovedKpis({ areaKey, name }: { areaKey: string; name: string }) {
  const { kpis, error, retry } = useKpis(areaKey);
  const approved = (kpis ?? []).filter((k) => k.status === "approved");
  const runId = activity().report.source?.runId;
  // While a run is going its KPIs are not there yet: say so instead of "not computed"
  const running = /queued|running/i.test(activity().latest?.state ?? "");
  return (
    <section className="report__section" aria-label={`Approved KPIs of ${name}`}>
      <h2 className="report__subhead">Approved KPIs</h2>
      {error ? <KpiLoadError error={error} retry={retry} /> : kpis === null ? <KpiSkeleton /> : approved.length === 0 ? (
        <p className="muted small">No approved KPI from this Subject Area yet. Approve suggestions on the canvas, then run the flow again to compute them.</p>
      ) : (
        <div className="report__stats">
          {approved.map((k) => (
            <Card key={k.id} className="report__stat">
              <CardContent className="report__stat-body">
                <span className="muted small" title={k.definition}>{k.name}</span>
                <span className="report__stat-value" data-computing={(!k.computed && running) || undefined}>{!k.computed ? (running ? "Computing…" : "Computed in the next run") : k.rows > 1 ? `${k.rows.toLocaleString()} groups` : withUnit(k.value, k.unit)}</span>
                {k.computed && <Rows kpi={k} />}
                {k.computed && runId && k.computedRunId !== runId && <span className="muted small">{`From run ${k.computedRunId}`}</span>}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}

type Group = { key: string; business: string; subject: string; items: Kpi[] };

const byArea = (items: Kpi[]): Group[] => {
  const groups = new Map<string, Group>();
  for (const k of items) {
    const key = `${k.businessArea} / ${k.subjectArea}`;
    const g = groups.get(key) ?? { key, business: k.businessArea, subject: k.subjectArea, items: [] };
    g.items.push(k);
    groups.set(key, g);
  }
  return [...groups.values()];
};

/** A figure as a client reads it: rupees with Indian grouping, percentages, counts */
function figure(v: unknown, unit: string): string {
  if (typeof v !== "number") return "–";
  const u = unit.toLowerCase();
  if (u === "inr" || u === "₹") return rupees(v);
  if (u === "percent" || u === "%" || u === "pct") return `${v.toLocaleString("en-IN", { maximumFractionDigits: 1 })}%`;
  return v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

const unitLabel = (unit: string) => {
  const u = unit.toLowerCase();
  return u === "inr" ? "INR" : u === "percent" || u === "pct" ? "%" : unit && u !== "count" ? unit : "count";
};

const areaIcon = (g: Group): IconData => allSubjectAreas.find((s) => s.name === g.subject)?.icon ?? businessAreas.find((a) => a.name === g.business)?.icon ?? GaugeIcon;

function Bars({ kpi }: { kpi: Kpi }) {
  const rows = (kpi.sample as { label?: unknown; value?: unknown }[]).filter((r) => r && typeof r.value === "number").slice(0, 4);
  if (kpi.rows <= 1 || !rows.length) return null;
  const top = Math.max(...rows.map((r) => Math.abs(r.value as number)), 1);
  return (
    <ul className="kpi-tile__bars" aria-label={`${kpi.name} by group`}>
      {rows.map((r, i) => (
        <li key={i}>
          <span className="kpi-tile__bar-label" title={String(r.label ?? "")}>{String(r.label ?? "")}</span>
          <span className="kpi-tile__bar" aria-hidden><span style={{ width: `${Math.max((Math.abs(r.value as number) / top) * 100, 3)}%` }} /></span>
          <span className="kpi-tile__bar-value mono">{figure(r.value, kpi.unit)}</span>
        </li>
      ))}
      {kpi.rows > rows.length && <li className="muted small">{`+ ${(kpi.rows - rows.length).toLocaleString()} more`}</li>}
    </ul>
  );
}

function Tile({ kpi }: { kpi: Kpi }) {
  const single = kpi.computed && kpi.rows <= 1;
  return (
    <Card className="kpi-tile">
      <CardContent className="kpi-tile__body">
        <span className="kpi-tile__head">
          <span className="kpi-tile__name">{kpi.name}</span>
          <span className="kpi-tile__unit">{unitLabel(kpi.unit)}</span>
        </span>
        <span className="kpi-tile__value" data-pending={!kpi.computed || undefined}>
          {!kpi.computed ? "Next run" : kpi.rows > 1 ? `${kpi.rows.toLocaleString()} groups` : figure(kpi.value, kpi.unit)}
        </span>
        <span className="kpi-tile__definition">{kpi.definition}</span>
        <Bars kpi={kpi} />
        <span className="kpi-tile__foot">
          <span className="kpi-tile__dot" data-state={kpi.computed ? "live" : "wait"} aria-hidden />
          {kpi.computed ? (single ? "Computed in the latest run" : "Computed by group") : "Computed in the next run"}
        </span>
      </CardContent>
    </Card>
  );
}

function AreaHead({ group, tone }: { group: Group; tone?: "wait" }) {
  return (
    <header className="kpi-area__head">
      <TileIcon icon={areaIcon(group)} active={tone !== "wait"} />
      <span className="kpi-area__title">
        <span className="kpi-area__eyebrow">{group.business}</span>
        <h3 className="kpi-area__name">{group.subject}</h3>
      </span>
      <Badge tone={tone === "wait" ? "info" : "success"}>{`${group.items.length} ${tone === "wait" ? "suggested" : "approved"}`}</Badge>
    </header>
  );
}

/** The summary strip: how many KPIs are approved, how many wait, and how many areas they cover */
export function KpiSummary() {
  const { kpis, error, retry } = useKpis();
  if (error) return <KpiLoadError error={error} retry={retry} />;
  if (kpis === null) return <KpiSkeleton className="kpis__summary" />;
  const approved = kpis.filter((k) => k.status === "approved");
  const waiting = kpis.filter((k) => k.status === "proposed");
  const stats = [
    { label: "Approved KPIs", value: approved.length, note: `${approved.filter((k) => k.computed).length} computed so far`, icon: CircleCheckIcon },
    { label: "Waiting for approval", value: waiting.length, note: "Decide on a canvas: Propose KPIs", icon: SparklesIcon },
    { label: "Areas covered", value: new Set(approved.map((k) => `${k.businessArea}/${k.subjectArea}`)).size, note: "Business and Subject Areas with an approved KPI", icon: WorkflowIcon },
  ];
  return (
    <div className="kpis__summary">
      {stats.map((x) => (
        <Card key={x.label} className="kpis__summary-card">
          <CardContent className="kpis__summary-body">
            <span className="kpis__summary-head">
              <TileIcon icon={x.icon} active />
              <span className="muted small">{x.label}</span>
            </span>
            <span className="kpis__summary-value">{x.value}</span>
            <span className="muted small">{x.note}</span>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

/** Every approved KPI of every Business and Subject Area, each as a block of its own, grouped by area */
export function ApprovedKpisByArea() {
  const { kpis, error, retry } = useKpis();
  if (error) return <KpiLoadError error={error} retry={retry} />;
  if (kpis === null) return <KpiSkeleton className="kpi-area__grid" />;
  const groups = byArea(kpis.filter((k) => k.status === "approved"));
  if (!groups.length) return <p className="muted small">No KPI is approved yet. Approve suggestions on a canvas (select “Propose KPIs”); the next run computes them and they show here.</p>;
  return (
    <div className="kpis__areas">
      {groups.map((g) => (
        <section key={g.key} className="kpi-area" aria-label={`Approved KPIs of ${g.key}`}>
          <AreaHead group={g} />
          <div className="kpi-area__grid">
            {g.items.map((k) => (
              <Tile key={k.id} kpi={k} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

/** The KPIs suggested and not decided yet, by Business and Subject Area */
export function SuggestedKpisByArea() {
  const { kpis, error, retry } = useKpis();
  if (error) return <KpiLoadError error={error} retry={retry} />;
  if (kpis === null) return <KpiSkeleton className="kpi-area__grid" count={2} />;
  const groups = byArea(kpis.filter((k) => k.status === "proposed"));
  if (!groups.length) return <p className="muted small">Nothing is waiting. Run a canvas and select “Propose KPIs” to get suggestions for its Business and Subject Area.</p>;
  return (
    <div className="kpis__areas">
      {groups.map((g) => (
        <section key={g.key} className="kpi-area" aria-label={`Suggested KPIs of ${g.key}`}>
          <AreaHead group={g} tone="wait" />
          <ul className="kpi-suggest">
            {g.items.map((k) => (
              <li key={k.id} className="kpi-suggest__item">
                <span className="kpi-suggest__name">{k.name}</span>
                <span className="kpi-suggest__definition">{k.definition}</span>
                <span className="kpi-suggest__foot">
                  <span className="kpi-tile__unit">{unitLabel(k.unit)}</span>
                  <span className="muted small">Awaiting approval</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
