/*
 * Opening the Studio: loads the catalog, the use case and its activity from the service before any screen draws,
 * then keeps the activity fresh (faster while something is running).
 */
import { useEffect, useState } from "react";
import { notices } from "@/data/studio-mock";
import { activity, api, ApiError, setActivity, type Activity } from "@/lib/backend";
import { applyCatalog, type Catalog } from "@/lib/catalog";
import { expired, type Session } from "@/lib/session";
import { flush, loadSpec, onCreated, refreshViews, useCaseId, type Spec } from "@/lib/spec";

type Stored = { spec: Spec | null; version: number };

function take(next: Activity) {
  notices.splice(0, notices.length, ...(next.notices as typeof notices));
  const changed = JSON.stringify(next) !== JSON.stringify(activity());
  setActivity(next);
  return changed;
}

const query = (id: number | null) => (id ? `?useCase=${id}` : "");

/** Read the catalog again, so a Business or Subject Area just added shows up to pick */
export async function reloadCatalog() {
  const { catalog } = await api<{ catalog: Catalog }>(`/studio/workspace${query(useCaseId())}`);
  applyCatalog(catalog);
  refreshViews();
}

export async function refresh() {
  try {
    const asked = useCaseId();
    const { spec, version, ...rest } = await api<Activity & Stored>(`/studio/activity${query(asked)}`);
    if (asked !== useCaseId()) return;
    const changed = take(rest);
    loadSpec(spec, version);
    if (changed) refreshViews();
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) expired();
  }
}

onCreated(() => void refresh());

/** Open another of the stored use cases; what is pending on this one is saved first */
export async function openUseCase(id: number) {
  await flush();
  const { spec, version, ...rest } = await api<Activity & Stored>(`/studio/activity${query(id)}`);
  take(rest);
  loadSpec(spec, version, true);
}

/** A shared link names a use case; otherwise the one this browser had open */
const wanted = () => Number(new URLSearchParams(window.location.search).get("useCase")) || useCaseId();

const busy = () => [activity().latest?.state ?? "", ...activity().testRuns.map((r) => r.state), ...activity().liveRuns.map((r) => r.note), ...activity().sandboxRuns.map((r) => r.note)].some((s) => /queued|running/i.test(s));

export function useWorkspace(session: Session | null | undefined): { ready: boolean; error: string | null } {
  const [loaded, setLoaded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const email = session?.email ?? null;

  useEffect(() => {
    if (!email) return;
    let stop = false;
    let timer: number | undefined;
    const poll = () => {
      timer = window.setTimeout(() => void refresh().finally(() => !stop && poll()), busy() ? 800 : 10000);
    };
    api<Activity & Stored & { catalog: Catalog }>(`/studio/workspace${query(wanted())}`).then(
      ({ catalog, spec, version, ...rest }) => {
        if (stop) return;
        applyCatalog(catalog);
        take(rest);
        loadSpec(spec, version, true);
        setLoaded(email);
        setError(null);
        poll();
      },
      (e: unknown) => {
        if (e instanceof ApiError && e.status === 401) expired();
        else setError(e instanceof Error ? e.message : String(e));
      },
    );
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [email]);

  return { ready: !!email && loaded === email, error };
}
