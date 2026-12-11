/*
 * Which report the Report screen shows. Kept outside the screen so a subject area in the library can open its own.
 */
import { useSyncExternalStore } from "react";

let current = { id: "overview", scope: "" };
const listeners = new Set<() => void>();

export function showReport(id: string, scope = "") {
  current = { id, scope };
  listeners.forEach((l) => l());
}

export const useReportSection = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => current,
  );
