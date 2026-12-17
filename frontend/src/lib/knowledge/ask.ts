/*
 * Asking the configured model (service/assistant.py). The browser sends what the page shows (snapshot.ts), the
 * documents it found for the question (search.ts: KPIs and their values, reports, runs, guides) and the last few
 * turns; the service adds passages of the project documentation, has the model write the answer, and sends back its
 * sources.
 *
 * It never blocks the Assistant: the panel already shows the answer the rules and guides gave, and swaps in the
 * model's when it arrives. With no model, an error, a throttle or a slow reply, that first answer stays.
 */
import type { AssistantAction, Reply } from "@/lib/assistant";
import { api } from "@/lib/backend";
import type { Knowledge } from "./live";
import { search, type Doc, type Goto, type PageId } from "./search";

export type Turn = { q: string; a: string };
export type Asked<A> = { reply: Reply<A>; model: string } | { reason: string };

type Answer = {
  source: "model" | "none";
  reason?: string;
  answer: string;
  points: string[];
  followUps: string[];
  sources: { title: string; kind: string; asOf?: string }[];
  enoughContext: boolean;
  model: string;
  docsSearched: number;
};

const TIMEOUT_MS = 60_000;
/** With no model configured, asking again is pointless until someone configures one */
let none: { reason: string; until: number } | null = null;

export type AskInput<A> = {
  question: string;
  where: PageId;
  title: string;
  subject: string;
  snapshot: string;
  knowledge: Knowledge;
  history: Turn[];
  /** The answer the rules and guides gave: it is evidence too, and what stays if the model cannot answer */
  local: Reply<A>;
  /** How to turn "Open <page>" links into this engine's actions */
  goto?: (g: Goto) => A;
};

const cut = (s: string, n: number) => (s.length <= n ? s : `${s.slice(0, n - 1)}…`);

function evidenceFor<A>(i: AskInput<A>): { docs: Doc[]; body: { title: string; kind: string; text: string; points: string[]; asOf: string }[] } {
  const hits = search(i.knowledge.index, i.question, { page: i.where, k: 6 }).filter((h) => h.score >= 1.2);
  const docs = hits.map((h) => h.doc);
  // What the page is mostly about is always there, even if the words of the question do not name it
  const always = (id: string) => {
    const d = i.knowledge.index.entries.find((e) => e.doc.id === id)?.doc;
    if (d && !docs.some((x) => x.id === d.id)) docs.push(d);
  };
  if (i.where === "report" || i.where === "kpis") always("kpi:summary");
  if (i.where === "runs" || i.where === "report" || i.where === "manage") always("run:latest");
  const body = docs.slice(0, 7).map((d) => ({ title: d.title, kind: d.kind, text: d.table ? `${cut(d.text, 1400)}\n\n${d.table}` : cut(d.text, 1400), points: (d.points ?? []).slice(0, 8).map((p) => cut(p, 240)), asOf: d.asOf ?? "" }));
  // (a table in it is left out: the document it came from is above, whole)
  // The rules' own reading of the canvas, when it understood the question
  if (i.local.intent !== "unknown" && i.local.text)
    body.push({ title: "Reading of the flow", kind: "flow", text: cut(i.local.text.split("\n\n|")[0], 1400), points: (i.local.points ?? []).slice(0, 8).map((p) => cut(p, 240)), asOf: "" });
  return { docs, body: body.slice(0, 8) };
}

export async function askModel<A>(i: AskInput<A>): Promise<Asked<A>> {
  if (none && Date.now() < none.until) return { reason: none.reason };
  const { docs, body } = evidenceFor(i);
  let answer: Answer;
  try {
    answer = await Promise.race([
      api<Answer>("/studio/assistant/ask", "POST", {
        question: i.question,
        page: { where: i.where, title: i.title.slice(0, 200), subject: i.subject.slice(0, 200), snapshot: i.snapshot },
        evidence: body,
        history: i.history.slice(-4).map((t) => ({ q: cut(t.q, 700), a: cut(t.a, 700) })),
      }),
      new Promise<never>((_, reject) => window.setTimeout(() => reject(new Error("the model took too long")), TIMEOUT_MS)),
    ]);
  } catch (e) {
    return { reason: e instanceof Error ? e.message : "the model could not be reached" };
  }
  if (answer.source !== "model") {
    const reason = answer.reason ?? "the model is not available";
    if (reason === "no model is configured") none = { reason, until: Date.now() + 5 * 60_000 };
    return { reason };
  }
  // "Open <page>" for the documents the model used
  const used = new Set(answer.sources.map((s) => s.title));
  const links = i.goto
    ? [...new Map(docs.filter((d) => used.has(d.title)).flatMap((d) => d.goto ?? []).filter((g) => g.page !== i.where).map((g) => [g.page, g])).values()].map(i.goto)
    : [];
  const reply: Reply<A> = {
    intent: answer.enoughContext ? "model" : "model-unsure",
    text: answer.answer,
    points: answer.points,
    steps: i.local.intent === "unknown" ? [] : i.local.steps,
    actions: links,
    checks: [
      { name: "ask_model", summary: `Answered by ${answer.model}`, args: { page: i.where, evidence: body.length, docsSearched: answer.docsSearched }, result: answer.sources.map((s) => s.title) },
    ],
    followUps: answer.followUps.length ? answer.followUps : i.local.followUps,
    sources: answer.sources.map((s) => ({ title: s.title, kind: s.kind as Doc["kind"], asOf: s.asOf || undefined })),
  };
  return { reply, model: answer.model };
}

/** The "Open <page>" action of the Studio's Assistant */
export const gotoAction = (g: Goto): AssistantAction => ({ type: "goto", page: g.page, label: g.label });
