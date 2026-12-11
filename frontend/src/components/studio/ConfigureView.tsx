/*
 * Configure: how this installation is set up. A grid of boxes fills the page, one for each part, each with its state.
 * Pressing a box opens its details in a panel on the right, which can be resized; the grid stays where it is, so there
 * is no scrolling down and back up. Esc or the close button closes the panel. A banner above the grid says whether the
 * required setup is in place and opens the setup checklist. The page has no navigation of its own: the rail on the left
 * of the Studio is the navigation.
 *
 * Settings that live in .env are shown, never edited, and keys and passwords are never shown.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { IconButton } from "@/components/ui/icon-button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Spinner } from "@/components/ui/spinner";
import { api } from "@/lib/backend";
import { rupees, words } from "@/lib/format";
import { CircleCheckIcon, DatabaseIcon, GaugeIcon, MailIcon, PlugIcon, SparklesIcon, UserCheckIcon, WorkflowIcon, XIcon, type IconData } from "@/lib/icons";
import { insightsApi, type InsightStatus } from "@/lib/insights";
import { useSession } from "@/lib/session";
import { useMedia } from "@/lib/useMedia";
import { refresh } from "@/lib/workspace";
import { DataSourceView, GraphsView } from "./DataSource";
import { KpiSkeleton } from "./ApprovedKpis";
import { TileIcon } from "./Dashboard";

type Setup = {
  datasets: { id: number; name: string; asOf: string; rows: Record<string, number>; limit: number | null; active: boolean }[];
  model: string;
  email: { mode: string; host: string; port: number; sender: string; allow: string[]; hasPassword: boolean };
  signIn: string;
  users: { name: string; email: string; role: string; active: boolean }[];
};

type Section = "setup" | "datasets" | "source" | "graphs" | "model" | "email" | "users";
type Tone = "success" | "warning" | "danger" | "neutral";

/** Under this width the panel opens over the grid instead of beside it */
const NARROW = "(max-width: 900px)";

const total = (rows: Record<string, number>) => Object.values(rows).reduce((a, b) => a + b, 0);

/** A connection's state in words, from the service's own status: `detail` says "Not configured…" when it is not set up */
function link(s: unknown): { tone: Tone; label: string; detail: string } {
  const x = s as { connected?: boolean; detail?: string } | null | undefined;
  if (!x) return { tone: "neutral", label: "Unknown", detail: "Status could not be read." };
  const detail = x.detail ?? "";
  if (x.connected) return { tone: "success", label: "Connected", detail: detail || "Reachable now." };
  if (/^not configured/i.test(detail)) return { tone: "neutral", label: "Not configured", detail: "Optional: the app runs without it. Set it up to use it." };
  return { tone: "danger", label: "Unreachable", detail: detail || "Could not connect. Check the address and the credentials in .env." };
}

/** Rows of label and value, for one thing's settings */
function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="cfg-facts">
      {rows.map(([k, v]) => (
        <div key={k} className="cfg-facts__row">
          <dt className="muted small">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** One part's details: what it is for, then its cards. The title is in the panel's head */
function Pane({ title, text, action, children }: { title: string; text: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="cfg__pane" aria-label={title}>
      <header className="cfg__panehead">
        <p className="muted small">{text}</p>
        {action}
      </header>
      {children}
    </section>
  );
}

function Panel({ icon, title, text, action, children }: { icon: IconData; title: string; text?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Card>
      <CardHeader icon={<TileIcon icon={icon} active />} title={title} description={text} titleAs="h3" action={action} />
      <CardContent className="cfg__card">{children}</CardContent>
    </Card>
  );
}

const CONFIGURE_WARMUP_MS = 3000;

export function ConfigureView() {
  const session = useSession();
  const [data, setData] = useState<Setup | null>(null);
  const [status, setStatus] = useState<InsightStatus | null>(null);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const narrow = useMedia(NARROW);
  const [open, setOpen] = useState<Section | null>(null);
  const side = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open) return;
    side.current?.focus();
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(null);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open]);

  const load = useCallback(
    () =>
      Promise.all([api<Setup>("/studio/configure"), insightsApi.status().catch(() => null)])
        .then(([d, s]) => {
          setData(d);
          setStatus(s);
          setLoadError("");
        })
        .catch((e: unknown) => setLoadError(e instanceof Error ? e.message : "Configure could not be loaded.")),
    [],
  );
  useEffect(() => void load(), [load]);
  // Opening Configure shows the loading shimmer for a moment, as the Overview does
  const [warming, setWarming] = useState(true);
  useEffect(() => {
    const timer = window.setTimeout(() => setWarming(false), CONFIGURE_WARMUP_MS);
    return () => window.clearTimeout(timer);
  }, []);

  const use = (id: number) => {
    setError("");
    void api("/studio/dataset", "PUT", { id })
      .then(load)
      .then(refresh)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  };

  const ready = !!data && !warming;
  const active = data?.datasets.find((d) => d.active) ?? null;
  const [provider, ...rest] = (data?.model ?? "").split(":");
  const modelId = rest.join(":");
  const warehouse = link(status?.warehouse);
  const graph = link(status?.neo4j);
  const isAdmin = (data?.users.length ?? 0) > 0;
  const modelTone: Tone = data?.model ? "success" : "warning";

  /** The setup checklist: what is in place, what is not, and the fix */
  const checks: { id: Section; title: string; done: boolean; optional?: boolean; detail: string; fix: string }[] = [
    { id: "datasets", title: "An active dataset", done: !!active, detail: active ? `${active.name}, as of ${active.asOf}` : "No dataset is active, so nothing can run.", fix: "Run `make data SEED=n OUT=data/seed_n`, restart the service, then pick it under Datasets." },
    { id: "model", title: "A language model", done: !!data?.model, optional: true, detail: data?.model ? data.model : "None: the rules run offline and the Assistant, Playground and drafting answer from simple rules.", fix: "Set MODEL_PROVIDER and MODEL_ID (and the key) in .env, then restart the service." },
    { id: "source", title: "The warehouse (PostgreSQL)", done: warehouse.tone === "success", optional: true, detail: warehouse.detail, fix: "Set WAREHOUSE_DATABASE_URL in .env and restart. Runs sync their raw, clean and KPI tables to it." },
    { id: "graphs", title: "The knowledge graph (Neo4j)", done: graph.tone === "success", optional: true, detail: graph.detail, fix: "Set NEO4J_URI, NEO4J_USER and NEO4J_PASSWORD in .env and restart." },
    { id: "email", title: "Notifications", done: !!data, optional: true, detail: data ? (data.email.mode === "smtp" ? `Sent through ${data.email.host}` : "Written to the outbox, not sent (the safe default for the demo)") : "", fix: "Set EMAIL_MODE=smtp and the SMTP settings in .env to send mail." },
  ];
  const todo = checks.filter((c) => !c.done && !c.optional).length;

  /** A box in the grid. Pressing it opens its details in the panel on the right; pressing it again closes them */
  const tile = (id: Section, icon: IconData, title: string, tone: Tone, state: string, line: string, more: string) => {
    const on = open === id;
    return (
      <button key={id} type="button" className="cfg-tile" data-on={on || undefined} aria-pressed={on} onClick={() => setOpen(on ? null : id)}>
        <span className="cfg-tile__top">
          <TileIcon icon={icon} active />
          <Badge tone={tone} dot>
            {state}
          </Badge>
        </span>
        <span className="cfg-tile__title">{title}</span>
        <span className="cfg-tile__line">{line}</span>
        <span className="cfg-tile__more muted small">{more}</span>
        <span className="cfg-tile__go small">{on ? "Close details" : "View details"} →</span>
      </button>
    );
  };

  const body = (): ReactNode => {
    if (!data) return <p className="muted small">{loadError || "Loading…"}</p>;
    switch (open) {
      case "setup":
        return (
          <Pane title="Setup checklist" text="Whether this installation is ready to run, and what to set up if not." action={<Button variant="secondary" size="sm" onClick={() => void load()}>Refresh</Button>}>
            <Panel icon={CircleCheckIcon} title="Required and optional items" text={todo ? `${todo} required item${todo === 1 ? "" : "s"} still to do.` : "Everything required is in place. Optional items are marked."}>
              <ul className="cfg-checks">
                {checks.map((c) => (
                  <li key={c.id} className="cfg-check">
                    <Badge tone={c.done ? "success" : c.optional ? "neutral" : "warning"} dot>
                      {c.done ? "Done" : c.optional ? "Optional" : "To do"}
                    </Badge>
                    <span className="cfg-check__main">
                      <span className="small">{c.title}</span>
                      <span className="muted small">{c.detail}</span>
                      {!c.done && <span className="muted small">{c.fix}</span>}
                    </span>
                    <Button variant="ghost" size="sm" onClick={() => setOpen(c.id)}>
                      Open
                    </Button>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel icon={UserCheckIcon} title="This session">
              <Facts rows={[["Signed in as", session?.email ?? "-"], ["Name", session?.name ?? "-"], ["Role", session?.role ? words(session.role) : "-"], ["Sign-in", data.signIn]]} />
            </Panel>
          </Pane>
        );
      case "datasets":
        return (
          <Pane title="Datasets" text="The data folders found on this machine. Every run reads the active one.">
            {error && <p className="small runs__err" role="alert">{error}</p>}
            <div className="rtable">
              <table>
                <thead>
                  <tr>
                    <th>Dataset</th>
                    <th>As of</th>
                    <th data-num>Filing limit</th>
                    <th data-num>Files</th>
                    <th data-num>Rows</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.datasets.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <strong>{d.name}</strong>
                      </td>
                      <td>{d.asOf}</td>
                      <td data-num>{d.limit ? rupees(d.limit) : "-"}</td>
                      <td data-num>{Object.keys(d.rows).length}</td>
                      <td data-num>{total(d.rows).toLocaleString("en-US")}</td>
                      <td>{d.active ? <Badge tone="success" dot>Active</Badge> : <Button variant="secondary" size="sm" onClick={() => use(d.id)}>Use this data</Button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">Add one with <code>make data SEED=n OUT=data/seed_n</code>, then restart the service. A person with the admin role chooses the active one.</p>
            {active && (
              <Panel icon={DatabaseIcon} title={`Files in ${active.name}`} text="Rows read from each file of the active dataset.">
                <Facts rows={Object.entries(active.rows).map(([k, v]): [string, ReactNode] => [k, v.toLocaleString("en-US")])} />
              </Panel>
            )}
          </Pane>
        );
      case "source":
        return (
          <Pane title="Data source" text="How the data travels: the data folder, then raw, clean and KPI tables. Pick a step to list its tables and a table to read it in full.">
            <Panel icon={WorkflowIcon} title="Warehouse" action={<Badge tone={warehouse.tone} dot>{warehouse.label}</Badge>}>
              <p className="muted small">{warehouse.tone === "success" ? "Every run syncs its tables to the PostgreSQL warehouse, one schema per layer." : warehouse.detail}</p>
            </Panel>
            <DataSourceView dataset={active} />
            <section className="ds-graph" aria-label="How the tables link">
              <h3>How the tables link</h3>
              <GraphsView />
            </section>
          </Pane>
        );
      case "graphs":
        return (
          <Pane title="Graphs" text="The tables and how they link, and the knowledge graph kept in Neo4j.">
            <Panel icon={PlugIcon} title="Knowledge graph" action={<Badge tone={graph.tone} dot>{graph.label}</Badge>}>
              <p className="muted small">{graph.tone === "success" ? "Business Areas, Subject Areas, KPIs and tables are kept as a graph, and the agent reads it through a tool." : graph.detail}</p>
            </Panel>
            <GraphsView />
          </Pane>
        );
      case "model":
        return (
          <Pane title="Model" text="The language model the app uses. It is set in .env and read when the service starts. Keys are never shown.">
            <Panel icon={SparklesIcon} title="Connection" action={<Badge tone={modelTone} dot>{data.model ? "On" : "Off"}</Badge>}>
              <Facts rows={[["Provider", provider || "None"], ["Model", modelId || "None"], ["Set by", <code key="e">MODEL_PROVIDER</code>], ["Model id set by", <code key="i">MODEL_ID</code>]]} />
              {!data.model && <p className="muted small">With no model the rules run offline: findings are the same, drafting uses simple rules and the Assistant and Playground list the matching data.</p>}
            </Panel>
            <Panel icon={GaugeIcon} title="What the model is used for" text="The rules decide every finding and amount. The model never computes money.">
              <ul className="cfg-uses">
                <li><strong>Reading messy text</strong><span className="muted small">Agreement terms and deduction references the rules cannot read.</span></li>
                <li><strong>Unclear cases</strong><span className="muted small">A capped agent proposes corrected inputs; the rules re-run on them.</span></li>
                <li><strong>KPI suggestions</strong><span className="muted small">Proposes KPIs from the semantic layer for a person to approve.</span></li>
                <li><strong>Drafting a use case</strong><span className="muted small">Writes the fields of a new use case from a description.</span></li>
                <li><strong>Assistant and Playground</strong><span className="muted small">Write answers from the data and documents they are given. Questions are throttled.</span></li>
              </ul>
            </Panel>
          </Pane>
        );
      case "email":
        return (
          <Pane title="Email" text="Where run notifications go. Set in .env; restart the service after changing it.">
            <Panel icon={MailIcon} title="Delivery" action={<Badge tone={data.email.mode === "smtp" ? "info" : "success"} dot>{data.email.mode === "smtp" ? "Sending" : "Outbox"}</Badge>}>
              <Facts
                rows={
                  data.email.mode === "smtp"
                    ? [["Mode", "Sent through the mail server"], ["Server", `${data.email.host}:${data.email.port}`], ["From", data.email.sender], ["Password", data.email.hasPassword ? "Set" : "Not set"], ["May be sent to", data.email.allow.join(", ") || "Nobody"]]
                    : [["Mode", "Written to files, not sent"], ["Where", <code key="w">outbox/app/notifications/</code>]]
                }
              />
              <p className="muted small">Settings: <code>EMAIL_MODE</code>, <code>SMTP_HOST</code>, <code>SMTP_USER</code>, <code>SMTP_PASSWORD</code>, <code>EMAIL_ALLOWED_TO</code>. The hackathon rule keeps mail in the outbox. A message carries a run's findings, never a dispute pack.</p>
            </Panel>
          </Pane>
        );
      case "users":
        return (
          <Pane title="Users" text={`Who can sign in. Sign-in is by ${data.signIn}.`}>
            <div className="rtable">
              <table>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.users.map((u) => (
                    <tr key={u.email}>
                      <td>
                        <strong>{u.name}</strong>
                      </td>
                      <td>{u.email}</td>
                      <td>
                        <Badge>{words(u.role)}</Badge>
                      </td>
                      <td>{u.active ? <Badge tone="success" dot>Active</Badge> : <Badge tone="warning" dot>Off</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">Add one with <code>make app-user EMAIL=… ROLE=analyst</code>. Roles: admin, analyst, account manager.</p>
          </Pane>
        );
    }
  };

  const icons: Record<Section, IconData> = { setup: CircleCheckIcon, datasets: DatabaseIcon, source: WorkflowIcon, graphs: PlugIcon, model: SparklesIcon, email: MailIcon, users: UserCheckIcon };
  const titles: Record<Section, string> = { setup: "Setup checklist", datasets: "Datasets", source: "Data source", graphs: "Graphs", model: "Model", email: "Email", users: "Users" };

  const grid = (
    <div className="cfg__grid">
      {ready && (
        <button type="button" className="cfg-banner" data-on={open === "setup" || undefined} aria-pressed={open === "setup"} onClick={() => setOpen(open === "setup" ? null : "setup")}>
          <TileIcon icon={CircleCheckIcon} active />
          <span className="cfg-banner__text">
            <strong>{todo ? `${todo} required item${todo === 1 ? "" : "s"} still to set up` : "Setup: everything required is in place"}</strong>
            <span className="muted small">{`${checks.filter((c) => !c.done && c.optional).length} optional item(s) not configured. Open the checklist for what each needs.`}</span>
          </span>
          <Badge tone={todo ? "warning" : "success"} dot>
            {todo ? "To do" : "Ready"}
          </Badge>
        </button>
      )}
      {ready ? (
        <div className="cfg-tiles">
          {tile("datasets", DatabaseIcon, "Datasets", active ? "success" : "warning", active ? "Active" : "None", active ? `${active.name} · ${total(active.rows).toLocaleString("en-US")} rows in ${Object.keys(active.rows).length} files` : "No dataset is active", `${data.datasets.length} found · as of ${active?.asOf ?? "-"}`)}
          {tile("source", WorkflowIcon, "Data source", warehouse.tone, warehouse.label, "PostgreSQL warehouse", "Raw, clean and KPI tables")}
          {tile("graphs", PlugIcon, "Graphs", graph.tone, graph.label, "Neo4j knowledge graph", "How areas, KPIs and tables link")}
          {tile("model", SparklesIcon, "Model", modelTone, data.model ? "On" : "Off", data.model || "None: rules run offline", "Set in .env, keys never shown")}
          {tile("email", MailIcon, "Email", "success", data.email.mode === "smtp" ? "Sending" : "Outbox", data.email.mode === "smtp" ? `Through ${data.email.host}` : "Written to files, not sent", "Where run notifications go")}
          {isAdmin && tile("users", UserCheckIcon, "Users", "neutral", String(data.users.length), `Sign-in by ${data.signIn}`, "Who can sign in, and their role")}
        </div>
      ) : loadError ? (
        <p className="small runs__err" role="alert">{loadError}</p>
      ) : (
        <div className="overview__loading" role="status" aria-live="polite">
          <span className="pageload__label">
            <Spinner size={16} />
            <span>Loading the setup…</span>
          </span>
          <div aria-hidden>
            <KpiSkeleton className="cfg-tiles" count={6} />
          </div>
        </div>
      )}
    </div>
  );

  const detail = open ? (
    <aside ref={side} tabIndex={-1} className="cfg__side" aria-label={`${titles[open]} details`}>
      <header className="cfg__sidehead">
        <TileIcon icon={icons[open]} active />
        <h2>{titles[open]}</h2>
        <IconButton variant="ghost" size="sm" icon={XIcon} label="Close details" onClick={() => setOpen(null)} />
      </header>
      <ScrollArea className="cfg__sidebody">
        <div className="cfg__sideinner">{body()}</div>
      </ScrollArea>
    </aside>
  ) : null;

  return (
    <div className="cfg" data-open={(open && !narrow) || undefined}>
      <header className="cfg__head">
        <div>
          <h1>Configure</h1>
          <p className="muted small">{`How this installation is set up. Signed in as ${session?.email ?? ""}.`}</p>
        </div>
        <div className="cfg__meta">
          {active && <Badge tone="neutral">{`Dataset: ${active.name}`}</Badge>}
          <Badge tone={data?.model ? "success" : "warning"} dot>
            {data?.model ? data.model : "No model"}
          </Badge>
        </div>
      </header>
      <div className="cfg__main">
        {open && !narrow ? (
          <ResizablePanelGroup key="split" direction="horizontal">
            <ResizablePanel id="cfg-grid" defaultSize={open === "source" || open === "graphs" ? 40 : 52} minSize={28}>
              {grid}
            </ResizablePanel>
            <ResizableHandle aria-label="Resize the details" />
            <ResizablePanel id="cfg-detail" defaultSize={open === "source" || open === "graphs" ? 60 : 48} minSize={30} maxSize={72}>
              {detail}
            </ResizablePanel>
          </ResizablePanelGroup>
        ) : (
          <>
            {grid}
            {open && narrow && <div className="cfg__overlay">{detail}</div>}
          </>
        )}
      </div>
    </div>
  );
}
