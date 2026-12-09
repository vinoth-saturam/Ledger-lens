/*
 * Says what happened after Go live, Sandbox, Run now, Pause or Switch off: the refusal and its reason, or the run's
 * progress and then its result. It stays until closed.
 */
import { useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Spinner } from "@/components/ui/spinner";
import { activity, onActivity } from "@/lib/backend";
import { modeName } from "@/lib/format";
import { XIcon } from "@/lib/icons";
import type { Spec } from "@/lib/spec";

/** What was asked, when, and the newest run there was at that moment */
export type Watch = { at: number; runBefore: number; asked: string; error?: string };

export const watchFor = (asked: string): Watch => ({ at: Date.now(), runBefore: activity().latest?.id ?? 0, asked });

export function StageToast({ watch, spec, onResults, onClose }: { watch: Watch | null; spec: Spec; onResults: () => void; onClose: () => void }) {
  const latest = useSyncExternalStore(onActivity, () => activity().latest);
  if (!watch) return null;
  // The service writes what it did, or why not, into the history (its clock is this machine's)
  const said = (spec.history ?? []).filter((h) => h.at >= watch.at - 2000).pop()?.text;
  const refused = watch.error ?? (said && /refused|stopped/i.test(said) ? said : null);
  const run = latest && latest.id > watch.runBefore ? latest : null;
  const running = run && (run.state === "queued" || run.state === "running");

  let title = said ?? `${watch.asked}…`;
  let text = "";
  if (refused) {
    title = refused;
  } else if (run && running) {
    title = `${watch.asked}: ${modeName[run.mode].toLowerCase()} ${run.id} is running`;
    text = `Step ${Math.min(run.stepsDone + 1, run.stepsTotal || 1)} of ${run.stepsTotal || "…"}`;
  } else if (run && run.state === "failed") {
    title = `${modeName[run.mode]} ${run.id} failed`;
    text = run.errors.join("; ");
  } else if (run) {
    title = `${modeName[run.mode]} ${run.id} finished`;
    text =
      run.mode === "live"
        ? `${run.filed} new disputes filed to the outbox, ${run.held} held for the analyst.${run.filed ? "" : " Already filed ones are not filed again."}`
        : `Would file ${run.wouldFile}; ${run.held} would go to the analyst. Nothing was filed.`;
  }

  return (
    <div className="stagetoast" role="status" aria-live="polite">
      {running ? <Spinner size={16} label="Running" /> : <Badge tone={refused || run?.state === "failed" ? "danger" : "success"} dot>{refused ? "Not done" : "Done"}</Badge>}
      <span className="stagetoast__text">
        <span className="small">{title}</span>
        {text && <span className="muted small">{text}</span>}
      </span>
      {run && !running && (
        <Button variant="secondary" size="sm" onClick={onResults}>
          See results
        </Button>
      )}
      <IconButton variant="ghost" size="sm" icon={XIcon} label="Close the message" onClick={onClose} />
    </div>
  );
}
