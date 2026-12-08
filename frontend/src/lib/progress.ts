/*
 * A "Run up to this step" as it happens: every step up to it is waiting, running, done or failed, on the canvas and
 * in the step's panel. The service says how far it has got; most steps take milliseconds, so the screen moves on one
 * step at a time (never ahead of the service). The times shown are the real ones.
 */
import { useSyncExternalStore } from "react";
import { api } from "@/lib/backend";
import { pipelineSteps } from "@/lib/catalog";
import { flush, useCaseId } from "@/lib/spec";
import { refresh } from "@/lib/workspace";

export type StepState = "queued" | "running" | "done" | "skipped";

export type Progress = {
  useCase: number;
  runId: number | null;
  /** The steps this run takes, in order; the last one is the step asked for */
  rows: { step: string; state: StepState; ms?: number; error?: string }[];
  finished: boolean;
  error: string;
};

type Run = { status: string; steps_done: number; errors: string[]; steps: { step_id: string; status: string; seconds: number; error: string }[] };

const TICK = 350;
let current: Progress | null = null;
const listeners = new Set<() => void>();

function set(next: Progress | null) {
  current = next;
  listeners.forEach((l) => l());
}

export function useProgress(): Progress | null {
  const p = useSyncExternalStore((l) => {
    listeners.add(l);
    return () => void listeners.delete(l);
  }, () => current);
  return p && p.useCase === useCaseId() ? p : null;
}

export const clearProgress = () => set(null);

const pause = () => new Promise((done) => window.setTimeout(done, TICK));

export async function runUpTo(stepId: string) {
  if (current && !current.finished) return;
  const steps = pipelineSteps();
  const planned = steps.slice(0, steps.indexOf(stepId) + 1);
  await flush();
  const useCase = useCaseId();
  if (!useCase) return;
  const rows = (shown: number, run?: Run): Progress["rows"] =>
    planned.map((step, i) => {
      if (i > shown) return { step, state: "queued" };
      if (i === shown) return { step, state: "running" };
      const result = run?.steps.find((s) => s.step_id === step);
      if (run && run.status !== "running" && result?.status !== "ok") return { step, state: "skipped", error: result?.error || "Did not run" };
      return { step, state: "done", ms: result ? Math.round(result.seconds * 1000) : undefined };
    });
  const base = { useCase, runId: null, finished: false, error: "" };
  set({ ...base, rows: rows(0) });
  try {
    const { runId } = await api<{ runId: number }>(`/studio/test-run?useCase=${useCase}&until=${stepId}`, "POST");
    let shown = 0;
    for (;;) {
      await pause();
      const run = await api<Run>(`/runs/${runId}`);
      const over = run.status === "ok" || run.status === "failed";
      shown = Math.min(shown + 1, over ? planned.length : run.steps_done);
      const finished = over && shown >= planned.length;
      set({ ...base, runId, rows: rows(shown, run), finished, error: finished && run.status === "failed" ? run.errors.join("; ") : "" });
      if (finished) break;
    }
  } catch (e) {
    set({ ...base, rows: planned.map((step) => ({ step, state: "skipped" })), finished: true, error: e instanceof Error ? e.message : String(e) });
  }
  await refresh();
}
