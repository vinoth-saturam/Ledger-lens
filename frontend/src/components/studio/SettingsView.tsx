/*
 * Settings, opened from the profile menu: how this installation is set up, apart from its data (that is Configure). The
 * setup checklist, the model, email and who can sign in.
 *
 * Settings that live in .env are shown, never edited, and keys and passwords are never shown.
 */
import { useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { words } from "@/lib/format";
import { CircleCheckIcon, GaugeIcon, MailIcon, SettingsIcon, SparklesIcon, UserCheckIcon } from "@/lib/icons";
import { useSession } from "@/lib/session";
import { PageLoading } from "./Loading";
import { TileIcon } from "./Dashboard";
import { Facts, link, Panel, useSetup, type Tone } from "./Setup";

type Tab = "general" | "model" | "email" | "users";

/** One tab: what it is for, then its cards */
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

export function SettingsView({ onConfigure }: { onConfigure: () => void }) {
  const session = useSession();
  const { data, status, error, load } = useSetup();
  const [tab, setTab] = useState<Tab>("general");
  if (!data) return error ? <p className="small runs__err settings__error" role="alert">{error}</p> : <PageLoading label="Loading the settings…" />;

  const active = data.datasets.find((d) => d.active) ?? null;
  const [provider, ...rest] = data.model.split(":");
  const modelId = rest.join(":");
  const modelTone: Tone = data.model ? "success" : "warning";
  const warehouse = link(status?.warehouse);
  const graph = link(status?.neo4j);
  // Only an admin is sent the users
  const isAdmin = data.users.length > 0;

  /** What is in place, what is not, and the fix. `tab` is where it is shown; the rest is on Configure */
  const checks: { title: string; done: boolean; optional?: boolean; detail: string; fix: string; tab?: Tab }[] = [
    { title: "An active dataset", done: !!active, detail: active ? `${active.name}, as of ${active.asOf}` : "No dataset is active, so nothing can run.", fix: "Open Configure and upload one, or generate sample data from a seed." },
    { title: "A language model", done: !!data.model, optional: true, detail: data.model || "None: the rules run offline and the Assistant, Playground and drafting answer from simple rules.", fix: "Set MODEL_PROVIDER and MODEL_ID (and the key) in .env, then restart the service.", tab: "model" },
    { title: "The warehouse (PostgreSQL)", done: warehouse.tone === "success", optional: true, detail: warehouse.detail, fix: "Set WAREHOUSE_DATABASE_URL in .env and restart. Runs sync their raw, clean and KPI tables to it." },
    { title: "The knowledge graph (Neo4j)", done: graph.tone === "success", optional: true, detail: graph.detail, fix: "Set NEO4J_URI, NEO4J_USER and NEO4J_PASSWORD in .env and restart." },
    { title: "Notifications", done: true, optional: true, detail: data.email.mode === "smtp" ? `Sent through ${data.email.host}` : "Written to the outbox, not sent (the safe default for the demo)", fix: "", tab: "email" },
  ];
  const todo = checks.filter((c) => !c.done && !c.optional).length;

  const body = (): ReactNode => {
    switch (tab) {
      case "general":
        return (
          <Pane title="General" text="Whether this installation is ready to run, and what to set up if not." action={<Button variant="secondary" size="sm" onClick={() => void load()}>Refresh</Button>}>
            <Panel icon={CircleCheckIcon} title="Setup checklist" text={todo ? `${todo} required item${todo === 1 ? "" : "s"} still to do.` : "Everything required is in place. Optional items are marked."}>
              <ul className="cfg-checks">
                {checks.map((c) => (
                  <li key={c.title} className="cfg-check">
                    <Badge tone={c.done ? "success" : c.optional ? "neutral" : "warning"} dot>
                      {c.done ? "Done" : c.optional ? "Optional" : "To do"}
                    </Badge>
                    <span className="cfg-check__main">
                      <span className="small">{c.title}</span>
                      <span className="muted small">{c.detail}</span>
                      {!c.done && <span className="muted small">{c.fix}</span>}
                    </span>
                    <Button variant="ghost" size="sm" aria-label={`Open ${c.title}`} onClick={() => (c.tab ? setTab(c.tab) : onConfigure())}>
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

  return (
    <ScrollArea className="view" fade>
      <div className="view__inner settings">
        <header className="view__head">
          <div className="view__title">
            <h1><TileIcon icon={SettingsIcon} />Settings</h1>
            <p className="muted small">The model, email and people of this installation. Its data is on Configure.</p>
          </div>
        </header>
        <SegmentedControl
          aria-label="Settings"
          kind="tabs"
          variant="underline"
          size="sm"
          value={tab}
          onChange={setTab}
          options={[
            { value: "general" as Tab, label: "General" },
            { value: "model" as Tab, label: "Model" },
            { value: "email" as Tab, label: "Email" },
            ...(isAdmin ? [{ value: "users" as Tab, label: "Users", count: data.users.length }] : []),
          ]}
        />
        {body()}
      </div>
    </ScrollArea>
  );
}
