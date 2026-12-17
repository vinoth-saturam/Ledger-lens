/*
 * Configure → Data quality. The basic checks of one dataset as steps, and the verdict: is it fit for this use case? The
 * checks are the service's (service/quality.py), which runs the same row checks a run makes.
 *
 * Beside them, Qualdo: the data quality product recommended for watching the data continuously. It is a recommendation
 * with a link. The app does not connect to it and sends it nothing.
 */
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { AlertIcon, ArrowRightIcon, CheckIcon, MinusIcon, ShieldCheckIcon, XIcon, type IconData } from "@/lib/icons";
import { Icon } from "./Icon";

type State = "pass" | "warn" | "fail" | "skipped";
export type Fit = "fit" | "review" | "not_fit";
export type Quality = {
  verdict: { status: Fit; title: string; text: string };
  passed: number;
  checks: { id: string; title: string; what: string; state: State; detail: string; examples: { table: string; column: string; problem: string; rows: number; example: string }[] }[];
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
  ["When", "Once, when you press Run checks", "Through every pipeline run"],
  ["Looks at", "One dataset's files", "Freshness, schema and completeness of your pipelines"],
  ["Finds", "Rows that break a known rule", "Anomalies, and price and promotion drift"],
];

function QualdoCard({ found }: { found: boolean }) {
  return (
    <aside className="qualdo" aria-label="Recommended: Qualdo">
      <div className="qualdo__top">
        <span className="qualdo__mark" aria-hidden><Icon icon={ShieldCheckIcon} size={18} /></span>
        <span>
          <strong>Qualdo</strong>
          <span className="muted small">Data quality and observability, by Saturam</span>
        </span>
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

export function DataQuality({ name, quality, busy, error, canRun, onRun }: { name: string; quality: Quality | null; busy: boolean; error: string; canRun: boolean; onRun: () => void }) {
  const verdict = quality?.verdict;
  return (
    <div className="dq">
      <div className="dq__main">
        {error && <p className="small runs__err" role="alert">{error}</p>}
        <div className="dq__verdict" data-fit={busy ? undefined : verdict?.status} role="status">
          {busy ? (
            <span className="dq__busy"><Spinner size={16} /><strong>{`Checking ${name}…`}</strong></span>
          ) : verdict ? (
            <>
              <span className="dq__verdicttext">
                <strong>{verdict.title}</strong>
                <span className="small">{verdict.text}</span>
              </span>
              <span className="dq__score"><strong>{`${quality.passed} of ${quality.checks.length}`}</strong><span className="muted small">checks passed</span></span>
            </>
          ) : (
            <span className="dq__verdicttext">
              <strong>Not checked yet</strong>
              <span className="small">{canRun ? "Run the checks to see whether a run can use this dataset." : "An admin or a deductions analyst can run the checks."}</span>
            </span>
          )}
        </div>
        {quality && !busy && (
          <ol className="dq__steps">
            {quality.checks.map((c, i) => (
              <li key={c.id} className="dq__step" data-state={c.state}>
                <span className="dq__dot" aria-hidden><Icon icon={STATES[c.state].icon} size={13} /></span>
                <div className="dq__body">
                  <span className="dq__title"><strong>{`${i + 1}. ${c.title}`}</strong><Badge tone={TONES[c.state]}>{STATES[c.state].label}</Badge></span>
                  <span className="muted small">{c.what}</span>
                  <span className="small">{c.detail}</span>
                  {c.examples.length > 0 && (
                    <details className="small">
                      <summary>Show what was found</summary>
                      <div className="rtable">
                        <table>
                          <thead><tr><th>File</th><th>Column</th><th>Problem</th><th data-num>Rows</th><th>Example id</th></tr></thead>
                          <tbody>
                            {c.examples.map((e) => (
                              <tr key={`${e.table}.${e.column}.${e.problem}`}><td>{e.table}</td><td>{e.column || "id"}</td><td data-long>{e.problem}</td><td data-num>{e.rows.toLocaleString("en-IN")}</td><td className="mono">{e.example}</td></tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </details>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
        <div className="dq__foot">
          <span className="muted small">{quality && !busy ? `Checked ${new Date(quality.checkedAt).toLocaleString()}. The files were not changed.` : ""}</span>
          <Button size="sm" variant={quality ? "secondary" : "primary"} disabled={!canRun || busy} onClick={onRun}>{quality ? "Run checks again" : "Run checks"}</Button>
        </div>
      </div>
      <QualdoCard found={!!verdict && verdict.status !== "fit"} />
    </div>
  );
}
