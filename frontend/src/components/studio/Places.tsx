/*
 * The rail's other places, in the same layout as Report, Runs and Manage:
 *   Deployments – every use case, where each is in its life, open one or start another
 *   Monitor     – runs of every use case, notifications, and (admins) who did what
 *   KPIs        – the use case's figures from its latest run, and what each means
 *   Configure   – moved to ConfigureView.tsx
 */
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { TextField } from "@/components/ui/text-field";
import { allSubjectAreas, businessAreas } from "@/data/taxonomy";
import { activity, api, onActivity, type RunLine } from "@/lib/backend";
import { listToStart } from "@/lib/pinned";
import { modeName, stateTone, when, words } from "@/lib/format";
import { ActivityIcon, BriefcaseIcon, GaugeIcon, HistoryIcon, MailIcon, PlusIcon, RocketIcon, UserCheckIcon, WorkflowIcon, type IconData } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { emptyIntake, flush, setIntake } from "@/lib/spec";
import { fmtMs } from "@/lib/useTestRuns";
import { openUseCase } from "@/lib/workspace";
import { TableSkeleton } from "./Loading";
import { KpiBoard, KpiSkeleton } from "./ApprovedKpis";
import { TileIcon } from "./Dashboard";
import { Icon } from "./Icon";

function Page({ icon, title, text, action, pinned, children }: { icon: IconData; title: string; text: string; action?: ReactNode; /** Boxes stay on top while the page scrolls: no fade over them */ pinned?: boolean; children: ReactNode }) {
  return (
    <ScrollArea className="view" fade={!pinned}>
      <div className="view__inner">
        <header className="view__head">
          <div className="view__title">
            <h1>
              <TileIcon icon={icon} />
              {title}
            </h1>
            <p className="muted small">{text}</p>
          </div>
          {action && <div className="view__actions">{action}</div>}
        </header>
        {children}
      </div>
    </ScrollArea>
  );
}

function Section({ icon, title, text, children }: { icon: IconData; title: string; text?: string; children: ReactNode }) {
  return (
    <Card className="report__trend">
      <CardHeader icon={<TileIcon icon={icon} active />} title={title} description={text} titleAs="h2" />
      <CardContent className="report__trend-body">{children}</CardContent>
    </Card>
  );
}

const Row = ({ children }: { children: ReactNode }) => <li className="places__row">{children}</li>;

const pretty = (id: string) => id.replace(/[-_]/g, " ").replace(/^./, (c) => c.toUpperCase());

const OVERVIEW_WARMUP_MS = 2000;

/** The first page of the Optimization studio: the use cases to switch between, each with the reports of its Subject Areas */
export function OverviewView({ current, onOpen }: { current: number | null; onOpen: (id: number, to: "design" | "report", subject?: string) => void }) {
  const all = useSyncExternalStore(onActivity, () => activity().useCases);
  const waiting = useSyncExternalStore(onActivity, () => activity().report.waiting);
  const start = () => {
    void flush().then(() => {
      setIntake(() => emptyIntake());
      navigate("/new");
    });
  };
  const reported = (u: (typeof all)[number]) => !!u.last && u.last.state === "ok";
  const areaName = (id: string) => businessAreas.find((a) => a.id === id)?.name ?? pretty(id);
  const subjectName = (id: string) => allSubjectAreas.find((s) => s.id === id)?.name ?? pretty(id.split("/").pop() ?? id);
  const count = (f: (u: (typeof all)[number]) => boolean) => all.filter(f).length;
  const [query, setQueryOnly] = useState("");
  const setQuery = (v: string) => {
    setQueryOnly(v);
    listToStart("overview-list");
  };
  const [stage, setStageOnly] = useState("all");
  const setStage = (v: string) => {
    setStageOnly(v);
    listToStart("overview-list");
  };
  const q = query.trim().toLowerCase();
  // The open use case first, then the newest
  const shown = [...all]
    .sort((x, y) => Number(y.id === current) - Number(x.id === current) || y.createdAt - x.createdAt)
    .filter((u) => (stage === "all" || u.stage === stage) && (!q || [u.name, u.owner, areaName(u.area), ...u.subjects.map(subjectName)].join(" ").toLowerCase().includes(q)));
  // Opening the Overview shows the loading shimmer for a moment, as Monitor does while it loads
  const [warming, setWarming] = useState(true);
  useEffect(() => {
    const timer = window.setTimeout(() => setWarming(false), OVERVIEW_WARMUP_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const stats: { label: string; value: number; note: string; icon: IconData }[] = [
    { label: "Use cases", value: all.length, note: `${count((u) => u.stage === "live")} live · ${count((u) => u.stage === "sandbox")} sandbox · ${count((u) => u.stage === "draft")} draft`, icon: WorkflowIcon },
    { label: "Reports ready", value: count(reported), note: `${count((u) => !u.last)} not run yet`, icon: GaugeIcon },
    { label: "Waiting for review", value: waiting, note: "Held cases of the open use case", icon: UserCheckIcon },
  ];
  return (
    <Page
      pinned
      icon={BriefcaseIcon}
      title="Overview"
      text="Your use cases. Open one to work on its canvas, or go straight to the report of one of its Subject Areas."
      action={
        <Button variant="primary" size="sm" icon={<Icon icon={PlusIcon} />} onClick={start}>
          New use case
        </Button>
      }
    >
      {warming ? (
        <div className="overview__loading" role="status" aria-live="polite">
          <span className="pageload__label">
            <Spinner size={16} />
            <span>Loading your use cases…</span>
          </span>
          <div aria-hidden>
            <KpiSkeleton className="overview__stats" />
            <TableSkeleton rows={4} />
          </div>
        </div>
      ) : (
        <>
      <div className="pinned-top">
        <div className="overview__stats">
          {stats.map((x) => (
            <Card key={x.label}>
              <CardContent className="overview__stat">
                <span className="overview__stat-head">
                  <TileIcon icon={x.icon} active />
                  <span className="muted small">{x.label}</span>
                </span>
                <span className="overview__value">{x.value}</span>
                <span className="muted small">{x.note}</span>
              </CardContent>
            </Card>
          ))}
        </div>
        {all.length > 0 && (
          <div className="pinned-top__bar">
            <TextField size="sm" aria-label="Search use cases" placeholder="Search name, owner or area" value={query} onChange={(e) => setQuery(e.target.value)} />
            <SegmentedControl size="sm" aria-label="Stage" value={stage} onChange={setStage} options={[{ value: "all", label: "All", count: all.length }, { value: "live", label: "Live" }, { value: "sandbox", label: "Sandbox" }, { value: "draft", label: "Draft" }]} />
          </div>
        )}
      </div>
      {all.length ? (
        <Card id="overview-list" className="overview__list">
          <CardHeader
            icon={<TileIcon icon={WorkflowIcon} active />}
            title="Use cases"
            description="Every use case, its Subject Areas and its latest run. Open one to work on its canvas, or a Subject Area for its report."
            titleAs="h2"
          />
          <CardContent>
            <div className="rtable overview__table">
              <table>
                <thead>
                  <tr>
                    <th>Use case</th>
                    <th>Stage</th>
                    <th>Business Area</th>
                    <th>Subject Areas</th>
                    <th>Owner</th>
                    <th>Latest run</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((u) => (
                    <tr key={u.id} data-current={u.id === current || undefined}>
                      <td data-long>
                        <span className="overview__name">
                          <strong>{u.name}</strong>
                        </span>
                        {u.id === current && <Badge size="sm" tone="info">Open now</Badge>}
                        <span className="muted small">{`${words(u.kind).replace(/-/g, " ")} · created ${when(u.createdAt)}`}</span>
                      </td>
                      <td>
                        <Badge tone={u.stage === "live" ? "success" : u.stage === "sandbox" ? "info" : "neutral"} dot>
                          {`${u.stage === "live" ? "Live" : u.stage === "sandbox" ? "Sandbox" : "Draft"}${u.paused ? " · paused" : ""}`}
                        </Badge>
                      </td>
                      <td>{u.area ? areaName(u.area) : <span className="muted">-</span>}</td>
                      <td data-long>
                        <span className="overview__subjects">
                          {u.subjects.length ? (
                            u.subjects.map((x) => (
                              <button key={x} type="button" className="overview__subject" disabled={!reported(u)} title={reported(u) ? `Open the ${subjectName(x)} report` : "Run it first to get a report"} onClick={() => onOpen(u.id, "report", x)}>
                                {subjectName(x)}
                              </button>
                            ))
                          ) : (
                            <span className="muted small">None chosen</span>
                          )}
                        </span>
                      </td>
                      <td>{u.owner || <span className="muted">No owner</span>}</td>
                      <td>
                        {u.last ? (
                          <span className="overview__run">
                            <Badge size="sm" tone={stateTone(u.last.state)} dot>
                              {u.last.state === "ok" ? "Done" : words(u.last.state)}
                            </Badge>
                            <span className="muted small">{`${modeName[u.last.mode]} · ${when(u.last.at)}`}</span>
                            {u.last.deductions > 0 && <span className="muted small">{`${u.last.deductions.toLocaleString("en-IN")} deductions · ${u.last.wouldFile.toLocaleString("en-IN")} to file`}</span>}
                          </span>
                        ) : (
                          <span className="muted">Never run</span>
                        )}
                      </td>
                      <td>
                        <span className="overview__row-actions">
                          <Button variant="primary" size="sm" onClick={() => onOpen(u.id, "design")}>{u.id === current ? "Continue" : "Open"}</Button>
                          <Button variant="secondary" size="sm" disabled={!reported(u)} onClick={() => onOpen(u.id, "report", u.subjects[0])}>Report</Button>
                        </span>
                      </td>
                    </tr>
                  ))}
                  {!shown.length && (
                    <tr>
                      <td colSpan={7} className="muted">Nothing matches. Clear the search or pick another stage.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      ) : (
        <EmptyState bare icon={RocketIcon} title="No use case saved yet" text="Start one with New use case." />
      )}
        </>
      )}
    </Page>
  );
}

const DEPLOYMENTS_WARMUP_MS = 3000;

export function DeploymentsView({ current, onOpen }: { current: number | null; onOpen: () => void }) {
  const all = useSyncExternalStore(onActivity, () => activity().useCases);
  // Opening Deployments shows the loading shimmer for a moment, as the Overview and Configure do
  const [warming, setWarming] = useState(true);
  useEffect(() => {
    const timer = window.setTimeout(() => setWarming(false), DEPLOYMENTS_WARMUP_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const start = () => {
    void flush().then(() => {
      setIntake(() => emptyIntake());
      navigate("/new");
    });
  };
  return (
    <Page
      icon={RocketIcon}
      title="Deployments"
      text="Every use case in this installation. Starting a new one leaves the others as they are."
      action={
        <Button variant="primary" size="sm" icon={<Icon icon={PlusIcon} />} onClick={start}>
          New use case
        </Button>
      }
    >
      <Section icon={WorkflowIcon} title="Use cases" text="One of them can be live at a time on the same dataset; the analyst queue and the dispute ledger belong to the data.">
        {warming ? (
          <div className="overview__loading" role="status" aria-live="polite">
            <span className="pageload__label">
              <Spinner size={16} />
              <span>Loading the deployments…</span>
            </span>
            <div aria-hidden>
              <TableSkeleton rows={4} />
            </div>
          </div>
        ) : all.length ? (
          <ul className="places">
            {all.map((u) => (
              <Row key={u.id}>
                <Badge tone={u.stage === "live" ? "success" : u.stage === "sandbox" ? "info" : "neutral"} dot>
                  {`${u.stage === "live" ? "Live" : u.stage === "sandbox" ? "Sandbox" : "Draft"}${u.paused ? " · paused" : ""}`}
                </Badge>
                <span className="places__main">
                  <span className="small">{u.name}</span>
                  <span className="muted small">
                    {[
                      `#${u.id}`,
                      words(u.kind).replace(/-/g, " "),
                      u.owner || "no owner",
                      u.schedule || "no schedule",
                      u.last ? `last ${modeName[u.last.mode].toLowerCase()} ${when(u.last.at)}` : "never run",
                    ].join(" · ")}
                  </span>
                </span>
                {u.id === current ? (
                  <Button variant="secondary" size="sm" onClick={onOpen}>Open now</Button>
                ) : (
                  <Button variant="secondary" size="sm" onClick={() => void openUseCase(u.id).then(onOpen)}>Open</Button>
                )}
              </Row>
            ))}
          </ul>
        ) : (
          <EmptyState bare icon={RocketIcon} title="No use case saved yet" text="Set one up and it shows here." />
        )}
      </Section>
    </Page>
  );
}

type Monitor = {
  runs: (RunLine & { useCase: string; by: string })[];
  notifications: { id: number; at: number; to: string[]; subject: string; status: string; detail: string; file: string }[];
  audit: { id: number; at: number; by: string; action: string; entity: string }[];
};

type MonitorPart = "runs" | "notifications" | "audit";
const PAGE_SIZE = 10;

/** Which rows of a list are on screen, and the buttons to move between pages of PAGE_SIZE */
function Pager({ total, page, onPage }: { total: number; page: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (total <= PAGE_SIZE) return null;
  const from = page * PAGE_SIZE + 1;
  const to = Math.min(total, from + PAGE_SIZE - 1);
  return (
    <nav className="mon__pager" aria-label="Pages">
      <span className="muted small" aria-live="polite">{`${from}–${to} of ${total}`}</span>
      <span className="mon__pages">
        <Button variant="secondary" size="sm" disabled={page === 0} onClick={() => onPage(page - 1)}>
          Previous
        </Button>
        {Array.from({ length: pages }, (_, i) => (
          <Button key={i} variant={i === page ? "primary" : "ghost"} size="sm" aria-current={i === page ? "page" : undefined} aria-label={`Page ${i + 1}`} onClick={() => onPage(i)}>
            {String(i + 1)}
          </Button>
        ))}
        <Button variant="secondary" size="sm" disabled={page >= pages - 1} onClick={() => onPage(page + 1)}>
          Next
        </Button>
      </span>
    </nav>
  );
}
const MONITOR_KEY = "roizor-monitor-part";

export function MonitorView() {
  const latest = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  const [data, setData] = useState<Monitor | null>(null);
  const [failed, setFailed] = useState(false);
  // Runs is shown first; the part picked last is kept while the browser tab is open
  const [part, setPartOnly] = useState<MonitorPart>(() => {
    const saved = sessionStorage.getItem(MONITOR_KEY);
    return saved === "notifications" || saved === "audit" ? saved : "runs";
  });
  const [page, setPage] = useState(0);
  const setPart = (p: MonitorPart) => {
    sessionStorage.setItem(MONITOR_KEY, p);
    setPartOnly(p);
    setPage(0);
  };
  useEffect(() => {
    api<Monitor>("/studio/monitor").then(
      (d) => {
        setData(d);
        setFailed(false);
      },
      () => setFailed(true),
    );
  }, [latest]);

  const runs = data?.runs ?? [];
  const sent = data?.notifications ?? [];
  const audit = data?.audit ?? [];
  // The audit trail is only sent to admins
  const showAudit = audit.length > 0;
  const shown: MonitorPart = part === "audit" && !showAudit ? "runs" : part;
  const tiles: { id: MonitorPart; icon: IconData; label: string; value: number; note: string }[] = [
    { id: "runs", icon: ActivityIcon, label: "Runs", value: runs.length, note: `${runs.filter((r) => r.state === "ok").length} done · ${runs.filter((r) => r.state === "failed").length} failed · last 30` },
    { id: "notifications", icon: MailIcon, label: "Notifications", value: sent.length, note: `${sent.filter((n) => n.status === "sent").length} sent · ${sent.filter((n) => n.status === "failed").length} failed` },
    ...(showAudit ? [{ id: "audit" as const, icon: HistoryIcon, label: "Audit trail", value: audit.length, note: "Last 40 actions · admins only" }] : []),
  ];
  const total = shown === "runs" ? runs.length : shown === "notifications" ? sent.length : audit.length;
  // A list that got shorter (a new load) never leaves you on a page past its end
  const at = Math.min(page, Math.max(0, Math.ceil(total / PAGE_SIZE) - 1));
  const slice = <T,>(rows: T[]) => rows.slice(at * PAGE_SIZE, at * PAGE_SIZE + PAGE_SIZE);
  const result = (r: Monitor["runs"][number]) =>
    r.state === "failed"
      ? r.errors.join("; ")
      : r.mode === "step"
        ? `Stopped after "${r.untilStep}" · nothing filed`
        : `${r.deductions.toLocaleString("en-IN")} deductions · ${r.mode === "live" ? `${r.filed} filed` : `${r.wouldFile} would file`} · ${r.held} held`;

  const details = (): ReactNode => {
    if (!data) return failed ? <p className="muted small">The monitor could not be loaded. Try again in a moment.</p> : <TableSkeleton rows={6} />;
    if (shown === "runs")
      return runs.length ? (
        <div className="rtable mon__table">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>State</th>
                <th>Use case</th>
                <th>Result</th>
                <th data-num>Model calls · tokens</th>
                <th data-num>Cost (* = placeholder price)</th>
                <th>By</th>
                <th>When</th>
                <th data-num>Took</th>
              </tr>
            </thead>
            <tbody>
              {slice(runs).map((r) => (
                <tr key={r.id}>
                  <td><strong>{`${modeName[r.mode]} ${r.id}`}</strong></td>
                  <td><Badge size="sm" tone={stateTone(r.state)} dot>{r.state === "ok" ? "Done" : words(r.state)}</Badge></td>
                  <td>{r.useCase || <span className="muted">Outside the Studio</span>}</td>
                  <td data-long className={r.state === "failed" ? "mon__err" : undefined}>{result(r)}</td>
                  <td data-num>{r.modelCalls ? `${r.modelCalls} · ${(r.inputTokens + r.outputTokens).toLocaleString()} tok` : r.modelCalls}</td>
                  <td data-num title={r.priceIn ? `$${r.priceIn} in / $${r.priceOut} out per million tokens${r.priceIsPlaceholder ? " (placeholder price)" : ""}` : undefined}>{r.costUsd ? `$${r.costUsd.toFixed(4)}${r.priceIsPlaceholder ? "*" : ""}` : "-"}</td>
                  <td>{r.by}</td>
                  <td>{when(r.at)}</td>
                  <td data-num>{fmtMs(r.ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted small">Nothing has run yet.</p>
      );
    if (shown === "notifications")
      return sent.length ? (
        <div className="rtable mon__table">
          <table>
            <thead>
              <tr>
                <th>Status</th>
                <th>Subject</th>
                <th>To</th>
                <th>Detail</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {slice(sent).map((n) => (
                <tr key={n.id}>
                  <td><Badge size="sm" tone={n.status === "failed" ? "danger" : n.status === "sent" ? "success" : "info"} dot>{words(n.status)}</Badge></td>
                  <td data-long><strong>{n.subject}</strong></td>
                  <td data-long>{n.to.join(", ")}</td>
                  <td data-long className="muted">{`${n.detail}${n.file ? ` · outbox/app/${n.file}` : ""}`}</td>
                  <td>{when(n.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted small">None yet. Add addresses on the Trigger step to be told when a live run ends.</p>
      );
    return (
      <div className="rtable mon__table">
        <table>
          <thead>
            <tr>
              <th>Action</th>
              <th>On</th>
              <th>By</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            {slice(audit).map((x) => (
              <tr key={x.id}>
                <td><strong>{x.action}</strong></td>
                <td>{x.entity}</td>
                <td>{x.by}</td>
                <td>{when(x.at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  const open = tiles.find((t) => t.id === shown) ?? tiles[0];
  return (
    <Page icon={ActivityIcon} title="Monitor" text="What ran, what was sent, and who did what, across every use case. Pick a box to see its details below.">
      <div className="mon__tiles" role="tablist" aria-label="What to monitor">
        {tiles.map((t) => (
          <button key={t.id} type="button" role="tab" id={`mon-tab-${t.id}`} aria-selected={t.id === shown} aria-controls="mon-details" className="mon__tile" data-on={t.id === shown || undefined} onClick={() => setPart(t.id)}>
            <span className="overview__stat-head">
              <TileIcon icon={t.icon} active />
              <span className="muted small">{t.label}</span>
            </span>
            <span className="overview__value">{data ? t.value : "–"}</span>
            <span className="muted small">{data ? t.note : "Loading…"}</span>
          </button>
        ))}
      </div>
      <Card>
        <CardHeader icon={<TileIcon icon={open.icon} active />} title={open.label} description={shown === "runs" ? "The last 30 runs, newest first." : shown === "notifications" ? "Emails about live runs, and tests." : "The last 40 actions, newest first."} titleAs="h2" />
        <CardContent>
          <div id="mon-details" role="tabpanel" aria-labelledby={`mon-tab-${shown}`}>
            {details()}
            {data && <Pager total={total} page={at} onPage={setPage} />}
          </div>
        </CardContent>
      </Card>
    </Page>
  );
}

export function KpisView({ onReport }: { onReport: () => void }) {
  return (
    <Page
      pinned
      icon={GaugeIcon}
      title="KPIs"
      text="Every KPI across Business and Subject Areas: approved ones with their latest value, and suggestions to approve or turn down. Pick a box to choose what shows below."
      action={<Button variant="secondary" size="sm" onClick={onReport}>Open the report</Button>}
    >
      <KpiBoard />
    </Page>
  );
}
