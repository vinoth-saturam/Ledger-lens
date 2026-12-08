/*
 * Test runs: the service runs the whole pipeline on the active dataset as a dry run, and each step on the canvas
 * shows what it really did and how long it took. Nothing is filed. Past runs are kept in the service's database.
 */
import { useState, useSyncExternalStore } from "react";
import { activity, api, onActivity, type ServerRun } from "@/lib/backend";
import { pipelineSteps } from "@/lib/catalog";
import { defOf, runOrder, type FlowNode, type Graph, type StepKind } from "@/lib/flow";
import { flush, useCaseId } from "@/lib/spec";
import { refresh } from "@/lib/workspace";

export type StepRunStatus = "queued" | "running" | "done" | "skipped";

export type StepRun = {
  id: string;
  title: string;
  kind: StepKind;
  status: StepRunStatus;
  /** When it started, in ms from the start of the run */
  at?: number;
  /** How long it took, in ms */
  ms?: number;
  /** Why it was skipped */
  reason?: string;
};

export type TestRun = {
  /** The service's id for this run; none when it was refused before starting */
  runId?: number;
  n: number;
  startedAt: number;
  status: "running" | "passed" | "skipped";
  steps: StepRun[];
  /** Total time, once done */
  ms?: number;
};

export const fmtMs = (ms: number) => (ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(2)}s`);

function stepOf(node: FlowNode, run: ServerRun, order: string[]): Omit<StepRun, "id" | "title" | "kind"> {
  const kind = defOf(node).kind;
  const running = run.state === "queued" || run.state === "running";
  if (node.off) return { status: "skipped", reason: "Switched off" };
  if (kind === "trigger") return { status: "done", ms: 0 };
  if (kind === "approval") return { status: "skipped", reason: "A person's step: the queue fills in live runs" };
  const id = node.type.replace(/^sg-/, "");
  if (!node.type.startsWith("sg-") || !order.includes(id)) return { status: "skipped", reason: "Not part of the pipeline" };
  if (running) {
    if (run.current === id && run.state === "running") return { status: "running" };
    return order.indexOf(id) < run.stepsDone ? { status: "done", ms: 0 } : { status: "queued" };
  }
  const step = run.steps[id];
  if (!step) return { status: "skipped", reason: run.errors[0] ?? "Did not run" };
  return step.status === "ok" ? { status: "done", ms: step.ms } : { status: "skipped", reason: step.error || "Did not run" };
}

function testRunOf(run: ServerRun, graph: Graph): TestRun {
  const order = pipelineSteps();
  let clock = 0;
  const steps = runOrder(graph).map((node) => {
    const s = stepOf(node, run, order);
    const at = s.status === "queued" ? undefined : clock;
    clock += s.ms ?? 0;
    return { id: node.id, title: node.title, kind: defOf(node).kind, at, ...s };
  });
  const running = run.state === "queued" || run.state === "running";
  return { runId: run.runId, n: run.n, startedAt: run.startedAt, status: running ? "running" : run.state === "ok" ? "passed" : "skipped", steps, ms: running ? undefined : run.ms };
}

export function useTestRuns(graph: Graph) {
  const server = useSyncExternalStore(onActivity, () => activity().testRuns);
  const [starting, setStarting] = useState(false);
  const [refused, setRefused] = useState<TestRun | null>(null);
  /** The flow the last run was started on: once it changes, the canvas stops showing that run's results */
  const [ranOn, setRanOn] = useState<Graph | null>(null);

  const stored = server.map((r) => testRunOf(r, graph));
  const runs = refused ? [refused, ...stored] : stored;
  const running = starting || stored[0]?.status === "running";

  const start = () => {
    if (running) return;
    setStarting(true);
    setRefused(null);
    setRanOn(graph);
    void flush()
      .then(() => api(`/studio/test-run?useCase=${useCaseId()}`, "POST"))
      .catch((e: unknown) => {
        const reason = e instanceof Error ? e.message : String(e);
        setRefused({ n: (server[0]?.n ?? 0) + 1, startedAt: Date.now(), status: "skipped", ms: 0, steps: [{ id: "trigger", title: "Not started", kind: "trigger", status: "skipped", reason }] });
      })
      .then(refresh)
      .finally(() => setStarting(false));
  };

  const latest = runs[0];
  const current = latest && (latest.status === "running" || ranOn === graph) ? latest : null;
  /** Each step's state in the run the canvas shows */
  const stepState: Record<string, { status: StepRunStatus; ms?: number }> = {};
  for (const s of current?.steps ?? []) if (s.status !== "queued") stepState[s.id] = { status: s.status, ms: s.ms };

  return { runs, running, start, current, stepState, tested: server[0]?.state === "ok" };
}
