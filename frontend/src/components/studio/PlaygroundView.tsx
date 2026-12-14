/*
 * Playground: ask anything about this application, in your own words. Unlike the Assistant (one page, its steps and
 * its guide) it reads everything the installation holds: every use case, Business Area and Subject Area, KPI and its
 * value, dataset and table, run, report, the analyst queue and the dispute ledger, and how the model, the warehouse
 * and the graph are connected. The server finds what matches the question in the database and the project's
 * documents, and the model in .env writes the answer from that alone (service/playground.py).
 *
 * The bar above the box narrows a question: a use case, a Business Area, a Subject Area, or chosen KPIs. What is
 * chosen is given to the model in full, so "which KPIs does this have, and what are their values" is answered for
 * that scope. The conversation is kept for the browser session.
 */
import { useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { MessageActions } from "@/components/ui/message-actions";
import { Popover } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select } from "@/components/ui/select";
import { TextArea } from "@/components/ui/text-area";
import { ThinkingLoader } from "@/components/ui/thinking-loader";
import { ApiError } from "@/lib/backend";
import { ChevronDownIcon, MessageIcon, PlusIcon, SendIcon, XIcon } from "@/lib/icons";
import { useSession } from "@/lib/session";
import {
  NO_OPTIONS,
  askPlayground,
  fetchScopes,
  historyOf,
  load,
  save,
  scopeText,
  starters,
  type Scope,
  type ScopeOptions,
  type Turn,
} from "@/lib/playground";
import { Icon } from "./Icon";
import { Markdown } from "./Markdown";

const ALL = "__all";
const hello = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};
const PHASES = ["Reading the scope you chose", "Searching KPIs, runs, reports and data sources", "Writing the answer"];
const money = (v: number | null, unit: string) => (v === null ? "no value yet" : `${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${unit ? ` ${unit}` : ""}`);

function plainText(t: Turn) {
  const r = t.reply;
  return [r?.answer ?? "", ...(r?.points ?? []).map((p) => `• ${p}`)].filter(Boolean).join("\n");
}

/** The KPIs of the chosen Business and Subject Area, to tick one or more */
function KpiPicker({ options, scope, onChange }: { options: ScopeOptions["kpis"]; scope: Scope; onChange: (ids: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const label = scope.kpis.length ? `${scope.kpis.length} KPI${scope.kpis.length === 1 ? "" : "s"} chosen` : "All KPIs";
  return (
    <span className="anchor pg__kpi">
      <Button variant="secondary" size="md" aria-haspopup="dialog" aria-expanded={open} disabled={!options.length} onClick={() => setOpen((o) => !o)} icon={<Icon icon={ChevronDownIcon} />}>
        {options.length ? label : "No KPIs yet"}
      </Button>
      <Popover open={open} onClose={() => setOpen(false)} side="top" align="start" width={440} aria-label="Choose KPIs" title="Choose KPIs" description="Tick the KPIs to ask about. None ticked means all of the chosen area.">
        <ul className="pg__kpilist">
          {options.map((k) => (
            <li key={k.id}>
              <label className="pg__kpirow">
                <input type="checkbox" checked={scope.kpis.includes(k.id)} onChange={(e) => onChange(e.target.checked ? [...scope.kpis, k.id].slice(0, 12) : scope.kpis.filter((x) => x !== k.id))} />
                <span className="pg__kpiname">{k.name}</span>
                <Badge size="sm" tone={k.status === "approved" ? "success" : k.status === "rejected" ? "danger" : "info"}>
                  {k.status === "proposed" ? "suggested" : k.status}
                </Badge>
                <span className="muted small pg__kpival">{money(k.value, k.unit)}</span>
              </label>
            </li>
          ))}
        </ul>
        {scope.kpis.length > 0 && (
          <Button variant="ghost" size="sm" onClick={() => onChange([])}>
            Clear the choice
          </Button>
        )}
      </Popover>
    </span>
  );
}

export function PlaygroundView({ current }: { current: number | null }) {
  const session = useSession();
  const saved = useRef(load());
  const [turns, setTurns] = useState<Turn[]>(saved.current.turns);
  const [scope, setScope] = useState<Scope>(saved.current.scope);
  const [options, setOptions] = useState<ScopeOptions>(NO_OPTIONS);
  const [loadError, setLoadError] = useState("");
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.status === "pending");

  useEffect(() => {
    save({ turns, scope });
  }, [turns, scope]);
  useEffect(() => {
    let live = true;
    setLoadError("");
    fetchScopes(scope.useCase)
      .then((o) => live && setOptions(o))
      .catch((e: unknown) => live && setLoadError(e instanceof ApiError ? e.message : "The choices could not be loaded."));
    return () => {
      live = false;
    };
  }, [scope.useCase]);
  useEffect(() => {
    if (turns.length) end.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  const area = options.areas.find((a) => a.key === scope.area);
  const kpisHere = useMemo(
    () => options.kpis.filter((k) => (scope.area && scope.subject ? k.areaKey === `${scope.area}/${scope.subject}` : scope.area ? k.areaKey.startsWith(`${scope.area}/`) : true)),
    [options.kpis, scope.area, scope.subject],
  );
  const pick = (next: Partial<Scope>) => setScope((s) => ({ ...s, ...next }));
  const chosen = scope.useCase || scope.area || scope.kpis.length;

  const ask = (raw: string) => {
    const question = raw.trim();
    if (!question || busy) return;
    const id = `${Date.now()}-${turns.length}`;
    const turn: Turn = { id, question, scope, scopeText: scopeText(options, scope), status: "pending", at: Date.now() };
    const history = historyOf(turns);
    setTurns((t) => [...t, turn]);
    setText("");
    askPlayground(question, scope, history)
      .then((reply) => setTurns((t) => t.map((x) => (x.id === id ? { ...x, status: reply.source === "none" ? "error" : "done", reply, error: reply.source === "none" ? `The question was not asked: ${reply.reason ?? "try again"}.` : undefined } : x))))
      .catch((e: unknown) => setTurns((t) => t.map((x) => (x.id === id ? { ...x, status: "error", error: e instanceof ApiError ? e.message : "The Playground could not be reached." } : x))));
  };

  const starter = starters(options, scope);
  const last = turns[turns.length - 1];
  const follow = last?.status === "done" ? (last.reply?.followUps ?? []) : [];

  return (
    <div className="pg">
      <header className="pg__head">
        <div className="pg__title">
          <h1>
            <Icon icon={MessageIcon} /> Playground
          </h1>
          <p className="muted small">Ask anything about ROIzor Studio.</p>
        </div>
        <div className="pg__meta">
          <Badge tone={options.model ? "success" : "warning"} dot>
            {options.model ? options.model : "No model: answers list the data"}
          </Badge>
          {options.dataset && <Badge tone="neutral">{`Data: ${options.dataset}`}</Badge>}
          <Button variant="ghost" size="sm" icon={<Icon icon={PlusIcon} />} disabled={busy || !turns.length} onClick={() => setTurns([])}>
            New chat
          </Button>
        </div>
      </header>

      <ScrollArea className="pg__scroll" fade>
        <div className="pg__inner">
          {!turns.length && (
            <section className="pg__welcome" aria-label="Where to start">
              <h2>{`${hello()}${session?.name ? `, ${session.name.split(" ")[0]}` : ""}. What would you like to know?`}</h2>
              <p className="muted">
                Ask about anything in ROIzor Studio: use cases, Business and Subject Areas, KPIs and their values, reports, runs, the analyst queue and data sources. I read the live data each time, so figures are as of now.
              </p>
              <p className="muted small">
                {chosen ? `Narrowed to ${scopeText(options, scope)}. Use "Clear scope" below to ask about all of ROIzor Studio.` : "Use the choices below the box to narrow a question to one use case, area or KPIs."}
              </p>
              <div className="pg__starters">
                {starter.map((s) => (
                  <Button key={s} variant="secondary" size="md" disabled={busy} onClick={() => ask(s)}>
                    {s}
                  </Button>
                ))}
              </div>
            </section>
          )}
          <ol className="pg__log">
            {turns.map((t) => (
              <li key={t.id} className="pg__turn">
                <div className="pg__q">
                  <p>{t.question}</p>
                  <span className="muted small">{`Scope: ${t.scopeText}`}</span>
                </div>
                <div className="pg__a" aria-live="polite" aria-busy={t.status === "pending"}>
                  {t.status === "pending" && <ThinkingLoader size="sm" variant="plain" phases={PHASES} interval={1400} />}
                  {t.status === "error" && (
                    <div className="pg__error" role="alert">
                      <p>{t.error}</p>
                      <Button variant="secondary" size="sm" disabled={busy} onClick={() => ask(t.question)}>
                        Try again
                      </Button>
                    </div>
                  )}
                  {t.status === "done" && t.reply && (
                    <>
                      {t.reply.source === "data" && <p className="muted small pg__note">{`${(t.reply.reason ?? "No model").replace(/^./, (c) => c.toUpperCase())}: this is the matching data, not a written answer.`}</p>}
                      <Markdown text={t.reply.answer ?? ""} />
                      {(t.reply.points ?? []).length > 0 && (
                        <ul className="pg__points">
                          {t.reply.points?.map((p, i) => (
                            <li key={i}>
                              <Markdown text={p} />
                            </li>
                          ))}
                        </ul>
                      )}
                      {t.reply.enoughContext === false && <p className="muted small pg__note">The application did not hold enough on this to answer fully.</p>}
                      {t.reply.source === "model" && t.reply.input_tokens !== undefined && (
                        <details className="muted small pg__usage" aria-label="Model usage">
                          <summary>Model usage</summary>
                          <p>{`${t.reply.model ?? "Model"}: ${t.reply.input_tokens.toLocaleString()} tokens in, ${(t.reply.output_tokens ?? 0).toLocaleString()} out · $${(t.reply.cost_usd ?? 0).toFixed(4)} at $${t.reply.price_in_per_mtok} / $${t.reply.price_out_per_mtok} per million tokens${t.reply.price_is_placeholder ? " (placeholder price)" : ""}`}</p>
                        </details>
                      )}
                      {(t.reply.sources ?? []).length > 0 && (
                        <p className="muted small pg__sources" aria-label="Sources">
                          {`Based on: ${[...new Set(t.reply.sources?.map((s) => s.title))].join(" · ")}`}
                        </p>
                      )}
                      {t.reply.source === "model" && t.reply.model && <p className="muted small pg__sources">{`Written by ${t.reply.model} from the data above. Check the figures against the report before acting on them.`}</p>}
                      <MessageActions text={plainText(t)} actions={["copy", "feedback"]} label="Answer actions" />
                    </>
                  )}
                </div>
              </li>
            ))}
          </ol>
          {follow.length > 0 && (
            <div className="pg__starters" aria-label="Ask next">
              {follow.map((s) => (
                <Button key={s} variant="ghost" size="sm" disabled={busy} onClick={() => ask(s)}>
                  {s}
                </Button>
              ))}
            </div>
          )}
          <div ref={end} />
        </div>
      </ScrollArea>

      <footer className="pg__composer">
        <div className="pg__scope" role="group" aria-label="Scope of the question">
          <Select
            size="md"
            aria-label="Use case"
            value={scope.useCase ? String(scope.useCase) : ALL}
            options={[{ value: ALL, label: "All use cases" }, ...options.useCases.map((u) => ({ value: String(u.id), label: u.title, description: u.id === current ? "open now" : u.stage }))]}
            onChange={(v) => {
              const uc = options.useCases.find((u) => String(u.id) === v);
              pick({ useCase: uc ? uc.id : null, area: uc?.area || scope.area, subject: uc ? (uc.subjects[0] ?? null) : scope.subject, kpis: [] });
            }}
          />
          <Select
            size="md"
            aria-label="Business Area"
            value={scope.area ?? ALL}
            options={[{ value: ALL, label: "All Business Areas" }, ...options.areas.map((a) => ({ value: a.key, label: a.name }))]}
            onChange={(v) => pick({ area: v === ALL ? null : v, subject: null, kpis: [] })}
          />
          <Select
            size="md"
            aria-label="Subject Area"
            disabled={!area}
            value={scope.subject ?? ALL}
            options={[{ value: ALL, label: area ? "All Subject Areas" : "Pick a Business Area first" }, ...(area?.subjects ?? []).map((s) => ({ value: s.key, label: s.name }))]}
            onChange={(v) => pick({ subject: v === ALL ? null : v, kpis: [] })}
          />
          <KpiPicker options={kpisHere} scope={scope} onChange={(kpis) => pick({ kpis })} />
          {chosen ? (
            <Button variant="ghost" size="md" icon={<Icon icon={XIcon} />} onClick={() => setScope({ useCase: null, area: null, subject: null, kpis: [] })}>
              Clear scope
            </Button>
          ) : null}
        </div>
        {loadError && (
          <p className="pg__error small" role="alert">
            {loadError}
          </p>
        )}
        <TextArea
          aria-label="Ask the Playground"
          placeholder={chosen ? `Ask about ${scopeText(options, scope)}…` : "Ask about any use case, KPI, report, run or data source…"}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // Enter asks; Shift + Enter is a new line; Enter that confirms an IME composition is left alone
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              ask(text);
            }
          }}
          minRows={2}
          maxRows={6}
          maxLength={1000}
        />
        <div className="pg__foot">
          <span className="muted small" aria-live="polite">
            {busy ? "Answering… you can ask again in a moment" : <><kbd>Enter</kbd> to ask · <kbd>Shift</kbd> + <kbd>Enter</kbd> for a new line</>}
          </span>
          <Button variant="primary" size="sm" icon={<Icon icon={SendIcon} />} disabled={!text.trim() || busy} onClick={() => ask(text)}>
            Ask
          </Button>
        </div>
      </footer>
    </div>
  );
}
