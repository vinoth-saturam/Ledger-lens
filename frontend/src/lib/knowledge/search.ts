/*
 * The Assistant's retrieval: a small BM25 index over documents (guides written by us, and "live" documents made from
 * what this installation holds right now: KPIs and their values, reports, runs, datasets).
 *
 * It runs in the browser, with no model and no network, so it works offline and is the same on every machine.
 * A hit carries the document, so an answer can say where it came from. The page the person is on adds a boost to the
 * documents written for that page, so the same question finds the nearest answer first.
 */

/** Where the person is. The first four are the Studio's modes; the rest are the rail's places and the start screen */
export type PageId = "design" | "report" | "runs" | "manage" | "overview" | "deployments" | "monitor" | "kpis" | "configure" | "settings" | "playground" | "onboarding";

/** "docs" is a passage of the project documentation, found by the service; "flow" is the rules' reading of the canvas */
export type DocKind = "guide" | "kpi" | "report" | "run" | "data" | "area" | "usecase" | "docs" | "flow";

/** Where an answer can take the person: a page of the Studio */
export type Goto = { page: PageId; label: string };

export type Doc = {
  id: string;
  title: string;
  kind: DocKind;
  /** What it says, in plain sentences. The first one or two are the answer */
  text: string;
  /** Details shown as bullets under the answer */
  points?: string[];
  /** A Markdown table that belongs to the text. It is given and shown whole, never shortened */
  table?: string;
  /** Words people use for it that the text does not: matched like the title */
  tags?: string;
  /** The pages it is most useful on; a hit there ranks higher */
  pages?: PageId[];
  /** Pages it can take the person to */
  goto?: Goto[];
  /** Questions that follow naturally */
  follow?: string[];
  /** Live documents say when they were made, e.g. "run 12" */
  asOf?: string;
  boost?: number;
};

export type Hit = { doc: Doc; score: number };

const STOP = new Set(
  "a an and are as at be but by can could do does for from had has have how i if in into is it its me my of on or our so than that the their them then there these they this to up us was we were what when where which who whom why will with would you your about any some".split(
    " ",
  ),
);

/** People's words that mean the same thing as ours */
const SAME: Record<string, string> = {
  metric: "kpi",
  measure: "kpi",
  indicator: "kpi",
  figure: "value",
  number: "value",
  amount: "value",
  total: "value",
  worth: "value",
  result: "value",
  dispute: "disput",
  claim: "disput",
  deduct: "deduct",
  shortpay: "deduct",
  analyst: "queue",
  hold: "held",
  pending: "wait",
  upload: "upload",
  import: "upload",
  bring: "upload",
  start: "run",
  execute: "run",
  launch: "run",
  publish: "live",
  production: "live",
  enable: "live",
  turn: "switch",
  create: "add",
  new: "add",
  make: "add",
  build: "add",
  remove: "delete",
  erase: "delete",
  edit: "change",
  modify: "change",
  update: "change",
  reject: "turndown",
  decline: "turndown",
};

/** A light stem: enough that "approved", "approving" and "approves" meet, without a dictionary */
export function stem(w: string): string {
  let s = w;
  if (s.length > 4 && s.endsWith("ies")) s = `${s.slice(0, -3)}y`;
  else if (s.length > 4 && /(ches|shes|sses|xes)$/.test(s)) s = s.slice(0, -2);
  else if (s.length > 3 && s.endsWith("s") && !s.endsWith("ss") && !s.endsWith("us")) s = s.slice(0, -1);
  if (s.length > 5 && s.endsWith("ing")) s = s.slice(0, -3);
  else if (s.length > 4 && s.endsWith("ed")) s = s.slice(0, -2);
  if (s.length > 3 && s.endsWith("e")) s = s.slice(0, -1);
  return SAME[s] ?? s;
}

export function tokens(text: string): string[] {
  return (
    text
      .toLowerCase()
      .replace(/[’']/g, "")
      .match(/[a-z0-9]+/g)
      ?.filter((w) => !STOP.has(w) && (w.length > 1 || /\d/.test(w)))
      .map(stem) ?? []
  );
}

type Entry = { doc: Doc; tf: Map<string, number>; len: number };

export type Index = { entries: Entry[]; df: Map<string, number>; avg: number };

const W_TITLE = 4;
const W_TAGS = 3;
const W_TEXT = 1;

/** Terms are weighted by where they are: the title and tags count more than the body */
export function buildIndex(docs: Doc[]): Index {
  const entries: Entry[] = [];
  const df = new Map<string, number>();
  for (const doc of docs) {
    const tf = new Map<string, number>();
    const add = (text: string, weight: number) => {
      for (const t of tokens(text)) tf.set(t, (tf.get(t) ?? 0) + weight);
    };
    add(doc.title, W_TITLE);
    add(doc.tags ?? "", W_TAGS);
    add(doc.text, W_TEXT);
    add((doc.points ?? []).join(" "), W_TEXT * 0.6);
    let len = 0;
    for (const [t, n] of tf) {
      len += n;
      df.set(t, (df.get(t) ?? 0) + 1);
    }
    entries.push({ doc, tf, len });
  }
  const avg = entries.reduce((s, e) => s + e.len, 0) / Math.max(1, entries.length);
  return { entries, df, avg: avg || 1 };
}

const K1 = 1.2;
const B = 0.75;
const PAGE_BOOST = 0.4;

export type SearchOptions = {
  page?: PageId;
  /** How many hits to return */
  k?: number;
  kinds?: DocKind[];
};

/** The best documents for a question, best first. Empty when nothing shares a meaningful word with it */
export function search(index: Index, query: string, opts: SearchOptions = {}): Hit[] {
  const q = [...new Set(tokens(query))];
  if (!q.length || !index.entries.length) return [];
  const n = index.entries.length;
  const lower = query.toLowerCase();
  const hits: Hit[] = [];
  for (const e of index.entries) {
    if (opts.kinds && !opts.kinds.includes(e.doc.kind)) continue;
    let score = 0;
    let matched = 0;
    for (const t of q) {
      const f = e.tf.get(t);
      if (!f) continue;
      matched++;
      const df = index.df.get(t) ?? 0;
      const idf = Math.log(1 + (n - df + 0.5) / (df + 0.5));
      score += idf * ((f * (K1 + 1)) / (f + K1 * (1 - B + (B * e.len) / index.avg)));
    }
    if (!matched) continue;
    // The more of the question a document covers, the better; a lone shared word is weak
    score *= 0.5 + 0.5 * (matched / q.length);
    // The question names the document's title outright
    if (lower.includes(e.doc.title.toLowerCase())) score *= 1.5;
    if (opts.page && e.doc.pages?.includes(opts.page)) score *= 1 + PAGE_BOOST;
    score *= e.doc.boost ?? 1;
    hits.push({ doc: e.doc, score });
  }
  hits.sort((a, b) => b.score - a.score);
  return hits.slice(0, opts.k ?? 4);
}

/** Below this a hit is a coincidence of one common word, not an answer */
export const MIN_SCORE = 2.2;
