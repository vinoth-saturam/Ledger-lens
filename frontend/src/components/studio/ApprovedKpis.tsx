/*
 * The approved KPIs of one Subject Area, as cards with their latest value: what the Report shows for the KPIs a person
 * approved on the canvas. Read again whenever a run ends. A KPI that is more than one number (by month, by
 * agreement) shows how many groups it has and its first few rows.
 */
import { useEffect, useState, useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { TextField } from "@/components/ui/text-field";
import { TileIcon } from "./Dashboard";
import { allSubjectAreas, businessAreas } from "@/data/taxonomy";
import { activity, onActivity } from "@/lib/backend";
import { rupees } from "@/lib/format";
import { CircleCheckIcon, GaugeIcon, SparklesIcon, XIcon, type IconData } from "@/lib/icons";
import { insightsApi, type Kpi } from "@/lib/insights";
import { useSession } from "@/lib/session";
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
  const rows = (kpi.sample as { label?: unknown; value?: unknown }[]).filter((r) => r && typeof r.value === "number").slice(-4);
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
      {kpi.rows > rows.length && <li className="muted small">{`+ ${(kpi.rows - rows.length).toLocaleString()} earlier`}</li>}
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
          {!kpi.computed ? "Next run" : figure(kpi.value, kpi.unit)}
        </span>
        {kpi.computed && kpi.rows > 1 && <Latest kpi={kpi} />}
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

function AreaHead({ group, tone, label }: { group: Group; tone?: "wait"; label?: string }) {
  return (
    <header className="kpi-area__head">
      <TileIcon icon={areaIcon(group)} active={tone !== "wait"} />
      <span className="kpi-area__title">
        <span className="kpi-area__eyebrow">{group.business}</span>
        <h3 className="kpi-area__name">{group.subject}</h3>
      </span>
      <Badge tone={tone === "wait" ? "info" : "success"}>{`${group.items.length} ${label ?? (tone === "wait" ? "suggested" : "approved")}`}</Badge>
    </header>
  );
}

/** The groups of a KPI split by group, as the run left them (label, number), and the latest one */
function series(kpi: Kpi): { label: string; value: number }[] {
  return (kpi.sample as { label?: unknown; value?: unknown }[])
    .filter((r) => r && typeof r.value === "number")
    .map((r) => ({ label: String(r.label ?? ""), value: r.value as number }));
}

/** The latest group and how it moved from the one before: for a KPI by month, this month against last month */
function Latest({ kpi }: { kpi: Kpi }) {
  const rows = series(kpi);
  const whole = rows.length === kpi.rows;
  const last = whole ? rows[rows.length - 1] : undefined;
  const prev = whole && rows.length > 1 ? rows[rows.length - 2] : undefined;
  const change = last && prev && prev.value !== 0 ? ((last.value - prev.value) / Math.abs(prev.value)) * 100 : null;
  const up = change !== null && change >= 0;
  const good = change === null || !kpi.direction ? undefined : (kpi.direction.startsWith("down") || kpi.direction.startsWith("lower")) !== up;
  return (
    <span className="kpi-tile__latest">
      <span className="muted">{last ? `Latest: ${last.label}` : "Latest group"}{` · ${kpi.rows.toLocaleString()} groups`}</span>
      {change !== null && prev && (
        <span className="kpi-tile__change" data-good={good === undefined ? undefined : String(good)}>
          {`${up ? "▲" : "▼"} ${Math.abs(change).toLocaleString("en-IN", { maximumFractionDigits: 1 })}% vs ${prev.label}`}
        </span>
      )}
    </span>
  );
}

type View = "approved" | "proposed" | "rejected";
const VIEW_KEY = "roizor-kpis-view";

/** Approve, turn down (with a reason) or reopen a KPI, for an admin or a deductions analyst */
function Decide({ kpi, onDone }: { kpi: Kpi; onDone: () => void }) {
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = (action: "approve" | "reject" | "reopen") => {
    setBusy(true);
    setError("");
    insightsApi.decide(kpi.id, action, note).then(
      () => onDone(),
      (e: unknown) => {
        setError(e instanceof Error ? e.message : "The decision was not saved");
        setBusy(false);
      },
    );
  };
  return (
    <span className="kpi-decide">
      {asking ? (
        <span className="kpi-decide__ask">
          <TextField size="sm" aria-label={`Why turn down ${kpi.name}`} placeholder="Why turn it down?" value={note} onChange={(e) => setNote(e.target.value)} autoFocus />
          <span className="kpi-decide__row">
            <Button size="sm" variant="destructive" disabled={busy || note.trim().length < 3} onClick={() => go("reject")}>Turn down</Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => { setAsking(false); setNote(""); }}>Cancel</Button>
          </span>
        </span>
      ) : kpi.status === "proposed" ? (
        <span className="kpi-decide__row">
          <Button size="sm" disabled={busy} onClick={() => go("approve")}>Approve</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setAsking(true)}>Turn down</Button>
        </span>
      ) : (
        <span className="kpi-decide__row">
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => go("reopen")}>Reopen</Button>
        </span>
      )}
      {error && <span className="small runs__err" role="alert">{error}</span>}
    </span>
  );
}

function Waiting({ kpi, canDecide, onDone }: { kpi: Kpi; canDecide: boolean; onDone: () => void }) {
  return (
    <li className="kpi-suggest__item" data-state={kpi.status}>
      <span className="kpi-tile__head">
        <span className="kpi-suggest__name">{kpi.name}</span>
        <span className="kpi-tile__unit">{unitLabel(kpi.unit)}</span>
      </span>
      <span className="kpi-suggest__definition">{kpi.definition}</span>
      {kpi.status === "rejected" && kpi.decisionNote && <span className="muted small">{`Turned down: ${kpi.decisionNote}`}</span>}
      <span className="kpi-suggest__foot">
        {canDecide ? <Decide kpi={kpi} onDone={onDone} /> : <span className="muted small">{kpi.status === "rejected" ? "Turned down" : "Awaiting approval"}</span>}
      </span>
    </li>
  );
}

/**
 * The KPIs page: three boxes (approved, waiting, turned down) that pick what shows below, a search and a Business Area
 * filter, then the KPIs grouped by Business and Subject Area. Suggestions are approved or turned down right here.
 */
/** Scrolled down a list: a new choice shows its list from the start, under the controls that stay on top */
const toStart = () => {
  const board = document.getElementById("kpi-board");
  const top = board?.previousElementSibling;
  if (!board || !top) return;
  const strip = top.getBoundingClientRect();
  if (board.getBoundingClientRect().top >= strip.bottom) return;
  board.style.scrollMarginTop = `${strip.height + 8}px`; // the strip is taller when its controls wrap
  board.scrollIntoView({ block: "start" });
};

export function KpiBoard() {
  const { kpis, error, retry } = useKpis();
  const role = useSession()?.role ?? "";
  const canDecide = role === "admin" || role === "analyst";
  const [view, setViewOnly] = useState<View>(() => {
    const saved = sessionStorage.getItem(VIEW_KEY);
    return saved === "proposed" || saved === "rejected" ? saved : "approved";
  });
  const setView = (v: View) => {
    sessionStorage.setItem(VIEW_KEY, v);
    setViewOnly(v);
    toStart();
  };
  const [query, setQueryOnly] = useState("");
  const setQuery = (v: string) => {
    setQueryOnly(v);
    toStart();
  };
  const [area, setAreaOnly] = useState("all");
  const setArea = (v: string) => {
    setAreaOnly(v);
    toStart();
  };
  const all = kpis ?? [];
  const approved = all.filter((k) => k.status === "approved");
  const tiles = [
    { id: "approved" as const, label: "Approved KPIs", icon: CircleCheckIcon, value: approved.length, note: `${approved.filter((k) => k.computed).length} with a value · ${((n) => `${n} Subject Area${n === 1 ? "" : "s"}`)(new Set(approved.map((k) => k.areaKey)).size)}` },
    { id: "proposed" as const, label: "Waiting for approval", icon: SparklesIcon, value: all.filter((k) => k.status === "proposed").length, note: canDecide ? "Approve or turn down below" : "An admin or analyst decides" },
    { id: "rejected" as const, label: "Turned down", icon: XIcon, value: all.filter((k) => k.status === "rejected").length, note: "Kept with the reason; can be reopened" },
  ];
  const areas = [...new Set(all.map((k) => k.businessArea))].sort();
  const q = query.trim().toLowerCase();
  const shown = all.filter(
    (k) => k.status === view && (area === "all" || k.businessArea === area) && (!q || `${k.name} ${k.definition} ${k.businessArea} ${k.subjectArea}`.toLowerCase().includes(q)),
  );
  const groups = byArea(shown);
  const empty = {
    approved: "No KPI is approved yet. Open “Waiting for approval” and approve the ones you want; the next run computes them.",
    proposed: "Nothing is waiting. Run a canvas and select “Propose KPIs” to get suggestions for its Business and Subject Area.",
    rejected: "No KPI has been turned down.",
  }[view];
  return (
    <>
      <div className="kpi-top">
        <div className="mon__tiles" role="tablist" aria-label="Which KPIs">
          {tiles.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={t.id === view} aria-controls="kpi-board" className="mon__tile" data-on={t.id === view || undefined} onClick={() => setView(t.id)}>
              <span className="overview__stat-head">
                <TileIcon icon={t.icon} active />
                <span className="muted small">{t.label}</span>
              </span>
              <span className="overview__value">{kpis ? t.value : "–"}</span>
              <span className="muted small">{kpis ? t.note : "Loading…"}</span>
            </button>
          ))}
        </div>
        <div className="kpi-board__bar">
          <TextField size="sm" aria-label="Search KPIs" placeholder="Search KPI, definition or area" value={query} onChange={(e) => setQuery(e.target.value)} />
          {areas.length > 1 && (
            <SegmentedControl size="sm" aria-label="Business Area" value={area} onChange={setArea} options={[{ value: "all", label: "All areas" }, ...areas.map((a) => ({ value: a, label: a }))]} />
          )}
        </div>
      </div>
      <Card id="kpi-board" role="tabpanel">
        <CardContent className="kpi-board">
          {error ? (
            <KpiLoadError error={error} retry={retry} />
          ) : kpis === null ? (
            <KpiSkeleton className="kpi-area__grid" />
          ) : !groups.length ? (
            <p className="muted small kpi-board__empty">{q || area !== "all" ? "No KPI matches the search or area." : empty}</p>
          ) : (
            <div className="kpis__areas">
              {groups.map((g) => (
                <section key={g.key} className="kpi-area" aria-label={`${g.key}`}>
                  <AreaHead group={g} tone={view === "approved" ? undefined : "wait"} label={view === "approved" ? "approved" : view === "proposed" ? "suggested" : "turned down"} />
                  {view === "approved" ? (
                    <div className="kpi-area__grid">
                      {g.items.map((k) => <Tile key={k.id} kpi={k} />)}
                    </div>
                  ) : (
                    <ul className="kpi-suggest">
                      {g.items.map((k) => <Waiting key={k.id} kpi={k} canDecide={canDecide} onDone={retry} />)}
                    </ul>
                  )}
                </section>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </>
  );
}
