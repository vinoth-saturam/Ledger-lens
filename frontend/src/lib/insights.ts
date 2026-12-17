/*
 * The insight layer as the Studio uses it: KPI suggestions the semantic layer's agent proposes (approved on the
 * canvas), business/subject areas, and what each step does. Everything goes through /api/insights.
 */
import type { Check } from "@/components/studio/DataQuality";
import { api } from "@/lib/backend";
import { useCaseId } from "@/lib/spec";

export type Kpi = {
  id: string;
  name: string;
  businessArea: string;
  subjectArea: string;
  areaKey: string;
  unit: string;
  direction: string;
  grain: string;
  definition: string;
  sql: string;
  sources: string[];
  rationale: string;
  value: number | null;
  rows: number;
  sample: unknown[];
  origin: string;
  status: "proposed" | "approved" | "rejected";
  decidedAt: string | null;
  decisionNote: string;
  computed: boolean;
  proposedRunId: number | null;
  computedRunId: number | null;
};

export type Advice = {
  kind: "data" | "general";
  action: string;
  why: string;
  /** What acting on it does for the business; empty for general good practice */
  impact?: string;
  goal?: "recover_money" | "earn_more" | "cut_spend" | "fix_execution" | "strengthen_proof" | null;
  priority: "high" | "medium" | "low";
  origin: "agent" | "rules";
  /** The figures of the run it rests on; empty for general good practice */
  evidence: { id: string; table: string; text: string }[];
};
export type AreaAdvice = { areaKey: string; source: "agent" | "rules"; runId: number | null; writtenAt: string; note: string; /** The report's totals in one or two sentences */ reading?: string; items: Advice[] };

export type KpiDetail = Kpi & {
  lineage: { table: string; layer: string; meaning: string; rows: number }[];
  steps: string[];
  history: { at: string; action: string; by: string | number; detail: string }[];
  when: string;
};

export type InsightStatus = {
  dataset: string | null;
  warehouse: { connected: boolean; configured?: boolean; error?: string };
  neo4j: { connected: boolean; configured?: boolean; error?: string };
  semantic: { source: string; entities: number; measures: number; runId: number } | null;
  kpis: { proposed: number; approved: number; rejected: number };
};

export type AreaTree = {
  key: string;
  name: string;
  user: boolean;
  subjects: { key: string; name: string; problem: string; tables: string[]; builtin: boolean }[];
}[];

export type AreaCoverage = { business_area: string; subject_area: string; entities: string[]; missing_tables: string[]; gaps: string[] };

export type GraphNode = { id: string; label: string; type: "business" | "subject" | "kpi" | "table" | "entity"; status?: string };
export type GraphEdge = { from: string; to: string; rel: string };
export type GraphLineage = { connected: boolean; nodes: GraphNode[]; edges: GraphEdge[] };

export type WarehouseTable = { layer: "raw" | "clean" | "kpi" | "semantic"; table: string; schema: string; rows: number; columns: { name: string; type: string }[] };
export type WarehouseCatalog = { connected: boolean; schemaPrefix?: string; tables: WarehouseTable[] };
/** A report, the tables it reads (`direct`) and how those are built (`links`), from the pipeline itself */
export type ReportSource = { id: string; title: string; area: string; areaKey: string; subject: string; lastRun: { id: number; at: string | null } | null; direct: string[]; links: { from: string; to: string; label: string }[] };
export type TablePage = { table: string; offset: number; total: number; rows: Record<string, unknown>[] };
export type GraphOverview = {
  connected: boolean;
  nodes?: { type: string; n: number }[];
  edges?: { type: string; n: number }[];
  ontology?: { name: string; source: string; props: unknown; tables: string[] }[];
  relations?: { from: string; name: string; to: string; meaning: string | null }[];
  areas?: { business: string; subject: string; key: string }[];
  kpis?: { status: string; n: number }[];
};

export type Why = { source: string; scope: string[]; steps: { step: string; title: string; why: string }[] };

export type StepExplanation = {
  step: string;
  title: string;
  block: string;
  what: string;
  narration: string;
  useWhen: string[];
  notFor: string[];
  inputs: { name: string; type: string; description: string; fromTitle: string | null }[];
  outputs: { name: string; type: string; description: string }[];
  reads: string[];
  writes: string[];
  usesModel: boolean;
};

const canvasQuery = () => useCaseId() ? `?useCase=${useCaseId()}` : "";
const canvasParam = () => useCaseId() ? `&useCase=${useCaseId()}` : "";

export const insightsApi = {
  status: () => api<InsightStatus>(`/insights/status${canvasQuery()}`),
  kpis: () => api<{ kpis: Kpi[] }>(`/insights/kpis${canvasQuery()}`),
  /** Configure shows the active dataset. The open canvas may read another one, through its Upload file card */
  activeKpis: () => api<{ kpis: Kpi[] }>("/insights/kpis"),
  kpi: (id: string) => api<KpiDetail>(`/insights/kpis/${encodeURIComponent(id)}${canvasQuery()}`),
  decide: (id: string, action: "approve" | "reject" | "reopen", note: string) =>
    api<Kpi>(`/insights/kpis/${encodeURIComponent(id)}/decision${canvasQuery()}`, "POST", { action, note }),
  suggest: (useCase?: number) => api<{ runId: number }>(`/insights/suggest${useCase ? `?useCase=${useCase}` : ""}`, "POST"),
  recommendations: () => api<{ areas: AreaAdvice[] }>(`/insights/recommendations${canvasQuery()}`),
  recommend: () => api<{ runId: number }>(`/insights/recommendations${canvasQuery()}`, "POST"),
  semantic: () => api<{ model: { coverage?: AreaCoverage[] } | null; source?: string }>(`/insights/semantic${canvasQuery()}`),
  areas: () => api<{ areas: AreaTree }>(`/insights/areas${canvasQuery()}`),
  tables: () => api<{ tables: { name: string; description?: string }[] }>(`/insights/tables${canvasQuery()}`),
  newArea: (name: string, description: string) => api<{ key: string }>("/insights/areas", "POST", { name, description, user: "" }),
  newSubject: (area: string, name: string, description: string, problem: string, tables: string[], copyFrom = "") =>
    api<{ key: string; next: string }>(`/insights/areas/${encodeURIComponent(area)}/subjects${canvasQuery()}`, "POST", { name, description, problem, tables, copy_from: copyFrom }),
  editSubject: (area: string, subject: string, name: string, description: string, problem: string, tables: string[]) =>
    api<{ key: string; name: string; description: string; problem: string; tables: string[] }>(`/insights/areas/${encodeURIComponent(area)}/subjects/${encodeURIComponent(subject)}${canvasQuery()}`, "PATCH", { name, description, problem, tables }),
  deleteSubject: (area: string, subject: string) =>
    api<{ deleted: boolean; useCasesUpdated: number[] }>(`/insights/areas/${encodeURIComponent(area)}/subjects/${encodeURIComponent(subject)}`, "DELETE"),
  lineage: (useCase?: number) => api<GraphLineage>(`/insights/graph/lineage${useCase ? `?useCase=${useCase}` : ""}`),
  warehouse: () => api<WarehouseCatalog>("/insights/warehouse/tables"),
  warehouseQuality: () => api<{ connected: boolean; passed: number; checks: Check[] }>("/insights/warehouse/quality"),
  reportSources: () => api<{ reports: ReportSource[] }>("/insights/report-sources"),
  /** `active`: of the active dataset, whatever the open canvas reads */
  tablePage: (table: string, offset: number, limit: number, active = false) => api<TablePage>(`/insights/warehouse/preview?table=${encodeURIComponent(table)}&offset=${offset}&limit=${limit}${active ? "" : canvasParam()}`),
  graphOverview: () => api<GraphOverview>("/insights/graph"),
  why: (useCase?: number) => api<Why>(`/insights/why${useCase ? `?useCase=${useCase}` : ""}`),
  explain: (step: string, useCase?: number) => api<StepExplanation>(`/insights/explain/${encodeURIComponent(step)}${useCase ? `?useCase=${useCase}` : ""}`),
};
