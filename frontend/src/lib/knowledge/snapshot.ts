/*
 * What the page shows right now, as plain lines for the Assistant: where the person is, the use case and Subject Area,
 * the steps on the canvas and the one selected, what blocks going live, the latest run, the held cases, the KPIs with
 * their values, the datasets. It is sent with every question the model answers, so "what is on this page?" and
 * "what should I do next?" are answered from the page itself, not from memory.
 *
 * It only reads what the screens already hold. Nothing secret is in it: no keys, no passwords, no answer key.
 */
import type { AssistantContext } from "@/lib/assistant";
import { activity } from "@/lib/backend";
import { defOf, isStep, needsOf, runOrder, summaryOf } from "@/lib/flow";
import { rupees } from "@/lib/format";
import { PAGE_INFO, PAGE_NAME } from "./guides";
import { kpiValueText } from "./live";

const MAX = 6500;
const STEPS = 40;

export function pageSnapshot(ctx: AssistantContext): string {
  const where = ctx.where ?? ctx.page ?? "design";
  const kn = ctx.knowledge;
  const a = activity();
  const lines: string[] = [`Page: ${PAGE_NAME[where]}. It is for this: ${PAGE_INFO[where].purpose}`];

  lines.push(`Use case: “${ctx.title}”, ${ctx.live ? "live" : "not live"}, owner ${ctx.owner.trim() || "not set"}.`);
  if (ctx.subject) {
    lines.push(`Subject Area on screen: ${ctx.subject.name} (${ctx.subject.areaName})${ctx.subject.custom ? ", added by a person" : ""}.`);
    if (ctx.subject.problem) lines.push(`Its problem: ${ctx.subject.problem}`);
    if (ctx.subject.tables?.length) lines.push(`Its tables: ${ctx.subject.tables.join(", ")}.`);
  }

  // The canvas matters on the pages that are about the flow
  if (where === "design" || where === "runs" || where === "manage" || where === "report") {
    const steps = runOrder(ctx.graph).filter(isStep);
    if (steps.length) {
      lines.push(`The flow has ${steps.length} steps, in run order:`);
      for (const [i, n] of steps.slice(0, STEPS).entries()) {
        const needs = n.off ? [] : needsOf(n, ctx.graph);
        lines.push(`${i + 1}. ${n.title} (${defOf(n).kind})${n.off ? " is switched off" : needs.length ? ` needs: ${needs.join("; ").replace(/^Set: /, "set ")}` : " is ready"}`);
      }
      if (steps.length > STEPS) lines.push(`…and ${steps.length - STEPS} more.`);
    }
    if (ctx.selected) lines.push(`Selected step: ${ctx.selected.title}. ${summaryOf(ctx.selected) ? `Its settings: ${summaryOf(ctx.selected)}.` : "It has no settings yet."} ${ctx.selected.description || ""}`.trim());
    if (ctx.blockers?.length) lines.push(`What stops it going live: ${ctx.blockers.join("; ")}.`);
    else if (!ctx.live) lines.push("Nothing stops it going live.");
  }

  const r = a.latest;
  if (r)
    lines.push(
      r.state === "failed"
        ? `Latest run ${r.id} (${r.mode}) failed: ${r.errors[0] ?? "no reason recorded"}.`
        : `Latest run ${r.id} (${r.mode}) is ${r.state}: ${r.deductions} deductions, ${r.mode === "live" ? `${r.filed} filed` : `${r.wouldFile} would be filed automatically (${rupees(r.wouldFileAmount)})`}, ${r.held} held for a person.`,
    );
  else lines.push("Nothing has run yet.");
  if (a.report.waiting) lines.push(`${a.report.waiting} case${a.report.waiting === 1 ? " is" : "s are"} waiting for a person to decide.`);
  if (a.dataset) lines.push(`Active dataset: ${a.dataset.name}, as of ${a.dataset.asOf}${a.dataset.limit != null ? `, filing limit ${rupees(a.dataset.limit)}` : ""}.`);

  if (kn && kn.loadedAt) {
    const by = (s: string) => kn.kpis.filter((k) => k.status === s);
    lines.push(`KPIs here: ${by("approved").length} approved, ${by("proposed").length} suggested and waiting, ${by("rejected").length} turned down.`);
    for (const k of by("approved").slice(0, 12)) lines.push(`- ${k.name}: ${kpiValueText(k, kn.runId)}`);
    for (const k of by("proposed").slice(0, 6)) lines.push(`- ${k.name} (suggested): ${kpiValueText(k, kn.runId)}`);
    for (const rep of kn.reports.slice(0, 6)) lines.push(`Report “${rep.title}”: ${rep.stats.map((s) => `${s.label} ${s.value ?? "–"}`).join("; ") || "no figures"}.`);
  }

  if (where === "overview" || where === "deployments")
    for (const c of a.useCases.slice(0, 12)) lines.push(`Use case “${c.name || "Untitled"}”: ${c.stage}${c.paused ? " (paused)" : ""}, ${c.last ? `last run ${c.last.id} ${c.last.state}` : "never run"}.`);

  const text = lines.join("\n");
  return text.length <= MAX ? text : `${text.slice(0, MAX - 1)}…`;
}
