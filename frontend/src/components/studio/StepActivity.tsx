/*
 * What a step really did, in its properties panel: the last time it ran (status, time, model calls, what it read and
 * wrote, its notes and decisions, and a sample of what it handed on), and a way to run the pipeline up to it.
 * The Trigger step can also try its email notification here.
 */
import { useEffect, useState, useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { activity, api, onActivity, type StepDetail } from "@/lib/backend";
import { modeName, stateTone, when } from "@/lib/format";
import { ChevronRightIcon, MailIcon, PlayIcon } from "@/lib/icons";
import { flush, useCaseId } from "@/lib/spec";
import { fmtMs } from "@/lib/useTestRuns";
import { refresh } from "@/lib/workspace";
import { Icon } from "./Icon";

const stamp = () => {
  const l = activity().latest;
  return l ? `${l.id}:${l.state}` : "";
};

/** The step's last run, read again whenever a run starts or ends */
export function useStepDetail(stepId: string | null) {
  const run = useSyncExternalStore(onActivity, stamp);
  const useCase = useCaseId();
  const [detail, setDetail] = useState<StepDetail | null | undefined>(undefined);
  useEffect(() => {
    if (!stepId || !useCase) return setDetail(null);
    let stop = false;
    api<{ detail: StepDetail | null }>(`/studio/steps/${stepId}?useCase=${useCase}`).then(
      (r) => !stop && setDetail(r.detail),
      () => !stop && setDetail(null),
    );
    return () => {
      stop = true;
    };
  }, [stepId, useCase, run]);
  return detail;
}

/** One record of a read, write or decision, as one line */
const line = (r: Record<string, unknown>) =>
  Object.entries(r)
    .filter(([, v]) => v !== null && v !== "")
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ");

function Fold({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <details className="psec__fold">
      <summary className="psec__summary">
        <Icon icon={ChevronRightIcon} size={14} className="psec__chev" />
        <span className="small">{title}</span>
        {note && <span className="small muted psec__summary-note">{note}</span>}
      </summary>
      <div className="psec__body">{children}</div>
    </details>
  );
}

function Lines({ items }: { items: string[] }) {
  return (
    <ul className="loglines">
      {items.map((t, i) => (
        <li key={i} className="small">{t}</li>
      ))}
    </ul>
  );
}

export function StepActivity({ stepId, detail }: { stepId: string; detail: StepDetail | null | undefined }) {
  const latest = useSyncExternalStore(onActivity, () => activity().latest);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const busy = starting || latest?.state === "running" || latest?.state === "queued";

  const run = () => {
    setStarting(true);
    setError("");
    void flush()
      .then(() => api(`/studio/test-run?useCase=${useCaseId()}&until=${stepId}`, "POST"))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .then(refresh)
      .finally(() => setStarting(false));
  };

  return (
    <section className="psec" aria-label="Last run">
      <header className="psec__head">
        <h3 className="eyebrow">Last run</h3>
        {detail && <Badge tone={stateTone(detail.status)} dot>{detail.status}</Badge>}
      </header>
      <div className="psec__body">
        <Button variant="secondary" size="sm" icon={<Icon icon={PlayIcon} />} loading={busy} onClick={run}>
          Run up to this step
        </Button>
        <p className="muted small">A dry run on the active dataset. Nothing is filed or sent.</p>
        {error && <p className="small runs__err" role="alert">{error}</p>}
        {detail === null && <p className="muted small">This step hasn't run yet.</p>}
        {detail && (
          <>
            <dl className="report__facts">
              <dt className="muted small">Run</dt>
              <dd>{`${modeName[detail.run.mode]} #${detail.run.id} · ${when(detail.run.at)}`}</dd>
              <dt className="muted small">Time</dt>
              <dd>{fmtMs(Math.round(detail.seconds * 1000))}</dd>
              <dt className="muted small">Model calls</dt>
              <dd>{detail.modelCalls ? `${detail.modelCalls} · $${detail.costUsd.toFixed(4)}` : "None: rules only"}</dd>
            </dl>
            {detail.error && <CodeBlock code={detail.error} wrap maxHeight={160} />}
            {detail.notes.length > 0 && <Lines items={detail.notes} />}
            {detail.reads.length > 0 && (
              <Fold title="Read" note={String(detail.reads.length)}>
                <Lines items={detail.reads.map(line)} />
              </Fold>
            )}
            {detail.writeCount > 0 && (
              <Fold title="Wrote" note={String(detail.writeCount)}>
                <Lines items={detail.writes.map(line)} />
              </Fold>
            )}
            {detail.decisionCount > 0 && (
              <Fold title="Decisions" note={detail.decisionCount > detail.decisions.length ? `${detail.decisions.length} of ${detail.decisionCount}` : String(detail.decisionCount)}>
                <Lines items={detail.decisions.map(line)} />
              </Fold>
            )}
          </>
        )}
      </div>
    </section>
  );
}

/** On the Trigger step: try the email with the addresses typed above */
export function TestNotification() {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const send = () => {
    setBusy(true);
    setResult(null);
    void flush()
      .then(() => api<{ status: string; detail: string; file: string }>(`/studio/notify-test?useCase=${useCaseId()}`, "POST"))
      .then(
        (r) => setResult({ ok: r.status !== "failed", text: `${r.detail}${r.file ? ` · outbox/app/${r.file}` : ""}` }),
        (e: unknown) => setResult({ ok: false, text: e instanceof Error ? e.message : String(e) }),
      )
      .finally(() => setBusy(false));
  };
  return (
    <section className="psec" aria-label="Notification">
      <header className="psec__head">
        <h3 className="eyebrow">Notification</h3>
      </header>
      <div className="psec__body">
        <Button variant="secondary" size="sm" icon={<Icon icon={MailIcon} />} loading={busy} onClick={send}>
          Send a test email
        </Button>
        {result && <p className={result.ok ? "small" : "small runs__err"} role="status">{result.text}</p>}
        <p className="muted small">The mail server is set in the service's .env file, never here. Configure shows how it's set.</p>
      </div>
    </section>
  );
}
