/*
 * ShelfGuard live demo (Statement 3). Talks to demo/server.py, which runs the real use case.
 * Plan = a dry run (nothing is written). File = the same run with --no-dry-run, which writes dispute packs to
 * the outbox. "Break it on purpose" points the run at a data folder that does not exist, to show a failure.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Logo } from "@/components/studio/Logo";
import "@/styles/shelfguard.css";

const API = "http://127.0.0.1:8765/api";

type Step = { id: string; block: string; status: string; seconds?: number; detail?: string; error?: string };
type Evidence = { source: string; id: string; quote: string | null };
type Case = {
  deduction_id: string;
  retailer: string;
  date: string;
  agreements: string[];
  finding: string;
  reason: string;
  amount: number;
  route: "auto_filed" | "analyst";
  exception: string | null;
  decided_by: string;
  calculation: string;
  evidence: Evidence[];
};
type State = {
  status: "idle" | "running" | "waiting_approval" | "ok" | "failed" | "stopped";
  mode?: "plan" | "file";
  steps?: Step[];
  progress?: number;
  question?: string;
  error?: string | null;
  seconds?: number;
  model?: string;
  cost_usd?: number;
  model_calls?: number;
  total_cases?: number;
  valid?: number;
  auto_filed?: number;
  analyst?: number;
  cases?: Case[];
  filed?: { deduction_id: string; amount: number; pack_file: string }[];
};

const inr = (n: number) => (n ? "₹" + Math.round(n).toLocaleString("en-IN") : "—");
const REASONS: Record<string, string> = {
  duplicate: "Duplicate deduction",
  outside_dates: "Outside the promotion dates",
  wrong_stores: "Stores not in the agreement",
  below_compliance: "Below the compliance threshold",
  over_fee: "More than the agreed fee",
};
const EXCEPTIONS: Record<string, string> = {
  OVER_LIMIT: "Over the ₹2,00,000 filing limit",
  NO_AGREEMENT: "No agreement found",
  INSUFFICIENT_EVIDENCE: "Not enough evidence",
  MATCH_UNCLEAR: "Agreement match unclear",
  TERMS_NEEDS_REVIEW: "Terms need review",
  AGENT_CAP: "Agent review limit reached",
  AGENT_UNDECIDED: "Agent could not decide",
  MODEL_ERROR: "Model error",
  EVIDENCE_CHECK_FAILED: "Evidence check failed",
  PER_RUN_CAP: "Per-run filing cap reached",
};
const stepTone = (s: string): BadgeTone =>
  s === "ok" ? "success" : s === "failed" || s === "denied" ? "danger" : s === "waiting" ? "neutral" : "info";

async function call(path: string, body?: unknown): Promise<unknown> {
  const res = await fetch(API + path, body === undefined ? {} : { method: "POST", body: JSON.stringify(body) });
  return res.json();
}

export default function ShelfGuardPage() {
  const [state, setState] = useState<State>({ status: "idle" });
  const [online, setOnline] = useState<boolean | null>(null);
  const [tab, setTab] = useState<"auto_filed" | "analyst">("auto_filed");
  const [open, setOpen] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [planned, setPlanned] = useState(false);
  const busy = state.status === "running" || state.status === "waiting_approval";
  const timer = useRef<number | undefined>(undefined);

  const refresh = useCallback(async () => {
    try {
      const s = (await call("/state")) as State;
      setState(s);
      setOnline(true);
      if (s.status === "ok" && s.mode === "plan") setPlanned(true);
    } catch {
      setOnline(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    timer.current = window.setInterval(() => void refresh(), 700);
    return () => window.clearInterval(timer.current);
  }, [refresh]);

  const start = async (mode: "plan" | "file", data_dir?: string) => {
    setConfirming(false);
    setOpen(null);
    if (mode === "plan") setPlanned(false);
    await call("/run", { mode, data_dir });
    void refresh();
  };

  const cases = (state.cases ?? []).filter((c) => c.route === tab);
  const detail = (state.cases ?? []).find((c) => c.deduction_id === open);
  const done = state.status === "ok" || state.status === "failed" || state.status === "stopped";
  const total = state.steps?.length ?? 18;

  return (
    <div className="sg">
      <header className="sg-top">
        <Logo height={26} />
        <div>
          <h1>ShelfGuard</h1>
          <p>Which retailer promotion deductions were not earned, and what should be disputed?</p>
        </div>
        <Badge tone={online ? "success" : online === false ? "danger" : "neutral"} dot>
          {online ? "Connected to the runner" : online === false ? "Runner offline: start demo/server.py" : "Connecting"}
        </Badge>
      </header>

      <section className="sg-actions" aria-label="Run">
        <Button onClick={() => void start("plan")} disabled={busy || !online} loading={busy && state.mode === "plan"}>
          1. Plan a run (dry run)
        </Button>
        <Button
          variant="secondary"
          onClick={() => setConfirming(true)}
          disabled={busy || !online || !planned || !state.auto_filed}
        >
          2. File the disputes for real
        </Button>
        <Button variant="ghost" onClick={() => void start("plan", "data/does-not-exist")} disabled={busy || !online}>
          Break it on purpose
        </Button>
      </section>

      {confirming && (
        <Card className="sg-confirm">
          <p>
            <strong>File {state.auto_filed} disputes for {inr((state.cases ?? []).filter((c) => c.route === "auto_filed").reduce((a, c) => a + c.amount, 0))}?</strong>{" "}
            This is a live run: each case gets a dispute pack in the outbox. The {state.analyst} exception cases are not filed;
            they stay in the analyst queue.
          </p>
          <div className="sg-row">
            <Button onClick={() => void start("file")}>Yes, file them</Button>
            <Button variant="ghost" onClick={() => setConfirming(false)}>
              Not yet
            </Button>
          </div>
        </Card>
      )}

      {state.status === "waiting_approval" && (
        <Card className="sg-confirm">
          <p>
            <strong>Approval needed.</strong> {state.question}
          </p>
          <div className="sg-row">
            <Button onClick={() => void call("/approve", { answer: "yes" })}>Approve</Button>
            <Button variant="destructive" onClick={() => void call("/approve", { answer: "no" })}>
              Deny
            </Button>
          </div>
        </Card>
      )}

      {state.status === "failed" && (
        <Card className="sg-fail" role="alert">
          <Badge tone="danger">Run failed</Badge>
          <p>
            <strong>{state.error ?? "A step failed."}</strong>
          </p>
          <p>
            The run stopped and wrote nothing. Nothing was filed, and no partial result was left behind. Fix the cause
            and plan again.
          </p>
        </Card>
      )}

      {state.steps && (
        <section aria-label="Steps">
          <h2>
            The 18 steps{" "}
            <span className="sg-muted">
              {state.progress ?? 0} of {total}
              {state.seconds ? ` · ${state.seconds}s` : ""}
              {state.mode ? ` · ${state.mode === "plan" ? "dry run" : "live run"}` : ""}
            </span>
          </h2>
          <ol className="sg-steps">
            {state.steps.map((s0, i, all) => {
              // The runner reports a step when it finishes, so the first unfinished one is the one running
              const s = busy && s0.status === "waiting" && all.findIndex((x) => x.status === "waiting") === i ? { ...s0, status: "running" } : s0;
              return (
              <li key={s.id} className={`sg-step ${s.status}`}>
                <span className="sg-n">{i + 1}</span>
                <span className="sg-b">{s.block}</span>
                <Badge tone={stepTone(s.status)} live={s.status === "running"}>
                  {s.status}
                </Badge>
                <span className="sg-muted">{s.seconds ? `${s.seconds}s` : ""}</span>
              </li>
              );
            })}
          </ol>
        </section>
      )}

      {done && state.status === "ok" && (
        <>
          <section className="sg-tiles" aria-label="Result">
            <div className="sg-tile ok">
              <b>{state.auto_filed}</b>
              <span>filed automatically</span>
            </div>
            <div className="sg-tile gold">
              <b>{state.analyst}</b>
              <span>sent to the analyst queue</span>
            </div>
            <div className="sg-tile">
              <b>{state.valid}</b>
              <span>valid, not disputed</span>
            </div>
            <div className="sg-tile">
              <b>{state.seconds}s</b>
              <span>
                {state.model} · {state.model_calls} model calls · ${(state.cost_usd ?? 0).toFixed(2)}
              </span>
            </div>
          </section>

          {state.mode === "file" && (
            <Card className="sg-done">
              <Badge tone="success">Filed</Badge>
              <p>
                <strong>{state.filed?.length ?? 0} dispute packs written to the outbox.</strong> The same case is never
                filed twice: each one has an idempotency key.
              </p>
            </Card>
          )}

          <section aria-label="Cases">
            <h2>Cases</h2>
            <div className="sg-tabs" role="tablist">
              <button role="tab" aria-selected={tab === "auto_filed"} onClick={() => setTab("auto_filed")}>
                Filed automatically ({state.auto_filed})
              </button>
              <button role="tab" aria-selected={tab === "analyst"} onClick={() => setTab("analyst")}>
                Exception queue ({state.analyst})
              </button>
            </div>
            <div className="sg-tablebox">
              <table>
                <thead>
                  <tr>
                    <th>Deduction</th>
                    <th>Retailer</th>
                    <th>Why it is disputed</th>
                    <th className="num">Amount</th>
                    <th>{tab === "analyst" ? "Why a person must look" : "Decided by"}</th>
                  </tr>
                </thead>
                <tbody>
                  {cases.map((c) => (
                    <tr key={c.deduction_id} onClick={() => setOpen(c.deduction_id)} aria-selected={open === c.deduction_id}>
                      <td>
                        <button className="sg-link" onClick={() => setOpen(c.deduction_id)}>
                          {c.deduction_id}
                        </button>
                      </td>
                      <td>{c.retailer}</td>
                      <td>{REASONS[c.reason] ?? c.finding.replace(/_/g, " ")}</td>
                      <td className="num">{inr(c.amount)}</td>
                      <td>{tab === "analyst" ? (EXCEPTIONS[c.exception ?? ""] ?? c.exception) : c.decided_by}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {detail && (
            <Card className="sg-detail">
              <div className="sg-row">
                <h3>{detail.deduction_id}</h3>
                <Badge tone={detail.route === "auto_filed" ? "success" : "warning"}>
                  {detail.route === "auto_filed" ? "Filed automatically" : "Needs a person"}
                </Badge>
                <Button variant="ghost" size="sm" onClick={() => setOpen(null)}>
                  Close
                </Button>
              </div>
              <p>
                {detail.retailer} · {detail.date} · agreement {detail.agreements.join(", ") || "none"}
              </p>
              <p>
                <strong>{REASONS[detail.reason] ?? detail.finding}.</strong> Disputable amount {inr(detail.amount)}.
                {detail.exception ? ` Held back: ${EXCEPTIONS[detail.exception] ?? detail.exception}.` : ""}
              </p>
              {detail.calculation && <p className="sg-calc">{detail.calculation}</p>}
              <h4>Evidence</h4>
              <ul>
                {detail.evidence.map((e, i) => (
                  <li key={i}>
                    <code>{e.source}</code> {e.id}
                    {e.quote ? <> — “{e.quote}”</> : null}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}

      {state.status === "idle" && (
        <Card className="sg-empty">
          <p>
            Press <strong>Plan a run</strong>. The real 18-step chain runs on the demo data, takes about 10 seconds, and
            writes nothing. Then you can review the cases and file the safe ones.
          </p>
        </Card>
      )}
    </div>
  );
}
