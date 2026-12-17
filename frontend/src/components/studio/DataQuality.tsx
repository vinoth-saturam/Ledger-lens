/*
 * Configure → Data quality. Pick a dataset and check it: first the files a run cannot do without, then the normal checks
 * (names, copies, format, rows), and the verdict: is it fit for this use case? The checks are the service's
 * (service/quality.py), which runs the same row checks a run makes.
 *
 * Beside them, Qualdo: the data quality product recommended for watching the data continuously. It is a recommendation
 * with a link. The app does not connect to it and sends it nothing.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { AlertIcon, ArrowRightIcon, CheckIcon, ChevronDownIcon, MinusIcon, XIcon, type IconData } from "@/lib/icons";
import { Icon } from "./Icon";

type State = "pass" | "warn" | "fail" | "skipped";
export type Fit = "fit" | "review" | "not_fit";
export type Check = { id: string; title: string; what: string; state: State; detail: string; examples: { table: string; column: string; problem: string; rows: number; example: string }[] };
export type QualityPlan = { files: { name: string; ok: boolean; detail: string }[]; checks: Check[] };
export type Quality = QualityPlan & {
  verdict: { status: Fit; title: string; text: string };
  passed: number;
  deductions: { total: number; usable: number };
  checkedAt: number;
};

export const FIT: Record<Fit, { tone: "success" | "warning" | "danger"; label: string }> = {
  fit: { tone: "success", label: "Fit for use" },
  review: { tone: "warning", label: "Has gaps" },
  not_fit: { tone: "danger", label: "Not fit" },
};
const STATES: Record<State, { icon: IconData; label: string }> = {
  pass: { icon: CheckIcon, label: "Passed" },
  warn: { icon: AlertIcon, label: "Review" },
  fail: { icon: XIcon, label: "Failed" },
  skipped: { icon: MinusIcon, label: "Not checked" },
};
const TONES = { pass: "success", warn: "warning", fail: "danger", skipped: "neutral" } as const;

const QUALDO = "https://www.qualdo.ai/verticals/retail/";
const QUALDO_DEMO = "https://www.qualdo.ai/schedule-a-demo/";

/** What each side covers: this page checks one dataset when asked; Qualdo is for data that keeps arriving */
const COMPARE: [string, string, string][] = [
  ["When", "When you run the checks", "Through every pipeline run"],
  ["Looks at", "One dataset's files", "Freshness, schema and completeness of your pipelines"],
  ["Finds", "Rows that break a known rule", "Anomalies, and price and promotion drift"],
];

export const QualdoLogo = ({ small }: { small?: boolean }) => <img className="qualdo__logo" src="/logo-qualdo.png" alt="Qualdo" width={small ? 50 : 66} height={small ? 32 : 43} />;

/** The same recommendation in one line, for where the checks on the finished tables are shown */
export function QualdoLine() {
  return (
    <p className="qualdo-line small">
      <QualdoLogo small />
      <span>To watch these tables through every pipeline run, we recommend Qualdo. It is not connected to this app.</span>
      <a className="qualdo__link" href={QUALDO} target="_blank" rel="noreferrer noopener">See Qualdo for retail<Icon icon={ArrowRightIcon} size={14} /></a>
    </p>
  );
}

function QualdoCard({ found }: { found: boolean }) {
  return (
    <aside className="qualdo" aria-label="Recommended: Qualdo">
      <div className="qualdo__top">
        <QualdoLogo />
        <span className="muted small">Data quality and observability, by Saturam</span>
        <Badge tone="purple">Recommended</Badge>
      </div>
      <p className="small">
        {found
          ? "This check found problems after the files had already arrived. Qualdo is built to watch for problems like these all the time, on live data."
          : "These checks cover one dataset at one moment. When retailer data arrives every day, Qualdo keeps watching it."}
      </p>
      <table className="qualdo__table">
        <thead>
          <tr><th><span className="sr-only">Aspect</span></th><th>Checked here</th><th>With Qualdo</th></tr>
        </thead>
        <tbody>
          {COMPARE.map(([k, here, there]) => (
            <tr key={k}><th scope="row">{k}</th><td>{here}</td><td>{there}</td></tr>
          ))}
        </tbody>
      </table>
      <div className="qualdo__go">
        <a className="qualdo__link qualdo__link--main" href={QUALDO} target="_blank" rel="noreferrer noopener">See Qualdo for retail<Icon icon={ArrowRightIcon} size={14} /></a>
        <a className="qualdo__link" href={QUALDO_DEMO} target="_blank" rel="noreferrer noopener">Book a demo</a>
      </div>
      <p className="muted small">Not connected to this app. The links open qualdo.ai in a new tab; no data is sent.</p>
    </aside>
  );
}

/** How long each check is shown at work before its result, so the way through them can be followed */
const PACE = 1000;
/** A check that was not made has nothing to show */
const PACE_SKIPPED = 150;

type Opened = Record<string, boolean>;

/** A heading that opens and closes what is under it */
function Fold({ title, badge, open, onToggle, action, children }: { title: string; badge?: ReactNode; open: boolean; onToggle: () => void; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="dq__group" aria-label={title}>
      <div className="dq__grouphead">
        <h3><button type="button" className="dq__fold" aria-expanded={open} onClick={onToggle}><span className="dq__chev" aria-hidden><Icon icon={ChevronDownIcon} size={14} /></span>{title}</button></h3>
        {badge}
        {open && action && <span className="dq__groupgo">{action}</span>}
      </div>
      {open && children}
    </section>
  );
}

/**
 * Checks as steps on a line, each with its tick, opened for what was checked and found. `at`: the one being made now;
 * the ones after it are still waiting. `waiting`: nothing has been checked yet. A step opens by itself while it is
 * made and stays open when it found something; `opened` is what the reader opened or closed.
 */
export function QualitySteps({ checks, waiting, at, opened, onOpen }: { checks: Check[]; waiting?: boolean; at?: number; opened: Opened; onOpen: (id: string, open: boolean) => void }) {
  return (
    <ol className="dq__steps">
      {checks.map((c, i) => {
        const now = at === i;
        const later = waiting || (at !== undefined && i > at);
        const done = !now && !later;
        const open = opened[c.id] ?? (now || (done && (c.state === "fail" || c.state === "warn")));
        return (
          <li key={c.id} className="dq__step" data-state={done ? c.state : undefined} data-now={now || undefined} data-later={later || undefined}>
            <span className="dq__dot" aria-hidden>{now ? <Spinner size={14} /> : <Icon icon={later ? MinusIcon : STATES[c.state].icon} size={13} />}</span>
            <div className="dq__body">
              <button type="button" className="dq__title" aria-expanded={open} onClick={() => onOpen(c.id, !open)}>
                <strong>{c.title}</strong>
                {now ? <Badge tone="info">Checking…</Badge> : later ? <span className="muted small">{waiting ? "" : "Waiting"}</span> : <Badge tone={TONES[c.state]}>{STATES[c.state].label}</Badge>}
                <span className="dq__brief muted small">{done && !open ? c.detail : ""}</span>
                <span className="dq__chev" aria-hidden><Icon icon={ChevronDownIcon} size={14} /></span>
              </button>
              {open && (
                <div className="dq__more">
                  <span className="muted small">{c.what}</span>
                  {done && c.detail && <span className="small">{c.detail}</span>}
                  {done && c.examples.length > 0 && (
                    <div className="rtable">
                      <table>
                        <thead><tr><th>Where</th><th>Part</th><th>Problem</th><th data-num>Rows</th><th>Example id</th></tr></thead>
                        <tbody>
                          {c.examples.map((e) => (
                            <tr key={`${e.table}.${e.column}.${e.problem}`}><td>{e.table}</td><td>{e.column || "id"}</td><td data-long>{e.problem}</td><td data-num>{e.rows.toLocaleString("en-IN")}</td><td className="mono">{e.example || "–"}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Opens or closes every step at once */
export function OpenAll({ checks, opened, onAll }: { checks: Check[]; opened: Opened; onAll: (opened: Opened) => void }) {
  const all = checks.every((c) => opened[c.id]);
  return <Button size="sm" variant="ghost" onClick={() => onAll(Object.fromEntries(checks.map((c) => [c.id, !all])))}>{all ? "Close all" : "Open all"}</Button>;
}

type Choice = { value: string; label: string; description: string };

export function DataQuality({ choices, chosen, onChoose, plan, quality, busy, ready, onSettled, error, canRun, onRun, onUse }: {
  choices: Choice[];
  chosen: Choice;
  onChoose: (value: string) => void;
  plan: QualityPlan;
  quality: Quality | null;
  /** From the press of the button until the last step has been shown */
  busy: boolean;
  /** The result is here: its steps can be shown */
  ready: boolean;
  onSettled: () => void;
  error: string;
  canRun: boolean;
  onRun: () => void;
  /** Makes it the active dataset; left out when it already is, or for someone who may not */
  onUse?: () => void;
}) {
  const [at, setAt] = useState(0);
  const [opened, setOpened] = useState<Opened>({});
  const [folds, setFolds] = useState({ files: true, checks: true });
  const root = useRef<HTMLDivElement>(null);
  /** The page follows the step being made until the reader scrolls on their own */
  const follow = useRef(false);

  const showing = busy && ready && !!quality;
  const shown = quality && (!busy || ready) ? quality : plan;
  const waiting = !busy && !quality;
  const total = shown.checks.length;

  useEffect(() => {
    if (!busy) return;
    setAt(0);
    setOpened({});
    setFolds({ files: true, checks: true });
    follow.current = true;
    const stop = () => { follow.current = false; };
    window.addEventListener("wheel", stop, { passive: true });
    window.addEventListener("touchmove", stop, { passive: true });
    return () => {
      window.removeEventListener("wheel", stop);
      window.removeEventListener("touchmove", stop);
    };
  }, [busy]);

  // One step after another: each is shown at work, then with its result
  const settled = useRef(onSettled);
  settled.current = onSettled;
  const pace = shown.checks[at]?.state === "skipped" ? PACE_SKIPPED : PACE;
  useEffect(() => {
    if (!showing) return;
    const timer = window.setTimeout(() => (at + 1 >= total ? settled.current() : setAt(at + 1)), pace);
    return () => window.clearTimeout(timer);
  }, [showing, at, total, pace]);

  const toView = (selector: string) => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    root.current?.querySelector(selector)?.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
  };
  useEffect(() => {
    if (busy && follow.current) toView(at === 0 ? ".dq__verdict" : "[data-now]");
  }, [busy, at]);
  const was = useRef(busy);
  useEffect(() => {
    if (was.current && !busy && follow.current) toView(".dq__verdict");
    was.current = busy;
  }, [busy]);

  const verdict = busy ? undefined : quality?.verdict;
  const required = shown.checks[0];
  const steps = shown.checks.slice(1);
  const filesDone = !waiting && (!busy || at > 0);
  const there = shown.files.filter((f) => f.ok).length;
  return (
    <div className="dq" ref={root}>
      <div className="dq__main">
        <div className="dq__pick">
          <Select size="sm" label="Dataset to check" options={choices} value={chosen.value} disabled={busy} onChange={onChoose} />
          <Button size="sm" disabled={!canRun || busy} loading={busy} onClick={onRun}>{quality ? "Check again" : "Run checks"}</Button>
        </div>
        {error && <p className="small runs__err" role="alert">{error}</p>}
        <div className="dq__verdict" data-fit={verdict?.status} role="status">
          {busy ? (
            <>
              <span className="dq__verdicttext">
                <strong>{`Checking ${chosen.label}`}</strong>
                <span className="small">{`Step ${at + 1} of ${total}: ${shown.checks[at]?.title ?? ""}`}</span>
              </span>
              {showing && <Button size="sm" variant="ghost" onClick={onSettled}>Skip to the result</Button>}
              <span className="dq__bar" aria-hidden><i style={{ width: `${((at + (showing ? 1 : 0)) / total) * 100}%` }} /></span>
            </>
          ) : verdict && quality ? (
            <>
              <span className="dq__verdicttext">
                <strong>{verdict.title}</strong>
                <span className="small">{verdict.text}</span>
              </span>
              {onUse && verdict.status !== "not_fit" && <Button size="sm" variant="secondary" onClick={onUse}>Use this data</Button>}
              <span className="dq__score"><strong>{`${quality.passed} of ${total}`}</strong><span className="muted small">checks passed</span></span>
            </>
          ) : (
            <span className="dq__verdicttext">
              <strong>Not checked yet</strong>
              <span className="small">{canRun ? "Run the checks to see whether a run can use this dataset." : "An admin or a deductions analyst can run the checks."}</span>
            </span>
          )}
        </div>
        <Fold
          title="First: the files a run needs"
          open={folds.files}
          onToggle={() => setFolds((f) => ({ ...f, files: !f.files }))}
          badge={busy && at === 0 ? <Badge tone="info">Checking…</Badge> : filesDone && required ? <Badge tone={TONES[required.state]}>{`${there} of ${shown.files.length} attached`}</Badge> : undefined}
        >
          <ul className="dq__files" data-now={(busy && at === 0) || undefined}>
            {shown.files.map((f) => (
              <li key={f.name} data-state={!filesDone ? undefined : f.ok ? "pass" : "fail"}>
                <span className="dq__dot" aria-hidden>{busy && at === 0 ? <Spinner size={14} /> : <Icon icon={!filesDone ? MinusIcon : f.ok ? CheckIcon : XIcon} size={13} />}</span>
                <span className="dq__file"><span className="mono">{f.name}</span><span className="muted small">{!filesDone ? (busy ? "Looking for it…" : "Needed") : f.ok ? `Attached · ${f.detail}` : f.detail}</span></span>
              </li>
            ))}
          </ul>
        </Fold>
        <Fold
          title="Then: the quality checks"
          open={folds.checks}
          onToggle={() => setFolds((f) => ({ ...f, checks: !f.checks }))}
          badge={filesDone && !busy ? <Badge tone={steps.some((c) => c.state === "fail") ? "danger" : steps.some((c) => c.state === "warn") ? "warning" : "success"}>{`${steps.filter((c) => c.state === "pass").length} of ${steps.length} passed`}</Badge> : undefined}
          action={<OpenAll checks={steps} opened={opened} onAll={setOpened} />}
        >
          <QualitySteps checks={steps} waiting={waiting} at={busy ? at - 1 : undefined} opened={opened} onOpen={(id, open) => setOpened((o) => ({ ...o, [id]: open }))} />
        </Fold>
        {quality && !busy && <p className="muted small dq__when">{`Checked ${new Date(quality.checkedAt).toLocaleString()}. The files were not changed.`}</p>}
      </div>
      <QualdoCard found={!!verdict && verdict.status !== "fit"} />
    </div>
  );
}
