/*
 * Typed connections. Every pipeline block's manifest lists what it takes from other steps (inputs) and what it hands
 * on (outputs), each with a type such as list[Match]. A step may be connected after another only if the data it takes
 * can come from there: from that step, or from any step before it. The same rule is applied by the canvas drag, the
 * "Connect to…" list and the block picker, so they can never disagree. The service sends the ports with the catalog.
 *
 * What counts as the same data: an identical named model (list[Match]), or the same field name in the same container
 * (list[AgreementRef] is a narrower form of list[EffectiveTerms]: blocks copy their models, they do not import each other).
 * Plain types such as list[str] are not enough on their own: two lists of strings can mean different things.
 * Blocks that take no input (they read tables), the trigger's successors, the analyst queue and other non-pipeline
 * steps connect freely, except that a connection may never close a loop. The AI recommendations also read the tables the
 * steps before them built, so any pipeline step may lead into them, on top of the ones that fill their inputs.
 */
import { defOf, type FlowEdge, type FlowNode, type Graph } from "./flow";

export type Port = { name: string; type: string; description: string };
type Ports = Record<string, Port[]>;
type RawPorts = Record<string, Record<string, [string, unknown]>>;

let inputs: Ports = {};
let outputs: Ports = {};

const toPorts = (raw: RawPorts | undefined): Ports =>
  Object.fromEntries(
    Object.entries(raw ?? {}).map(([type, fields]) => [
      type,
      Object.entries(fields).map(([name, [t, d]]) => ({ name, type: String(t), description: typeof d === "string" ? d : "" })),
    ]),
  );

/** Called once with the catalog's ports. Until it is, no block has any, so every connection is allowed */
export function setPorts(i: RawPorts | undefined, o: RawPorts | undefined) {
  inputs = toPorts(i);
  outputs = toPorts(o);
}

export const inputsOf = (node: FlowNode): Port[] => inputs[node.type] ?? [];
export const outputsOf = (node: FlowNode): Port[] => outputs[node.type] ?? [];

const squash = (t: string) => t.replace(/\s+/g, "");
const container = (t: string) => squash(t).split("[")[0];

/** A type that names a model (list[Match], GraphFile), as opposed to list[str] or dict[str, int], which say nothing about meaning */
const named = (t: string) => /[A-Z]/.test(t);

/** Whether this output can fill that input: the same named model, or the same field name in the same container */
export const fits = (out: Port, into: Port) =>
  (named(out.type) && squash(out.type) === squash(into.type)) || (out.name === into.name && container(out.type) === container(into.type));

/** Steps before this one: everything with a path to it */
export function ancestorsOf(graph: Graph, id: string): Set<string> {
  const seen = new Set<string>();
  const stack = [id];
  while (stack.length) {
    const at = stack.pop() as string;
    for (const e of graph.edges)
      if (e.to === at && !seen.has(e.from)) {
        seen.add(e.from);
        stack.push(e.from);
      }
  }
  return seen;
}

const outputsBefore = (graph: Graph, ids: Iterable<string>): Port[] => {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  return [...ids].flatMap((id) => {
    const n = byId.get(id);
    return n ? outputsOf(n) : [];
  });
};

/** Each input of a step with the step that supplies it, or null where nothing before it does yet */
export function supplyOf(graph: Graph, node: FlowNode): { input: Port; from: FlowNode | null }[] {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const upstream = [...ancestorsOf(graph, node.id)].flatMap((id) => {
    const n = byId.get(id);
    return n ? outputsOf(n).map((port) => ({ port, from: n })) : [];
  });
  return inputsOf(node).map((input) => ({ input, from: upstream.find((u) => fits(u.port, input))?.from ?? null }));
}

/** Steps that read every table built before them: a pipeline step that fills none of their inputs may still lead into them */
const READS_TABLES = new Set(["sg-recommend"]);
const buildsTables = (node: FlowNode) => node.type.startsWith("sg-") && node.type !== "sg-queue";

export type Verdict = {
  ok: boolean;
  /** Why not, in a sentence for the person wiring the flow */
  reason: string;
  /** The inputs of the target step that this connection fills */
  carries: Port[];
};

const describe = (ps: Port[]) => ps.map((p) => `${p.name}: ${p.type}`).join(", ");

/** Whether `from` may be connected to `to`, and if not, why */
export function canConnect(graph: Graph, fromId: string, toId: string): Verdict {
  const from = graph.nodes.find((n) => n.id === fromId);
  const to = graph.nodes.find((n) => n.id === toId);
  const no = (reason: string): Verdict => ({ ok: false, reason, carries: [] });
  if (!from || !to) return no("That step is not on the canvas.");
  if (from.id === to.id) return no("A step cannot connect to itself.");
  if (graph.edges.some((e) => e.from === from.id && e.to === to.id)) return no(`Already connected to “${to.title}”.`);
  if (defOf(to).kind === "trigger") return no("Nothing can lead into the trigger.");
  if (ancestorsOf(graph, from.id).has(to.id)) return no(`“${to.title}” already comes before “${from.title}”, so this would loop back.`);

  const wants = inputsOf(to);
  if (!wants.length) return { ok: true, reason: "", carries: [] };

  const have = outputsBefore(graph, [from.id, ...ancestorsOf(graph, from.id)]);
  const carries = wants.filter((w) => have.some((h) => fits(h, w)));
  if (carries.length || (READS_TABLES.has(to.type) && buildsTables(from))) return { ok: true, reason: "", carries };
  return no(`“${to.title}” takes ${describe(wants)}. Nothing at or before “${from.title}” produces that.`);
}

/** The data an existing connection delivers, for its label */
export function carriedBy(graph: Graph, edge: FlowEdge): Port[] {
  return canConnect({ ...graph, edges: graph.edges.filter((e) => e.id !== edge.id) }, edge.from, edge.to).carries;
}
