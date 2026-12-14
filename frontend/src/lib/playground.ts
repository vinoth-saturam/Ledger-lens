/*
 * The Playground's client: what can be chosen as a scope, a question asked of the whole application, and the
 * conversation kept for the browser session. The server reads the database and writes the answer with the configured
 * model (service/playground.py); nothing here computes a figure.
 */
import { api } from "@/lib/backend";

export type Scope = { useCase: number | null; area: string | null; subject: string | null; kpis: string[] };
export const NO_SCOPE: Scope = { useCase: null, area: null, subject: null, kpis: [] };

export type ScopeOptions = {
  useCases: { id: number; title: string; area: string; subjects: string[]; stage: string }[];
  areas: { key: string; name: string; subjects: { key: string; name: string }[] }[];
  kpis: { id: string; name: string; areaKey: string; status: "proposed" | "approved" | "rejected"; value: number | null; unit: string }[];
  dataset: string | null;
  /** "provider:model", or "" when no model is configured */
  model: string;
};
export const NO_OPTIONS: ScopeOptions = { useCases: [], areas: [], kpis: [], dataset: null, model: "" };

export type Source = { title: string; kind: string };
export type Reply = {
  source: "model" | "data" | "none";
  reason?: string;
  answer?: string;
  points?: string[];
  followUps?: string[];
  sources?: Source[];
  model?: string;
  cost_usd?: number;
  input_tokens?: number;
  output_tokens?: number;
  price_in_per_mtok?: number;
  price_out_per_mtok?: number;
  price_is_placeholder?: boolean;
  enoughContext?: boolean;
};

export type Turn = {
  id: string;
  question: string;
  scope: Scope;
  /** The scope in words, as it was when asked */
  scopeText: string;
  status: "pending" | "done" | "error";
  reply?: Reply;
  error?: string;
  at: number;
};

export const fetchScopes = (useCase: number | null) => api<ScopeOptions>(`/playground/scopes${useCase ? `?useCase=${useCase}` : ""}`);

export const askPlayground = (question: string, scope: Scope, history: { q: string; a: string }[]) =>
  api<Reply>("/playground/ask", "POST", {
    question,
    scope: { useCase: scope.useCase, area: scope.area, subject: scope.subject, kpis: scope.kpis },
    history,
  });

/** The scope in words: "Commercial finance › Dispute recovery · 2 KPIs" */
export function scopeText(o: ScopeOptions, s: Scope): string {
  const uc = s.useCase ? o.useCases.find((u) => u.id === s.useCase)?.title : "";
  const area = o.areas.find((a) => a.key === s.area);
  const subject = area?.subjects.find((x) => x.key === s.subject);
  const bits = [uc, area && subject ? `${area.name} › ${subject.name}` : area?.name, s.kpis.length ? `${s.kpis.length} KPI${s.kpis.length === 1 ? "" : "s"}` : ""].filter(Boolean);
  return bits.join(" · ") || "Everything";
}

/** Questions that fit what is chosen */
export function starters(o: ScopeOptions, s: Scope): string[] {
  const picked = o.kpis.filter((k) => s.kpis.includes(k.id));
  if (picked.length)
    return picked.length === 1
      ? [`Explain ${picked[0].name}: how it is defined, what feeds it and what its value is.`, `Is ${picked[0].name} approved and computed yet? What should I do next?`, `Which report shows ${picked[0].name}?`]
      : [`Compare ${picked.map((k) => k.name).join(", ")}: values, status and what each measures.`, "Which of these KPIs are approved and computed?", "Which source tables feed these KPIs?"];
  const area = o.areas.find((a) => a.key === s.area);
  const subject = area?.subjects.find((x) => x.key === s.subject);
  if (area && subject)
    return [
      `Which KPIs does ${subject.name} have, and what are their values?`,
      `Which KPIs of ${subject.name} are still waiting for approval?`,
      `Which reports and tables belong to ${subject.name}?`,
      `What should I do next to get ${subject.name} complete?`,
    ];
  if (area) return [`What Subject Areas does ${area.name} have, and which KPIs are ready?`, `Which KPIs are approved in ${area.name}, with their values?`, `What is the state of the use cases in ${area.name}?`];
  const uc = o.useCases.find((u) => u.id === s.useCase);
  if (uc) return [`What stage is ${uc.title} in, and what is left before it can go live?`, `What did the latest run of ${uc.title} find?`, `Which KPIs does ${uc.title} have, with their values?`];
  return [
    "Which use cases, Business Areas and Subject Areas do we have?",
    "Which KPIs are approved, and what are their values?",
    "What did the latest run find, and what is waiting in the analyst queue?",
    "How are the model, the warehouse and the knowledge graph connected?",
    "How does a deduction end up auto-filed or sent to the analyst?",
  ];
}

/** The last few turns, for a follow-up question */
export const historyOf = (turns: Turn[]) =>
  turns
    .filter((t) => t.status === "done" && t.reply?.answer)
    .slice(-6)
    .map((t) => ({ q: t.question.slice(0, 700), a: (t.reply?.answer ?? "").slice(0, 700) }));

const KEY = "roizor-playground-v1";
export type Saved = { turns: Turn[]; scope: Scope };

export function load(): Saved {
  try {
    const raw = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as Saved | null;
    if (raw && Array.isArray(raw.turns))
      // A question that was still waiting when the page closed will not be answered
      return { turns: raw.turns.map((t) => (t.status === "pending" ? { ...t, status: "error", error: "This question was not answered before the page closed." } : t)), scope: { ...NO_SCOPE, ...raw.scope } };
  } catch {
    /* a corrupt value: start empty */
  }
  return { turns: [], scope: NO_SCOPE };
}

export function save(s: Saved) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ turns: s.turns.slice(-30), scope: s.scope }));
  } catch {
    /* storage full or unavailable: the conversation stays in memory */
  }
}
