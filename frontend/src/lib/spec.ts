/*
 * The use case. The start screen in progress is kept while you move around the app, and starts empty again when the
 * page is refreshed; once finished, the use case lives in the service's database, and this browser keeps a copy of it.
 *
 * `intake` is the start screen in progress (pick a kind, then define it). Finishing it turns it into the `spec`,
 * which the Studio opens: the kind, business area, the intake's values, the subject areas picked in the left panel,
 * and the flow on the canvas. Forms edit the spec; the canvas starts from it (src/lib/intake.ts).
 */
import { useSyncExternalStore } from "react";
import { api, ApiError, clearActivity } from "@/lib/backend";
import type { IntakeValue, KindId } from "@/data/taxonomy";
import type { Graph } from "@/lib/flow";

export type Intake = {
  step: 1 | 2;
  kind: KindId | null;
  area: string | null;
  values: Record<string, IntakeValue>;
  /** Fields the person set or accepted themselves */
  touched: string[];
  /** What was typed into "Describe it" */
  described?: string;
  /** What "Draft it" said about the draft it made */
  note?: string;
};

/** draft: being designed · sandbox: replayed on recent real data, nothing sent or written · live: runs on its schedule */
export type Stage = "draft" | "sandbox" | "live";

export type Spec = {
  /** Set by the service when the use case is first saved */
  id?: number;
  kind: KindId;
  area: string;
  values: Record<string, IntakeValue>;
  touched: string[];
  /** Subject areas picked in the left panel */
  subjects: string[];
  /** The subject areas were confirmed, so the left panel shows their blocks */
  subjectsPicked: boolean;
  title: string;
  owner: string;
  /** The canvas, as last left */
  graph: Graph | null;
  /** Each subject area's canvas, keyed by business area and subject area. */
  subjectGraphs?: Record<string, Graph>;
  /** Where it is in its life (src/lib/lifecycle.ts); a draft until promoted */
  stage?: Stage;
  /** When it went to the sandbox, and live */
  sandboxAt?: number;
  liveAt?: number;
  /** Live, but its schedule is paused */
  paused?: boolean;
  /** What happened to it, newest last: promoted, paused, switched off */
  history?: { at: number; text: string }[];
  /** When it was set up */
  createdAt?: number;
};

type Store = { intake: Intake | null; spec: Spec | null };

const KEY = "roizor-usecase";
const EMPTY: Store = { intake: null, spec: null };
const listeners = new Set<() => void>();
let cache: { raw: string | null; store: Store } = { raw: null, store: EMPTY };

function read(): Store {
  const raw = localStorage.getItem(KEY);
  if (raw === cache.raw) return cache.store;
  let store = EMPTY;
  try {
    const v = raw ? (JSON.parse(raw) as Partial<Store>) : null;
    if (v && typeof v === "object") store = { intake: v.intake ?? null, spec: v.spec ?? null };
  } catch {
    store = EMPTY;
  }
  cache = { raw, store };
  return store;
}

function write(next: Store) {
  const raw = JSON.stringify(next);
  localStorage.setItem(KEY, raw);
  cache = { raw, store: next };
  listeners.forEach((l) => l());
}

// A refresh starts the setup screen empty: drop what was typed before this page load
if (read().intake) write({ ...read(), intake: null });

export function useUseCase(): Store {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    return () => listeners.delete(l);
  }, read);
}

export const emptyIntake = (): Intake => ({ step: 1, kind: null, area: null, values: {}, touched: [] });

export function setIntake(f: (i: Intake) => Intake | null) {
  const s = read();
  write({ ...s, intake: f(s.intake ?? emptyIntake()) });
}

/* ---------- Keeping the use case in the service ---------- */

let version = 0;
let edits = 0;
/** Edits not yet saved by the service, kept across a refresh: which use case, so the next load does not replace them */
const DIRTY = "roizor-usecase-dirty";
const markDirty = (spec: Spec | null) => (spec ? localStorage.setItem(DIRTY, String(spec.id ?? spec.createdAt ?? "new")) : localStorage.removeItem(DIRTY));
const isDirty = (spec: Spec | null) => !!spec && localStorage.getItem(DIRTY) === String(spec.id ?? spec.createdAt ?? "new");
export type SaveStatus = { state: "saving" | "saved" | "error"; message: string };
let saveStatus: SaveStatus = { state: isDirty(read().spec) ? "saving" : "saved", message: "" };
const saveListeners = new Set<() => void>();
function setSaveStatus(state: SaveStatus["state"], message = "") {
  if (saveStatus.state === state && saveStatus.message === message) return;
  saveStatus = { state, message };
  saveListeners.forEach((listener) => listener());
}
export function useSaveStatus(): SaveStatus {
  return useSyncExternalStore((listener) => {
    saveListeners.add(listener);
    return () => saveListeners.delete(listener);
  }, () => saveStatus);
}
let timer: number | undefined;
let sending: Promise<void> = Promise.resolve();

/** The stage and what happened are decided by the service; take its word for them */
const SERVER_KEYS = ["id", "stage", "sandboxAt", "liveAt", "paused", "history"] as const;

/** The use case on screen, once the service has given it an id */
export const useCaseId = () => read().spec?.id ?? null;
const sameUseCase = (a: Spec, b: Spec) => (a.id && b.id ? a.id === b.id : a.createdAt === b.createdAt);

let created: () => void = () => {};
/** Called once a new use case is saved (src/lib/workspace.ts reads its runs and figures) */
export const onCreated = (f: () => void) => (created = f);

function adopt(server: Spec | null, serverVersion: number, replace: boolean) {
  version = serverVersion;
  const s = read();
  if (replace || !s.spec || !server) return write({ ...s, spec: server });
  const spec: Spec = { ...s.spec };
  for (const key of SERVER_KEYS) delete spec[key];
  write({ ...s, spec: { ...spec, ...Object.fromEntries(SERVER_KEYS.filter((k) => k in server).map((k) => [k, server[k]])) } });
}

async function send() {
  const spec = read().spec;
  if (!spec || !isDirty(spec)) return;
  const sent = edits;
  setSaveStatus("saving");
  try {
    const r = await api<{ spec: Spec | null; version: number }>("/studio/spec", "PUT", { spec, version });
    // Another use case may have been opened while this was on its way
    const now = read().spec;
    if (!now || !sameUseCase(now, spec)) return;
    adopt(r.spec, r.version, false);
    if (sent !== edits) schedule(0);
    else {
      markDirty(null);
      setSaveStatus("saved");
    }
  } catch (e) {
    const now = read().spec;
    if (!now || !sameUseCase(now, spec)) return;
    // A pagehide save or another tab may have advanced the version. Keep the canvas
    // this tab is editing, take the new version, and save the pending edits again.
    if (e instanceof ApiError && e.status === 409) {
      try {
        const r = await api<{ spec: Spec | null; version: number }>(`/studio/activity${spec.id ? `?useCase=${spec.id}` : ""}`);
        if (r.spec && read().spec && sameUseCase(read().spec!, spec)) {
          adopt(r.spec, r.version, false);
          schedule(0);
          return;
        }
      } catch { /* Retry after a temporary read error. */ }
    }
    const current = read().spec;
    if (!current || !sameUseCase(current, spec)) return;
    setSaveStatus("error", e instanceof Error ? e.message : "Could not save changes");
    if (isDirty(current) && (!(e instanceof ApiError) || e.status === 409 || e.status >= 500)) schedule(3000);
  }
}

function schedule(ms: number) {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => void flush(), ms);
}

/** Saves what is pending now, one request at a time */
export function flush(): Promise<void> {
  window.clearTimeout(timer);
  timer = undefined;
  sending = sending.then(send, send);
  return sending;
}

/** What the service holds: on opening, and whenever it has moved on by itself */
export function loadSpec(spec: Spec | null, serverVersion: number, replace = false) {
  const mine = read().spec;
  // A refresh within the save delay (or a save that did not get through) left edits only here: keep them and save them
  if (replace && mine && spec && sameUseCase(mine, spec) && isDirty(mine)) {
    version = serverVersion;
    adopt(spec, serverVersion, false);
    setSaveStatus("saving");
    schedule(0);
    return;
  }
  if (!replace && (timer !== undefined || serverVersion === version || (mine && spec && !sameUseCase(mine, spec)))) return;
  adopt(spec, serverVersion, replace);
  if (replace) setSaveStatus(isDirty(spec) ? "saving" : "saved");
}

/** Screens redraw when the service reports new runs or figures */
export function refreshViews() {
  const s = read();
  write({ ...s, spec: s.spec && { ...s.spec } });
}

export function setSpec(f: (s: Spec) => Spec) {
  const s = read();
  if (!s.spec) return;
  const spec = f(s.spec);
  const moved = spec.stage !== s.spec.stage || spec.paused !== s.spec.paused;
  if (JSON.stringify(spec) === JSON.stringify(s.spec)) return;
  edits++;
  write({ ...s, spec });
  markDirty(spec);
  setSaveStatus("saving");
  schedule(moved ? 0 : 600);
}

/** Finishing the start screen: the intake becomes a new use case the Studio opens. The others stay as they are */
export function startUseCase(spec: Spec) {
  edits++;
  const next: Spec = { ...spec, createdAt: Date.now() };
  for (const key of SERVER_KEYS) delete next[key];
  version = 0;
  clearActivity();
  write({ intake: null, spec: next });
  markDirty(next);
  setSaveStatus("saving");
  void flush().then(created);
}

/** Leaving the page (refresh, close, another tab) saves what is pending, with a request that outlives the page */
function saveOnLeave() {
  const spec = read().spec;
  if (!spec || !isDirty(spec)) return;
  const body = JSON.stringify({ spec, version });
  // A request that outlives the page may carry 64 KB at most
  if (body.length > 60_000) return void flush();
  void fetch("/api/studio/spec", {
    method: "PUT",
    credentials: "same-origin",
    keepalive: true,
    headers: { "X-Requested-With": "shelfguard", "Content-Type": "application/json" },
    body,
  }).catch(() => undefined);
}
window.addEventListener("pagehide", saveOnLeave);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") saveOnLeave();
});
