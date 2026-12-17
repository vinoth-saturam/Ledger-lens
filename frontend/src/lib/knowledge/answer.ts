/*
 * Answers from what the Assistant has read: the KPIs and their values, the reports, the run, and the guides.
 *
 * A question is first sorted by what it asks for (how to do something, about a KPI, about a run), then answered from the
 * documents that match it best (src/lib/knowledge/search.ts), nearest to the page the person is on. Every answer says
 * which documents it used. When nothing matches well enough it returns null, so the Assistant says it does not know
 * instead of making something up. Nothing here computes a figure: values are repeated as the service reported them.
 */
import { activity } from "@/lib/backend";
import type { Inspection, Reply } from "@/lib/assistant";
import { GUIDES, PAGE_INFO, PAGE_NAME } from "./guides";
import { kpiState, kpiValueText, NONE, type Knowledge, type SubjectRef } from "./live";
import { MIN_SCORE, search, tokens, type Doc, type DocKind, type Goto, type PageId } from "./search";

export type KnowledgeContext = { where: PageId; subject: SubjectRef | null; knowledge: Knowledge };

export type Source = { title: string; kind: DocKind; asOf?: string };

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const cap = (s: string, n = 460) => {
  if (s.length <= n) return s;
  const cut = s.slice(0, n);
  const end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("; "));
  return `${end > 120 ? cut.slice(0, end + 1) : `${cut.trimEnd()}…`}`;
};

/** Asks how something is done or works, or what a thing is: the guides answer it. "How many" and "what is the value of" ask for data */
const HOW = /^(how (do|can|could|should|would|to|does|are|is)\b|where (do|can|is|are|does)\b|what (are|is) the (steps|difference)|guide me|walk me|show me how|steps to|can i\b|is it possible)/;
const KPI_WORD = /\b(kpi|kpis|metric|metrics|measure|measures|indicator|indicators)\b/;

const sourceOf = (d: Doc): Source => ({ title: d.title, kind: d.kind, asOf: d.asOf });

const gotos = (docs: Doc[], where: PageId): Goto[] => {
  const seen = new Set<string>();
  return docs
    .flatMap((d) => d.goto ?? [])
    .filter((g) => g.page !== where && !seen.has(g.page) && seen.add(g.page));
};

/** The reply every grounded answer is made into: it carries its sources and what it searched, and offers "Open <page>" */
function reply(r: Partial<Reply> & Pick<Reply, "intent" | "text">, docs: Doc[], kc: KnowledgeContext, query: string): Reply {
  const links = gotos(docs, kc.where);
  const checks: Inspection[] = [
    {
      name: "search_knowledge",
      summary: `Searched ${plural(kc.knowledge.index.entries.length, "document")}, used ${plural(docs.length, "one")}`,
      args: { query, page: kc.where },
      result: docs.map((d) => `${d.title}${d.asOf ? ` (${d.asOf})` : ""}`),
    },
  ];
  return {
    steps: [],
    actions: links.map((g) => ({ type: "goto" as const, page: g.page, label: g.label })),
    checks,
    followUps: [],
    sources: docs.map(sourceOf),
    ...r,
  };
}

/* ---------- KPIs ---------- */

/** The KPIs a question names: every word of a KPI's name is in it, or most of them are */
function named(q: string, kn: Knowledge) {
  const asked = new Set(tokens(q));
  return kn.kpis.filter((k) => {
    const t = [...new Set(tokens(k.name))];
    if (!t.length) return false;
    const hit = t.filter((w) => asked.has(w)).length;
    return hit === t.length || (t.length > 2 && hit / t.length >= 0.67);
  });
}

function kpiAnswer(raw: string, kc: KnowledgeContext): Reply | null {
  const { knowledge: kn, subject } = kc;
  const q = raw.toLowerCase();
  const where = subject ? `${subject.name}` : "this Subject Area";
  const docs = (ids: string[]) => ids.map((id) => kn.index.entries.find((e) => e.doc.id === id)?.doc).filter((d): d is Doc => !!d);
  const summary = docs(["kpi:summary"]);
  const approved = kn.kpis.filter((k) => k.status === "approved");
  const proposed = kn.kpis.filter((k) => k.status === "proposed");
  const rejected = kn.kpis.filter((k) => k.status === "rejected");

  if (!kn.loadedAt || !kn.kpis.length) {
    // Nothing was read, or nothing exists: say which, and what to do about it
    return reply(
      {
        intent: "kpi-none",
        text: kn.loadedAt
          ? `There is no KPI yet for ${where}. KPIs are suggested by the “Propose KPIs” step after the flow runs, then a person approves the ones to keep.`
          : "I could not read the KPIs just now. Try again in a moment, or open the KPIs page.",
        points: kn.loadedAt ? ["Run the flow (a test run is enough) so the semantic layer and the suggestions are built.", "Select “Propose KPIs” on the canvas, then Approve the ones you want.", "Run again: the first run after an approval computes it."] : [],
        followUps: ["How do I get KPIs for this Subject Area?", "How do I approve a KPI?"],
      },
      docs(["kpi:summary"]),
      kc,
      raw,
    );
  }

  const some = named(q, kn);
  if (some.length) {
    const lines = some.slice(0, 3).flatMap((k) => [
      `${k.name} (${k.status}, ${k.subjectArea}): ${kpiValueText(k, kn.runId)}`,
      ...(k.definition ? [`Definition: ${k.definition}`] : []),
      ...(k.sources.length ? [`From: ${k.sources.join(", ")}`] : []),
    ]);
    return reply(
      {
        intent: "kpi-detail",
        text: some.length === 1 ? `${some[0].name}: ${kpiValueText(some[0], kn.runId)}` : `${plural(some.length, "KPI")} match: ${some.map((k) => k.name).join(", ")}.`,
        points: some.length === 1 ? lines.slice(1) : lines,
        followUps: some[0].status === "proposed" ? ["How do I approve a KPI?"] : ["Which KPIs are approved and what are their values?", "How are KPIs computed?"],
      },
      docs(some.slice(0, 3).map((k) => `kpi:${k.id}`)),
      kc,
      raw,
    );
  }

  const count = /\bhow many\b|\bcount\b|\bnumber of\b/.test(q);
  const wantsProposed = /\b(suggest|suggested|suggestion|suggestions|propos|proposed|waiting|pending|not approved|unapproved|awaiting)\b/.test(q);
  const wantsRejected = /\b(reject|rejected|turned down|declined)\b/.test(q);
  const list = wantsRejected ? rejected : wantsProposed ? proposed : approved;
  const label = wantsRejected ? "turned down" : wantsProposed ? "suggested and waiting for a decision" : "approved";

  if (count)
    return reply(
      {
        intent: "kpi-count",
        text: `For ${where}: ${approved.length} approved, ${proposed.length} suggested and waiting, ${rejected.length} turned down.`,
        points: summary[0]?.points,
        followUps: ["Which KPIs are approved and what are their values?", "Which KPIs are waiting for approval?"],
      },
      summary,
      kc,
      raw,
    );

  if (!list.length)
    return reply(
      {
        intent: "kpi-list",
        text: `No KPI is ${label} for ${where}.${wantsProposed || wantsRejected ? "" : ` ${proposed.length ? `${plural(proposed.length, "suggestion")} waiting for a decision: approve one on the canvas, then run again to compute it.` : "Run the flow to get suggestions."}`}`,
        followUps: proposed.length && !wantsProposed ? ["Which KPIs are waiting for approval?", "How do I approve a KPI?"] : ["How do I get KPIs for this Subject Area?"],
      },
      summary,
      kc,
      raw,
    );

  const shown = list.slice(0, 8);
  return reply(
    {
      intent: "kpi-list",
      text: `${plural(list.length, "KPI")} ${list.length === 1 ? "is" : "are"} ${label} for ${where}${kn.runId && !wantsProposed && !wantsRejected ? ` (values from the report's run ${kn.runId})` : ""}:`,
      points: [
        ...shown.map((k) => `${k.name}: ${kpiState(k, kn.runId) === "computed" || kpiState(k, kn.runId) === "stale" ? (k.rows > 1 ? `${k.rows.toLocaleString()} groups` : kpiValueText(k, kn.runId).replace(/^Latest value /, "").replace(/\.$/, "")) : kpiValueText(k, kn.runId).replace(/\.$/, "")}`),
        ...(list.length > shown.length ? [`…and ${list.length - shown.length} more on the KPIs page.`] : []),
      ],
      followUps: wantsProposed ? ["How do I approve a KPI?", "Which KPIs are approved and what are their values?"] : [proposed.length ? "Which KPIs are waiting for approval?" : "How are KPIs computed?", `What does ${list[0].name} mean?`],
    },
    [...summary, ...docs(shown.map((k) => `kpi:${k.id}`))],
    kc,
    raw,
  );
}

/* ---------- General questions ---------- */

function compose(intent: string, raw: string, kc: KnowledgeContext, hits: { doc: Doc; score: number }[]): Reply {
  const best = hits[0];
  const related = hits.slice(1).filter((h) => h.score >= best.score * 0.45);
  const used = [best.doc, ...related.map((h) => h.doc)].slice(0, 3);
  const asOf = best.doc.asOf ? ` (${best.doc.asOf})` : "";
  return reply(
    {
      intent,
      text: `${cap(best.doc.text)}${asOf}${best.doc.table ? `\n\n${best.doc.table}` : ""}`,
      points: [...(best.doc.points ?? []), ...related.slice(0, 2).map((h) => `Related, ${h.doc.title}: ${cap(h.doc.text, 150)}`)],
      followUps: [...new Set([...(best.doc.follow ?? []), ...related.flatMap((h) => h.doc.follow ?? [])])].filter((f) => f.toLowerCase() !== raw.trim().toLowerCase()).slice(0, 4),
    },
    used,
    kc,
    raw,
  );
}

/** The best grounded answer to a question, or null when nothing the Assistant has read answers it well enough */
export function groundedAnswer(raw: string, kc: KnowledgeContext): Reply | null {
  const q = raw.toLowerCase().replace(/[’]/g, "'").trim();
  const how = HOW.test(q);
  if (!how && (KPI_WORD.test(q) || named(q, kc.knowledge).length)) {
    const k = kpiAnswer(raw, kc);
    if (k) return k;
  }
  // A "how do I" is answered from the guides first; the data can still answer it if no guide does
  const order: (DocKind[] | undefined)[] = how ? [["guide"], undefined] : [undefined];
  for (const kinds of order) {
    const hits = search(kc.knowledge.index, raw, { page: kc.where, kinds, k: 4 });
    if (hits.length && hits[0].score >= MIN_SCORE) return compose(how ? "how-to" : "knowledge", raw, kc, hits);
  }
  return null;
}

/** "Which cases are awaiting a decision?": about the analyst queue, even though a step's name also says "cases" */
export function heldCasesAnswer(raw: string, kc: KnowledgeContext): Reply | null {
  const q = raw.toLowerCase().trim();
  if (HOW.test(q) || !/(?<!\buse )\bcases?\b/.test(q) || !/\b(await\w*|wait\w*|pending|held|open|decisions?|decided?|queue)\b/.test(q)) return null;
  const doc = kc.knowledge.index.entries.find((e) => e.doc.id === "run:held")?.doc;
  return doc ? compose("knowledge", raw, kc, [{ doc, score: 1 }]) : null;
}

/** Does the question belong to the Assistant's knowledge rather than to the flow on the canvas? */
export function isKnowledgeQuestion(raw: string, kn?: Knowledge): boolean {
  const q = raw.toLowerCase();
  return (
    HOW.test(q) ||
    KPI_WORD.test(q) ||
    (!!kn && named(q, kn).length > 0) ||
    /\b(report|reports|queue|held|ledger|recover|recovered|compliance|lift|forecast|dataset|datasets|upload|subject area|business area|sandbox|monitor|audit|configure|role|roles|permission|latest run|last run|filing limit|auto.?file|finding rules?|amendment|agreement|retailer|email|notification)\b/.test(q)
  );
}

/* ---------- Pages ---------- */

/** What the live data says about a page, as lines to add to its tour */
export function livePoints(where: PageId, kc: KnowledgeContext): string[] {
  const { knowledge: kn, subject } = kc;
  const a = activity();
  const out: string[] = [];
  const approved = kn.kpis.filter((k) => k.status === "approved");
  const proposed = kn.kpis.filter((k) => k.status === "proposed");
  if (where === "report" || where === "kpis") {
    if (subject && where === "report") out.push(`On screen: ${subject.name} (${subject.areaName}).`);
    if (kn.loadedAt)
      out.push(
        approved.length
          ? `${plural(approved.length, "approved KPI")}: ${approved.slice(0, 4).map((k) => `${k.name} ${k.rows > 1 ? `${k.rows} groups` : kpiValueText(k, kn.runId).replace(/^Latest value /, "").replace(/\..*$/, "")}`).join("; ")}${approved.length > 4 ? "…" : ""}.`
          : `No approved KPI yet${proposed.length ? `, ${plural(proposed.length, "suggestion")} waiting for a decision` : ""}.`,
      );
    if (proposed.length && approved.length) out.push(`${plural(proposed.length, "KPI")} suggested and waiting for a decision.`);
    if (where === "report" && a.report.waiting) out.push(`${plural(a.report.waiting, "case")} held for a person to decide.`);
    if (!a.report.source) out.push("Nothing has run yet, so there are no figures: start a test run.");
  }
  if (where === "runs" || where === "manage" || where === "overview" || where === "monitor") {
    const r = a.latest;
    if (r) out.push(r.state === "failed" ? `Latest run ${r.id} failed: ${r.errors[0] ?? "no reason recorded"}.` : `Latest run ${r.id} (${r.mode}) is ${r.state}: ${r.deductions} deductions, ${r.held} held.`);
    else out.push("Nothing has run yet.");
  }
  return out;
}

/** A tour of a page the older flow-based tours do not cover: what it is for, what is on it, and what it holds now */
export function placeTour(where: PageId, kc: KnowledgeContext): Reply {
  const info = PAGE_INFO[where];
  const guide = GUIDES.find((g) => g.id === `page-${where}`);
  const live = livePoints(where, kc);
  const a = activity();
  const extra: string[] = [];
  if (where === "overview" || where === "deployments") {
    const doc = kc.knowledge.index.entries.find((e) => e.doc.id === "usecase:all")?.doc;
    if (doc) extra.push(...(doc.points ?? []).slice(0, 6));
  }
  if (where === "configure" && a.dataset) extra.push(`Active dataset: ${a.dataset.name}, as of ${a.dataset.asOf}.`);
  return reply(
    {
      intent: "page",
      text: `This is ${PAGE_NAME[where]}. ${guide?.text ?? info.purpose}`,
      points: [...(guide?.points ?? []), ...live, ...extra],
      followUps: pageStarters(where),
    },
    guide ? [guide] : [],
    kc,
    `page ${where}`,
  );
}

/** Questions that fit the page and what it holds right now, best first */
export function pageSuggestions(where: PageId, kc: KnowledgeContext): string[] {
  const { knowledge: kn } = kc;
  const a = activity();
  const approved = kn.kpis.filter((k) => k.status === "approved");
  const proposed = kn.kpis.filter((k) => k.status === "proposed");
  const out: string[] = [];
  const kpiQs = () => {
    if (approved.length) out.push("Which KPIs are approved and what are their values?");
    if (proposed.length) out.push("Which KPIs are waiting for approval?");
    if (!approved.length && !proposed.length && kn.loadedAt) out.push("How do I get KPIs for this Subject Area?");
    if (approved.length) out.push(`What does ${approved[0].name} mean?`);
    else if (proposed.length) out.push("How do I approve a KPI?");
  };
  switch (where) {
    case "report":
      kpiQs();
      if (a.report.waiting) out.push("Why were cases held?");
      out.push("What does this report show?");
      break;
    case "kpis":
      kpiQs();
      out.push("How are KPIs computed?");
      break;
    case "runs":
      out.push(a.latest ? "What did the latest run do?" : "How do I test this flow?");
      out.push("How do I read a run's results?");
      break;
    case "manage":
      out.push("What stops it going live?", "How do I go live?");
      break;
    case "design":
      out.push("How do I add a Subject Area?");
      if (!approved.length) out.push("How do I get KPIs for this Subject Area?");
      out.push("How do I upload my own data?");
      break;
    case "monitor":
      out.push("Did any run fail?", "Where are the emails written?");
      break;
    case "configure":
      out.push("Is my dataset fit to use?", "How do I upload my own data?", "How do I change the dataset?");
      break;
    case "settings":
      out.push("How do I set up email?", "Who can do what?");
      break;
    case "overview":
    case "deployments":
      out.push("Which use cases are live?", "How do I start another use case?");
      break;
    case "onboarding":
      break;
  }
  return [...new Set(out)];
}

export const pageStarters = (where: PageId): string[] => PAGE_INFO[where].starters;

/** An answer from the guides alone, for a page with no live data (the start screen). It offers no page links */
export function guideAnswer<A>(raw: string, where: PageId): Reply<A> | null {
  const kc: KnowledgeContext = { where, subject: null, knowledge: NONE };
  const hits = search(NONE.index, raw, { page: where, kinds: ["guide"], k: 4 });
  if (!hits.length || hits[0].score < MIN_SCORE) return null;
  return { ...compose("how-to", raw, kc, hits), actions: [] } as unknown as Reply<A>;
}
