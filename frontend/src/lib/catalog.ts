/*
 * Fills the Studio's data (src/data/*) with what the service says this installation has: the business area, one
 * block per pipeline step with its settings, the flow, the intake's proposed values and the sample use case.
 * The structures are filled in place, so every screen reads them exactly as before.
 */
import { blockTypes, kpis, outputExamples, useCase, type BlockType, type FieldDef, type StepKind } from "@/data/studio-mock";
import { allSubjectAreas, businessAreas, coreGroups, kinds, setAvailableKinds, setIndustry, templates, type SubjectBlockType, type Template } from "@/data/taxonomy";
import { initialGraph, type Graph } from "@/lib/flow";
import { setPorts } from "@/lib/ports";
import {
  BadgePercentIcon,
  CalendarIcon,
  DatabaseIcon,
  FileTextIcon,
  GaugeIcon,
  HandCoinsIcon,
  InboxIcon,
  LandmarkIcon,
  LightbulbIcon,
  MailIcon,
  SendIcon,
  ShieldCheckIcon,
  SparklesIcon,
  StoreIcon,
  TrendingUpIcon,
  UserCheckIcon,
  UsersIcon,
  WalletIcon,
  PackageIcon,
  type IconData,
} from "@/lib/icons";

export type ReportKpi = { id: string; name: string; unit: string; definition: string; source: string };
export type RunKpi = { id: string; table: string; block: string; definition: string; used_for: string };
export type KpiDefinitions = { report: ReportKpi[]; run: RunKpi[]; areas: ReportKpi[] };

let definitions: KpiDefinitions = { report: [], run: [], areas: [] };

/** The KPIs as the knowledge graph defines them (graph/ontology.yaml) */
export const kpiDefinitions = () => definitions;
export const kpiNamed = (name: string) => [...definitions.report, ...definitions.areas].find((k) => k.name.toLowerCase() === name.trim().toLowerCase());

type CatalogSubject = {
  id: string;
  name: string;
  goldTables: string[];
  kpis: string[];
  blocks: { id: string; name: string; type: SubjectBlockType; description: string }[];
  /** Added by a person: it lists every block, and starts from just these steps (with `sg-` ids) */
  custom?: boolean;
  description?: string;
  problem?: string;
  starter?: string[];
  /** False: the canvas carries no semantic layer or KPI cards (the statement's own Subject Area) */
  insights?: boolean;
  /** False: the Report screen shows only its own reports, no business Overview */
  overview?: boolean;
  needs: { id: string; name: string; type: SubjectBlockType; description: string }[];
  reports: { id: string; title: string }[];
};

export type Catalog = {
  industry: string;
  /** The first area's first subject area is the use case's own: the whole pipeline */
  areas: { id: string; name: string; approverRole: string; breakdowns: string[]; subjects: CatalogSubject[] }[];
  blockTypes: Record<string, { kind: StepKind; title: string; description: string; fields: FieldDef[] }>;
  queueType: string;
  /** The kinds of use case the service can run; the others are not offered */
  kinds?: string[];
  /** Pipeline steps the whole-pipeline canvas does not draw by default: each has a Subject Area of its own */
  optionalSteps?: string[];
  /** Blocks that work in any use case (blocks/layers.yaml), offered in every flow */
  coreTypes?: string[];
  /** The semantic layer, KPI proposals and approved KPIs: a library group of their own */
  insightTypes?: string[];
  outputs: Record<string, Record<string, [string, unknown]>>;
  /** What each block takes from other steps, by block type: the types typed connections check */
  inputs?: Record<string, Record<string, [string, unknown]>>;
  graph: Graph;
  useCase: { title: string; goal: string };
  kpis: { id: string; title: string }[];
  kpiDefinitions: KpiDefinitions;
  intake: Record<string, string | string[]>;
};

const iconOf: Record<StepKind, IconData> = {
  trigger: CalendarIcon,
  automated: DatabaseIcon,
  ai: SparklesIcon,
  check: ShieldCheckIcon,
  approval: UserCheckIcon,
  exception: ShieldCheckIcon,
};

let pipeline: Graph = { nodes: [], edges: [] };
let optional = new Set<string>();
let area = "";
let subject = "";
let areaIds = new Set<string>();
let reports: { id: string; title: string }[] = [];
/** The semantic layer, KPI proposals and approved KPIs: kept off a new use case's canvas when its home Subject Area has none */
let insightNodes = new Set<string>();
let homeInsights = true;
const areaIcons: Record<string, IconData> = { "commercial-finance": LandmarkIcon, "key-account-management": UsersIcon };
const subjectIcons: Record<string, IconData> = {
  "shelfguard-report": ShieldCheckIcon,
  "promotion-deductions": BadgePercentIcon,
  "dispute-recovery": InboxIcon,
  "recovery-forecast": GaugeIcon,
  "promotion-agreements": FileTextIcon,
  "store-execution": StoreIcon,
  "sales-performance": TrendingUpIcon,
  "promotion-roi": WalletIcon,
  "promotion-reorder": PackageIcon,
  "promotion-pass-through": HandCoinsIcon,
  "revenue-opportunities": LightbulbIcon,
};

/** A fresh copy of the pipeline as a new use case's canvas draws it: without the optional steps (the recovery forecast,
 *  the promotion ROI), which belong to Subject Areas of their own and are added from there, and without the KPI-insight
 *  cards when the home Subject Area (ShelfGuard Report) is the statement's own use case, which has none */
export const pipelineGraph = (): Graph => {
  const dropped = new Set(
    pipeline.nodes.filter((n) => optional.has(n.type.replace(/^sg-/, "")) || (!homeInsights && insightNodes.has(n.type))).map((n) => n.id),
  );
  const graph = structuredClone(pipeline);
  return { ...graph, nodes: graph.nodes.filter((n) => !dropped.has(n.id)), edges: graph.edges.filter((e) => !dropped.has(e.from) && !dropped.has(e.to)) };
};
export const ownArea = () => area;
export const ownSubject = () => subject;
/** Whether the service offers this business area: its blocks write nowhere but the pipeline's own outbox */
export const isOwnArea = (id: string | undefined) => !!id && areaIds.has(id);
/** Every client report, once, in the order the areas offer them */
export const reportList = () => reports;
/** The pipeline's step ids, in the order a run takes them */
export const pipelineSteps = () => [...new Set(pipeline.edges.filter((e) => e.to !== "queue").map((e) => e.to))];

export function applyCatalog(c: Catalog) {
  pipeline = c.graph;
  optional = new Set(c.optionalSteps ?? []);
  const home = c.areas[0];
  area = home.id;
  subject = home.subjects[0].id;
  homeInsights = home.subjects[0].insights !== false;
  insightNodes = new Set(c.insightTypes ?? []);
  areaIds = new Set(c.areas.map((a) => a.id));
  reports = [...new Map(c.areas.flatMap((a) => a.subjects.flatMap((s) => s.reports)).map((r) => [r.id, r])).values()];
  setIndustry(c.industry);

  for (const [type, b] of Object.entries(c.blockTypes)) {
    const icon = type === "sg-file" ? SendIcon : type === "core-notify_email" ? MailIcon : iconOf[b.kind];
    blockTypes[type] = { type, ...b, icon } satisfies BlockType;
  }
  Object.assign(outputExamples, c.outputs);
  setPorts(c.inputs, c.outputs);
  definitions = c.kpiDefinitions;
  kpis.splice(0, kpis.length, ...c.kpis);

  businessAreas.splice(
    0,
    businessAreas.length,
    ...c.areas.map(({ subjects, ...a }) => ({
      ...a,
      icon: areaIcons[a.id] ?? LandmarkIcon,
      subjectAreas: subjects.map((s) => ({ ...s, icon: subjectIcons[s.id] ?? DatabaseIcon })),
    })),
  );
  allSubjectAreas.splice(0, allSubjectAreas.length, ...businessAreas.flatMap((a) => a.subjectAreas));
  coreGroups.splice(
    0,
    coreGroups.length,
    { id: "upload-files", title: "Data source", types: ["upload"] },
    ...(c.insightTypes?.length ? [{ id: "insights", title: "Semantic layer, KPIs & AI advice", types: c.insightTypes.filter((t) => t in c.blockTypes) }] : []),
    ...(c.coreTypes?.length ? [{ id: "platform", title: "Works in any use case", types: c.coreTypes }] : []),
    { id: "core", title: "Exceptions", types: [c.queueType] },
  );

  for (const kind of kinds)
    if (kind.id === "process-automation")
      for (const field of kind.fields) {
        const value = c.intake[field.key];
        if (value !== undefined) field.value = () => value;
      }

  // Only the kinds with blocks behind them can be picked: the others are shown disabled, as they would open a canvas that cannot run
  if (c.kinds?.length) setAvailableKinds(c.kinds);

  Object.assign(useCase, c.useCase);
  const graph = pipelineGraph();
  initialGraph.nodes = graph.nodes;
  initialGraph.edges = graph.edges;
  const column = (x: number) => Math.round(x / 376);
  const stepOf = (n: Graph["nodes"][number]) => ({ id: n.id, type: n.type, column: column(n.x), y: n.y, config: n.config as Record<string, string>, title: n.title, description: n.description });
  const trigger = pipeline.nodes.find((n) => n.type === "trigger");
  const order = pipelineSteps();
  const notify = c.coreTypes?.find((t) => t === "core-notify_email");
  const own = home.subjects[0].id;
  // One starter flow per subject area: the steps that make its figures and the ones that must run before them, in run
  // order, wired as the pipeline is, with an Email notify on completion (no recipients: it writes nothing until you add some)
  const insightIds = new Set((c.insightTypes ?? []).map((t) => t.replace(/^sg-/, "")));
  const forSubject = (areaId: string, s: CatalogSubject) => {
    const want = new Set(s.starter ?? [...s.needs, ...s.blocks].map((b) => b.id));
    const ids = order.filter((id) => want.has(`sg-${id}`) && !insightIds.has(id));
    // The semantic layer, the KPI proposals and the approved KPIs branch off the KPI step: any flow that has it carries
    // them, except the statement's own (ShelfGuard Report), which holds only the statement's steps
    const insight = ids.includes("kpis") && s.insights !== false ? order.filter((id) => insightIds.has(id)) : [];
    const nodes = pipeline.nodes.filter((n) => ids.includes(n.id) || insight.includes(n.id) || (n.id === "queue" && ids.includes("route")));
    const steps: Template["steps"] = [...(trigger ? [stepOf(trigger)] : []), ...nodes.map(stepOf)];
    const edges: Template["edges"] = [...(trigger && ids.length ? [[trigger.id, ids[0]] as [string, string]] : []), ...ids.slice(1).map((id, k): [string, string] => [ids[k], id])];
    if (ids.includes("route") && pipeline.nodes.some((n) => n.id === "queue")) edges.push(["route", "queue"]);
    insight.forEach((id, k) => edges.push([k ? insight[k - 1] : "kpis", id]));
    // The recommendations read what the whole flow worked out, so they follow its last step too
    const end = ids.at(-1);
    if (insight.includes("recommend") && end && end !== "kpis") edges.push([end, "recommend"]);
    const last = nodes.filter((n) => n.id !== "queue" && !insight.includes(n.id)).at(-1);
    if (notify && last) {
      steps.push({ id: "notify", type: notify, column: column(last.x) + 1, y: last.y, config: { when: "always" }, title: "Email notify", description: "Tells people when the run ends" });
      edges.push([last.id, "notify", "done"]);
    }
    const full = areaId === home.id && s.id === own;
    return {
      id: `${areaId}:${s.id}`,
      title: full ? c.useCase.title : s.name,
      description: full ? c.useCase.goal : `The steps behind ${s.name.toLowerCase()}, with the steps that must run before them.`,
      kind: "process-automation" as const,
      area: areaId,
      subjectAreas: [s.id],
      steps,
      edges,
    } satisfies Template;
  };
  // One template with every block the service offers in the pipeline, connected as the pipeline runs them (the recovery
  // forecast and the promotion ROI branch off the last step, the semantic layer and KPIs off the KPI step), the exception
  // queue and an Email notify. It belongs to no one subject area, so loading it keeps the use case's own
  const every = (): Template => {
    const steps: Template["steps"] = pipeline.nodes.map(stepOf);
    const edges: Template["edges"] = pipeline.edges.map((e): Template["edges"][number] => [e.from, e.to]);
    const last = pipeline.nodes.filter((n) => n.type !== "trigger" && n.id !== "queue" && !insightIds.has(n.id) && !optional.has(n.type.replace(/^sg-/, ""))).at(-1);
    if (notify && last) {
      steps.push({ id: "notify", type: notify, column: column(last.x) + 1, y: last.y + 120, config: { when: "always" }, title: "Email notify", description: "Tells people when the run ends" });
      edges.push([last.id, "notify", "done"]);
    }
    return {
      id: `${home.id}:full-pipeline`,
      title: "Full pipeline: every block",
      description: "All the blocks, connected: load, read agreements, match, decide, file, forecast and ROI. Delete the cards you do not need.",
      kind: "process-automation",
      area: home.id,
      subjectAreas: [],
      steps,
      edges,
    };
  };
  templates.splice(0, templates.length, every(), ...c.areas.flatMap((a) => a.subjects.map((s) => forSubject(a.id, s))));
}
