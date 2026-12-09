/*
 * The rail's other places, in the same layout as Report, Runs and Manage:
 *   Deployments – every use case, where each is in its life, open one or start another
 *   Monitor     – runs of every use case, notifications, and (admins) who did what
 *   KPIs        – the use case's figures from its latest run, and what each means
 *   Configure   – the datasets, the model, the email set-up and the users, as the service has them
 */
import { useCallback, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ScrollArea } from "@/components/ui/scroll-area";
import { activity, api, onActivity, type RunLine } from "@/lib/backend";
import { kpiDefinitions } from "@/lib/catalog";
import { modeName, rupees, stateTone, when, words } from "@/lib/format";
import { ActivityIcon, DatabaseIcon, GaugeIcon, HistoryIcon, MailIcon, PlusIcon, RocketIcon, UserCheckIcon, WorkflowIcon, type IconData } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { useSession } from "@/lib/session";
import { emptyIntake, flush, setIntake } from "@/lib/spec";
import { fmtMs } from "@/lib/useTestRuns";
import { openUseCase, refresh } from "@/lib/workspace";
import { TileIcon } from "./Dashboard";
import { Icon } from "./Icon";

function Page({ icon, title, text, action, children }: { icon: IconData; title: string; text: string; action?: ReactNode; children: ReactNode }) {
  return (
    <ScrollArea className="view" fade>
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

export function DeploymentsView({ current, onOpen }: { current: number | null; onOpen: () => void }) {
  const all = useSyncExternalStore(onActivity, () => activity().useCases);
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
        {all.length ? (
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

export function MonitorView() {
  const latest = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  const [data, setData] = useState<Monitor | null>(null);
  useEffect(() => {
    api<Monitor>("/studio/monitor").then(setData, () => setData(null));
  }, [latest]);
  return (
    <Page icon={ActivityIcon} title="Monitor" text="What ran, what was sent, and who did what, across every use case.">
      <Section icon={ActivityIcon} title="Runs" text="The last 30, newest first.">
        {data?.runs.length ? (
          <ul className="places">
            {data.runs.map((r) => (
              <Row key={r.id}>
                <Badge tone={stateTone(r.state)} dot>{r.state}</Badge>
                <span className="places__main">
                  <span className="small">{`${modeName[r.mode]} ${r.id} · ${r.useCase || "outside the Studio"}`}</span>
                  <span className="muted small">
                    {r.state === "failed"
                      ? r.errors.join("; ")
                      : r.mode === "step"
                        ? `Stopped after the step "${r.untilStep}" · nothing filed · by ${r.by}`
                        : `${r.deductions} deductions · ${r.mode === "live" ? `${r.filed} filed` : `${r.wouldFile} would file`} · ${r.held} held · ${r.modelCalls} model calls${r.costUsd ? ` · $${r.costUsd.toFixed(4)}` : ""} · by ${r.by}`}
                  </span>
                </span>
                <span className="muted small mono">{`${when(r.at)} · ${fmtMs(r.ms)}`}</span>
              </Row>
            ))}
          </ul>
        ) : (
          <p className="muted small">Nothing has run yet.</p>
        )}
      </Section>
      <Section icon={MailIcon} title="Notifications" text="Emails about live runs, and tests.">
        {data?.notifications.length ? (
          <ul className="places">
            {data.notifications.map((n) => (
              <Row key={n.id}>
                <Badge tone={n.status === "failed" ? "danger" : n.status === "sent" ? "success" : "info"} dot>{n.status}</Badge>
                <span className="places__main">
                  <span className="small">{n.subject}</span>
                  <span className="muted small">{`to ${n.to.join(", ")} · ${n.detail}${n.file ? ` · outbox/app/${n.file}` : ""}`}</span>
                </span>
                <span className="muted small mono">{when(n.at)}</span>
              </Row>
            ))}
          </ul>
        ) : (
          <p className="muted small">None yet. Add addresses on the Trigger step to be told when a live run ends.</p>
        )}
      </Section>
      {data && data.audit.length > 0 && (
        <Section icon={HistoryIcon} title="Audit trail" text="The last 40 actions (admins only).">
          <ul className="places">
            {data.audit.map((a) => (
              <Row key={a.id}>
                <span className="places__main">
                  <span className="small">{`${a.action} · ${a.entity}`}</span>
                  <span className="muted small">{a.by}</span>
                </span>
                <span className="muted small mono">{when(a.at)}</span>
              </Row>
            ))}
          </ul>
        </Section>
      )}
    </Page>
  );
}

export function KpisView({ onReport }: { onReport: () => void }) {
  const report = useSyncExternalStore(onActivity, () => activity().report);
  const month = report.periods.month;
  const kpis = kpiDefinitions();
  return (
    <Page
      icon={GaugeIcon}
      title="KPIs"
      text={report.source ? `By month deducted, from the latest ${report.source.mode} run on ${report.source.dataset}.` : "The figures appear after a run."}
      action={<Button variant="secondary" size="sm" onClick={onReport}>Open the report</Button>}
    >
      <Section icon={GaugeIcon} title="This use case's measures" text={month ? `Latest complete month: ${month.labels[month.labels.length - 1]}` : undefined}>
        <ul className="places">
          {kpis.report.map((k, i) => {
            const value = month?.series[i]?.[month.series[i].length - 1];
            return (
              <Row key={k.id}>
                <span className="places__main">
                  <span className="small">{k.name}</span>
                  <span className="muted small">{k.definition}</span>
                  <span className="muted small">{`From: ${k.source}`}</span>
                </span>
                <span className="mono">{value === undefined ? "–" : k.unit === "INR" ? rupees(value) : value}</span>
              </Row>
            );
          })}
        </ul>
      </Section>
      <Section icon={DatabaseIcon} title="The run's KPI layer" text="Tables each run builds to decide findings. Compliance and sales lift are kept for the Store compliance and Sales lift reports.">
        <ul className="places">
          {kpis.run.map((k) => (
            <Row key={k.id}>
              <span className="places__main">
                <span className="small mono">{k.table}</span>
                <span className="muted small">{k.definition}</span>
                <span className="muted small">{`Built by ${words(k.block)} · used for ${k.used_for}`}</span>
              </span>
            </Row>
          ))}
        </ul>
      </Section>
    </Page>
  );
}

type Setup = {
  datasets: { id: number; name: string; asOf: string; rows: Record<string, number>; limit: number | null; active: boolean }[];
  model: string;
  email: { mode: string; host: string; port: number; sender: string; allow: string[]; hasPassword: boolean };
  signIn: string;
  users: { name: string; email: string; role: string; active: boolean }[];
};

export function ConfigureView() {
  const session = useSession();
  const [data, setData] = useState<Setup | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => api<Setup>("/studio/configure").then(setData), []);
  useEffect(() => void load(), [load]);
  const use = (id: number) => {
    setError("");
    void api("/studio/dataset", "PUT", { id })
      .then(load)
      .then(refresh)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  };
  return (
    <Page icon={DatabaseIcon} title="Configure" text={`How this installation is set up. Signed in as ${session?.email ?? ""}.`}>
      <Section icon={DatabaseIcon} title="Datasets" text="The data folders found. Runs read the active one. Add one with `make data SEED=n OUT=data/seed_n`, then restart.">
        {error && <p className="small runs__err" role="alert">{error}</p>}
        <ul className="places">
          {data?.datasets.map((d) => (
            <Row key={d.id}>
              <span className="places__main">
                <span className="small">{`${d.name} · as of ${d.asOf}${d.limit ? ` · filing limit ${rupees(d.limit)}` : ""}`}</span>
                <span className="muted small">{Object.entries(d.rows).map(([k, v]) => `${k} ${v}`).join(" · ")}</span>
              </span>
              {d.active ? <Badge tone="success" dot>Active</Badge> : <Button variant="secondary" size="sm" onClick={() => use(d.id)}>Use this data</Button>}
            </Row>
          ))}
        </ul>
      </Section>
      <Section icon={WorkflowIcon} title="Model" text="Set by MODEL_PROVIDER and MODEL_ID in .env. Keys are never shown.">
        <p className="small">{data ? data.model || "None: the rules run offline and drafting uses simple rules." : ""}</p>
      </Section>
      <Section icon={MailIcon} title="Email" text="Set in .env: EMAIL_MODE, SMTP_HOST, SMTP_USER, SMTP_PASSWORD, EMAIL_ALLOWED_TO. Restart the service after changing them.">
        {data && (
          <dl className="report__facts">
            <dt className="muted small">Mode</dt>
            <dd>{data.email.mode === "smtp" ? "Sent through the mail server" : "Written to outbox/app/notifications/, not sent"}</dd>
            {data.email.mode === "smtp" && (
              <>
                <dt className="muted small">Server</dt>
                <dd>{`${data.email.host}:${data.email.port}`}</dd>
                <dt className="muted small">From</dt>
                <dd>{data.email.sender}</dd>
                <dt className="muted small">Password</dt>
                <dd>{data.email.hasPassword ? "Set" : "Not set"}</dd>
                <dt className="muted small">May be sent to</dt>
                <dd>{data.email.allow.join(", ")}</dd>
              </>
            )}
          </dl>
        )}
      </Section>
      {data && data.users.length > 0 && (
        <Section icon={UserCheckIcon} title="Users" text={`Sign-in by ${data.signIn}. Add one with \`make app-user EMAIL=… ROLE=analyst\`.`}>
          <ul className="places">
            {data.users.map((u) => (
              <Row key={u.email}>
                <span className="places__main">
                  <span className="small">{u.name}</span>
                  <span className="muted small">{u.email}</span>
                </span>
                <Badge>{words(u.role)}</Badge>
                {!u.active && <Badge tone="warning">Off</Badge>}
              </Row>
            ))}
          </ul>
        </Section>
      )}
    </Page>
  );
}
