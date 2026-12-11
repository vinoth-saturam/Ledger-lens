/*
 * Test runs: the service runs the whole pipeline on the active dataset as a dry run, and each step on the canvas
 * shows what it really did and how long it took. Nothing is filed. Past runs are kept in the service's database.
 */
import { useState, useSyncExternalStore } from "react";
import { activity, api, onActivity, type ServerRun } from "@/lib/backend";
import { pipelineSteps } from "@/lib/catalog";
import { defOf, runOrder, type FlowNode, type Graph, type StepKind } from "@/lib/flow";
import { ancestorsOf } from "@/lib/ports";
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

/** The id the service gives a card's step: the pipeline step for an sg- card, the card's own id for a core card */
export const stepIdOf = (node: FlowNode) => (node.type.startsWith("sg-") ? node.type.slice(3) : node.type.startsWith("core-") ? node.id : null);

/** One card's state in a run: waiting (queued) until its turn, running, then done (or skipped, with the reason) */
function stepOf(node: FlowNode, run: ServerRun, order: string[], graph: Graph): Omit<StepRun, "id" | "title" | "kind"> {
  const kind = defOf(node).kind;
  const running = run.state === "queued" || run.state === "running";
  if (node.off) return { status: "skipped", reason: "Switched off" };
  if (kind === "trigger") return { status: "done", ms: 0 };
  if (kind === "approval") return { status: "skipped", reason: "A person's step: the queue fills in live runs" };
  if (node.type === "upload") {
    const load = graph.nodes.find((n) => n.type === "sg-load" && !n.off);
    const connected = load && ancestorsOf(graph, load.id).has(node.id) && [...ancestorsOf(graph, node.id)].some((id) => graph.nodes.some((n) => n.id === id && n.type === "trigger" && !n.off));
    if (!connected || run.datasetId !== node.config.datasetId || !run.plan?.includes("load")) return { status: "skipped", reason: "Not a source for this run" };
    if (run.ended?.load === "ok") return { status: "done", ms: 0, reason: "Uploaded files supplied to Load the data" };
    if (run.state === "queued" || run.state === "running") return { status: "queued" };
    return { status: "skipped", reason: "Load the data did not read these files" };
  }
  const id = stepIdOf(node);
  // Before the service has said what the run takes, every step of the flow waits
  const plan = run.plan?.length ? run.plan : running ? null : order;
  if (!id || (plan && !plan.includes(id))) return { status: "skipped", reason: "Not part of this run" };
  if (running) {
    const ended = run.ended?.[id];
    if (ended === "ok") return { status: "done", ms: 0 };
    if (ended) return { status: "skipped", reason: ended === "failed" ? "Failed" : "Did not run" };
    // The service says which step it is on; before it says, the first one of the plan is the one starting
    if (run.state === "running" && (run.current ? run.current === id : plan?.[0] === id)) return { status: "running" };
    return { status: "queued" };
  }
  const step = run.steps[id];
  if (!step) return { status: "skipped", reason: run.errors[0] ?? "Did not run" };
  return step.status === "ok" ? { status: "done", ms: step.ms } : { status: "skipped", reason: step.error || "Did not run" };
}

function testRunOf(run: ServerRun, graph: Graph): TestRun {
  const order = pipelineSteps();
  let clock = 0;
  const steps = runOrder(graph).map((node) => {
    const s = stepOf(node, run, order, graph);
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

  // A run that is not a test run (Run now, a sandbox replay, "Run up to this step") shows on the canvas while it goes on
  const latestLine = useSyncExternalStore(onActivity, () => activity().latest);
  const other: ServerRun[] =
    latestLine && latestLine.mode !== "test" && (latestLine.state === "queued" || latestLine.state === "running")
      ? [{ runId: latestLine.id, n: (server[0]?.n ?? 0) + 1, startedAt: latestLine.at, state: latestLine.state, stepsDone: latestLine.stepsDone, current: latestLine.current, plan: latestLine.plan, ended: latestLine.ended, steps: {}, ms: 0, errors: [] }]
      : [];
  const stored = [...other, ...server].map((r) => testRunOf(r, graph));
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
  // While it runs every step of the run shows: waiting, running, done. A finished run shows only what happened
  for (const s of current?.steps ?? []) if (s.status !== "queued" || current?.status === "running") stepState[s.id] = { status: s.status, ms: s.ms };

  return { runs, running, start, current, stepState, tested: server[0]?.state === "ok" };
}
