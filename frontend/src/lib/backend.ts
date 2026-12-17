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
  datasetId?: number;
  n: number;
  startedAt: number;
  state: "queued" | "running" | "ok" | "failed";
  stepsDone: number;
  current: string;
  /** The steps this run takes, in order, and how each ended so far (ok, failed, skipped) */
  plan?: string[];
  ended?: Record<string, string>;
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

/** One waiting case in a line; amounts come formatted */
export type QueueLine = { id: string; retailer: string; month: string; decision: string; amount: string; held: string };

export type ServerPeriod = {
  /** The KPI each series is of, in order: the Overview's cards are these, whichever Subject Area is open */
  kpis?: string[];
  labels: string[];
  series: number[][];
  compare: number[][];
  breakdowns: { by: string; kpi: string; rows: { label: string; value: number; before: number }[] }[];
};

export type ServerReport = {
  /** `current` false: the canvas changed since this run, so these are its last figures */
  source: { runId: number; mode: string; dataset: string; at: number; current?: boolean } | null;
  periods: Partial<Record<"week" | "month" | "quarter", ServerPeriod>>;
  narrative: string[];
  decisions: ServerDecision[];
  waiting: number;
  /** Every waiting case (up to 100), largest first; `decisions` holds only the boxes the Report shows */
  queue: QueueLine[];
};

export type RunLine = {
  id: number;
  mode: "test" | "sandbox" | "live" | "step";
  state: "queued" | "running" | "ok" | "failed";
  at: number;
  ms: number;
  stepsDone: number;
  stepsTotal: number;
  current: string;
  plan?: string[];
  ended?: Record<string, string>;
  untilStep: string;
  errors: string[];
  deductions: number;
  wouldFile: number;
  wouldFileAmount: number;
  filed: number;
  held: number;
  modelCalls: number;
  costUsd: number;
  inputTokens: number;
  outputTokens: number;
  priceIn: number;
  priceOut: number;
  priceIsPlaceholder: boolean;
  model: string;
};

export type UseCaseLine = {
  id: number;
  name: string;
  owner: string;
  kind: string;
  /** The Business Area and Subject Areas the canvas stands for (ids) */
  area: string;
  subjects: string[];
  stage: "draft" | "sandbox" | "live";
  paused: boolean;
  schedule: string;
  createdAt: number;
  last: RunLine | null;
};

export type DatasetInfo = { id: number; name: string; asOf: string; rows: Record<string, number>; limit: number | null };

export type StepDetail = {
  run: RunLine;
  status: string;
  seconds: number;
  modelCalls: number;
  costUsd: number;
  inputTokens: number;
  outputTokens: number;
  reads: Record<string, unknown>[];
  writes: Record<string, unknown>[];
  writeCount: number;
  notes: string[];
  decisions: Record<string, unknown>[];
  decisionCount: number;
  error: string;
  output: { counts: Record<string, number>; sample: Record<string, unknown> } | null;
};

export type Activity = {
  latest: RunLine | null;
  useCases: UseCaseLine[];
  dataset: DatasetInfo | null;
  testRuns: ServerRun[];
  sandboxRuns: ServerSlotRun[];
  liveRuns: ServerSlotRun[];
  report: ServerReport;
  notices: { id: string; badge: string; title: string; text: string; pattern: string }[];
};

const empty: Activity = { latest: null, useCases: [], dataset: null, testRuns: [], sandboxRuns: [], liveRuns: [], notices: [], report: { source: null, periods: {}, narrative: [], decisions: [], waiting: 0, queue: [] } };

let current: Activity = empty;
const listeners = new Set<() => void>();

export const activity = () => current;

/** Drop the runs and figures on screen: they belong to another use case */
export const clearActivity = () => setActivity({ ...empty, useCases: current.useCases, dataset: current.dataset });

export function setActivity(next: Activity) {
  current = next;
  listeners.forEach((l) => l());
}

export function onActivity(l: () => void) {
  listeners.add(l);
  return () => void listeners.delete(l);
}
