/*
 * The ShelfGuard service: how the Studio calls it, and the latest activity it reported (runs, the report, notices).
 * Screens read that activity synchronously; src/lib/workspace.ts keeps it fresh.
 */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const reply = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: { "X-Requested-With": "shelfguard", ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => {
    throw new ApiError(0, "The service can't be reached. Is it running?");
  });
  const data: unknown = await reply.json().catch(() => null);
  if (!reply.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(reply.status, typeof detail === "string" ? detail : `The service answered ${reply.status}`);
  }
  return data as T;
}

export type ServerRun = {
  runId: number;
  n: number;
  startedAt: number;
  state: "queued" | "running" | "ok" | "failed";
  stepsDone: number;
  current: string;
  steps: Record<string, { status: string; ms: number; error: string }>;
  ms: number;
  errors: string[];
};

export type ServerSlotRun = { id: string; slot: number; status: "passed" | "held" | "waiting"; ms: number; note: string };

export type ServerDecision = {
  id: string;
  version: number;
  title: string;
  detail: string;
  impact: string;
  primary: string;
  secondary: string;
  actions: [string, string];
};

export type ServerPeriod = {
  labels: string[];
  series: number[][];
  compare: number[][];
  breakdowns: { by: string; kpi: string; rows: { label: string; value: number; before: number }[] }[];
};

export type ServerReport = {
  source: { mode: string; dataset: string; at: number } | null;
  periods: Partial<Record<"week" | "month" | "quarter", ServerPeriod>>;
  narrative: string[];
  decisions: ServerDecision[];
  waiting: number;
};

export type Activity = {
  testRuns: ServerRun[];
  sandboxRuns: ServerSlotRun[];
  liveRuns: ServerSlotRun[];
  report: ServerReport;
  notices: { id: string; badge: string; title: string; text: string; pattern: string }[];
};

const empty: Activity = { testRuns: [], sandboxRuns: [], liveRuns: [], notices: [], report: { source: null, periods: {}, narrative: [], decisions: [], waiting: 0 } };

let current: Activity = empty;
const listeners = new Set<() => void>();

export const activity = () => current;

export function setActivity(next: Activity) {
  current = next;
  listeners.forEach((l) => l());
}

export function onActivity(l: () => void) {
  listeners.add(l);
  return () => void listeners.delete(l);
}
