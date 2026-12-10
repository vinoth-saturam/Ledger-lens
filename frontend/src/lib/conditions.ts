/*
 * When a connection fires, as in Azure Data Factory's activity dependencies. Every connection leaves a step on one condition:
 *   out   On success     the step finished without error (the default; drawn plain, no label)
 *   fail  On failure     the step failed: the safe fallback, such as an exception path or an alert
 *   done  On completion  the step ended, whichever way: always tell someone, always clean up
 *   yes   If true        after a block that answers a question (an output called `passed`): its answer was yes
 *   no    If false       the same block's answer was no
 * The saved graph keeps the old names ("out", "fail") so existing flows and templates still read; "done" is new.
 * The service checks the same rules (service/studio.py, EDGE_CONDITIONS) before a flow is saved live.
 */
import type { FlowEdge, FlowNode } from "./flow";
import { defOf } from "./flow";
import { outputsOf } from "./ports";

export type Condition = FlowEdge["port"];

export const conditions: { value: Condition; label: string; short: string; hint: string }[] = [
  { value: "out", label: "On success", short: "Success", hint: "Runs when the step before it finishes without an error." },
  { value: "fail", label: "On failure", short: "Failure", hint: "Runs only when the step before it fails: a fallback or an alert." },
  { value: "done", label: "On completion", short: "Completion", hint: "Runs when the step before it ends, whether it worked or failed." },
  { value: "yes", label: "If true", short: "If true", hint: "Runs when the check before it says yes." },
  { value: "no", label: "If false", short: "If false", hint: "Runs when the check before it says no." },
];

export const conditionTone = (c: Condition) => (c === "fail" ? "danger" : c === "yes" ? "success" : c === "no" ? "warning" : "info");

export const conditionLabel = (c: Condition) => conditions.find((x) => x.value === c)?.label ?? "On success";

/** Whether a step answers a question: it hands on a `passed` flag, so its connections can fire on yes or no */
export const asks = (from: FlowNode) => outputsOf(from).some((p) => p.name === "passed");

/** Which conditions a connection from this step (to that one, when known) may use: a trigger starts a run, it cannot fail or "complete" */
export const allowedConditions = (from: FlowNode, to?: FlowNode): Condition[] =>
  defOf(from).kind === "trigger" || (to && isPipeline(from) && isPipeline(to))
    ? ["out"]
    : conditions.map((c) => c.value).filter((c) => (c === "yes" || c === "no" ? asks(from) : true));

/** The pipeline's own steps (and its analyst queue) follow each other on success only: a filing must never run because an earlier step failed */
const isPipeline = (n: FlowNode) => n.type.startsWith("sg-");

/** Success and yes first, then no, then completion, then failure: the order a walk along the edges takes */
export const conditionRank = (c: Condition) => ({ out: 0, yes: 0, no: 1, done: 2, fail: 3 })[c];
