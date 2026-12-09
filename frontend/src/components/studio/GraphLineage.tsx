/*
 * The knowledge graph of what this canvas serves, drawn from Neo4j: Business Area → Subject Area → KPIs → the tables they
 * are derived from → the entity types behind the tables. A small canvas inside the panel. Every object can
 * be dragged, to untangle the lines when checking; click one to light up what it connects to; + / − (or the wheel)
 * zoom and dragging the background moves the whole picture.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/backend";
import { insightsApi, type GraphEdge, type GraphLineage as Lineage, type GraphNode } from "@/lib/insights";
import { useUseCase } from "@/lib/spec";

const COLUMNS: GraphNode["type"][] = ["business", "subject", "kpi", "table", "entity"];
const LABEL: Record<GraphNode["type"], string> = { business: "Business Area", subject: "Subject Area", kpi: "KPI", table: "Table", entity: "Entity type" };
const COLOR: Record<GraphNode["type"], string> = { business: "#6d28d9", subject: "#2563eb", kpi: "#0f766e", table: "#b45309", entity: "#64748b" };
const KPI_STATUS: Record<string, string> = { approved: "#16a34a", proposed: "#0f766e", rejected: "#9ca3af" };
const W = 1000;
const ROW = 34;

type Pos = Record<string, { x: number; y: number }>;

/** Left to right in the order above, each kind in its own column */
function layout(nodes: GraphNode[]): { pos: Pos; height: number } {
  const pos: Pos = {};
  const used = COLUMNS.filter((c) => nodes.some((n) => n.type === c));
  let height = 120;
  used.forEach((kind, col) => {
    const ofKind = nodes.filter((n) => n.type === kind);
    height = Math.max(height, ofKind.length * ROW + 40);
    ofKind.forEach((n, i) => {
      pos[n.id] = { x: 90 + col * ((W - 180) / Math.max(1, used.length - 1)), y: 30 + i * ROW };
    });
  });
  // A column shorter than the tallest one is centred on it
  used.forEach((kind) => {
    const ofKind = nodes.filter((n) => n.type === kind);
    const shift = (height - 40 - ofKind.length * ROW) / 2;
    ofKind.forEach((n) => (pos[n.id].y += Math.max(0, shift)));
  });
  return { pos, height };
}

function Canvas({ data, big }: { data: Lineage; big: boolean }) {
  const base = useMemo(() => layout(data.nodes), [data]);
  const [pos, setPos] = useState<Pos>(base.pos);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const [picked, setPicked] = useState<string | null>(null);
  const [only, setOnly] = useState(false);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: string | null; x: number; y: number; vx: number; vy: number } | null>(null);
  useEffect(() => setPos(base.pos), [base]);

  const shown = useMemo(() => (only ? data.nodes.filter((n) => n.type !== "kpi" || n.status === "approved") : data.nodes), [data, only]);
  const ids = useMemo(() => new Set(shown.map((n) => n.id)), [shown]);
  const edges = data.edges.filter((e) => ids.has(e.from) && ids.has(e.to));
  const near = useMemo(() => {
    if (!picked) return null;
    const set = new Set([picked]);
    for (const e of edges) {
      if (e.from === picked) set.add(e.to);
      if (e.to === picked) set.add(e.from);
    }
    return set;
  }, [picked, edges]);

  /** A point on the screen as a point in the picture */
  const toWorld = useCallback(
    (cx: number, cy: number) => {
      const el = svg.current;
      if (!el) return { x: 0, y: 0 };
      const m = el.getScreenCTM();
      if (!m) return { x: 0, y: 0 };
      const p = new DOMPoint(cx, cy).matrixTransform(m.inverse());
      return { x: (p.x - view.x) / view.k, y: (p.y - view.y) / view.k };
    },
    [view],
  );

  const down = (e: React.PointerEvent, id: string | null) => {
    e.stopPropagation();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    const w = toWorld(e.clientX, e.clientY);
    drag.current = { id, x: w.x, y: w.y, vx: view.x, vy: view.y };
    if (id) setPicked((p) => (p === id ? null : id));
    else setPicked(null);
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    if (d.id) {
      const w = toWorld(e.clientX, e.clientY);
      setPos((p) => ({ ...p, [d.id as string]: { x: w.x, y: w.y } }));
    } else {
      const el = svg.current;
      const m = el?.getScreenCTM();
      if (!m) return;
      const p0 = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
      // Moving the background: the picture follows the pointer
      setView((v) => ({ ...v, x: v.x + (p0.x - (v.x + d.x * v.k)), y: v.y + (p0.y - (v.y + d.y * v.k)) }));
    }
  };
  const up = () => (drag.current = null);
  /** Zoom about the middle of the picture (or about the pointer for the wheel) */
  const zoom = (factor: number, at?: { x: number; y: number }) =>
    setView((v) => {
      const k = Math.min(3, Math.max(0.3, v.k * factor));
      const cx = at?.x ?? W / 2;
      const cy = at?.y ?? base.height / 2;
      return { k, x: cx - ((cx - v.x) * k) / v.k, y: cy - ((cy - v.y) * k) / v.k };
    });
  const wheel = (e: React.WheelEvent) => {
    // In the panel the wheel scrolls the page; hold Ctrl or ⌘ to zoom there. Expanded, the wheel zooms.
    if (!big && !(e.ctrlKey || e.metaKey)) return;
    const m = svg.current?.getScreenCTM();
    const p = m ? new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()) : undefined;
    zoom(Math.exp(-e.deltaY * 0.0015), p && { x: p.x, y: p.y });
  };

  const counts = COLUMNS.map((c) => [c, data.nodes.filter((n) => n.type === c).length] as const).filter(([, n]) => n > 0);
  const label = (n: GraphNode) => (n.label.length > (big ? 38 : 22) ? `${n.label.slice(0, big ? 36 : 20)}…` : n.label);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6, height: big ? "100%" : undefined }}>
      <div className="small" style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
        {counts.map(([c, n]) => (
          <span key={c} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <span style={{ width: 9, height: 9, borderRadius: 9, background: COLOR[c], display: "inline-block" }} />
            {LABEL[c]} <span className="muted">({n})</span>
          </span>
        ))}
        <label className="small" style={{ marginLeft: "auto", display: "inline-flex", gap: 4, alignItems: "center" }}>
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Approved KPIs only
        </label>
        <span style={{ display: "inline-flex", gap: 2 }}>
          <Button size="sm" variant="ghost" aria-label="Zoom out" onClick={() => zoom(1 / 1.25)}>−</Button>
          <span className="mono small" style={{ alignSelf: "center", minWidth: 38, textAlign: "center" }}>{Math.round(view.k * 100)}%</span>
          <Button size="sm" variant="ghost" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</Button>
        </span>
        <Button size="sm" variant="ghost" onClick={() => { setPos(base.pos); setView({ x: 0, y: 0, k: 1 }); setPicked(null); }}>Reset</Button>
      </div>
      <svg
        ref={svg}
        viewBox={`0 0 ${W} ${base.height}`}
        style={{ width: "100%", height: big ? "100%" : 340, flex: big ? 1 : undefined, backgroundColor: "var(--page-bg, #f8fafc)", backgroundImage: "radial-gradient(#cbd5e1 1px, transparent 1px)", backgroundSize: "18px 18px", border: "1px solid var(--page-line, #e2e8f0)", borderRadius: 10, touchAction: "none", cursor: "grab" }}
        onPointerDown={(e) => down(e, null)}
        onPointerMove={move}
        onPointerUp={up}
        onWheel={wheel}
        role="img"
        aria-label="Knowledge graph of this canvas's Business Area and Subject Area"
      >
        <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
          {edges.map((e: GraphEdge, i) => {
            const a = pos[e.from];
            const b = pos[e.to];
            if (!a || !b) return null;
            const lit = !near || (near.has(e.from) && near.has(e.to));
            return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="#94a3b8" strokeWidth={lit ? 1.4 : 0.6} opacity={lit ? 0.9 : 0.15}><title>{e.rel}</title></line>;
          })}
          {shown.map((n) => {
            const p = pos[n.id];
            if (!p) return null;
            const lit = !near || near.has(n.id);
            const fill = n.type === "kpi" ? KPI_STATUS[n.status ?? "proposed"] ?? COLOR.kpi : COLOR[n.type];
            return (
              <g key={n.id} transform={`translate(${p.x} ${p.y})`} opacity={lit ? 1 : 0.2} style={{ cursor: "move" }} onPointerDown={(e) => down(e, n.id)}>
                <circle r={picked === n.id ? 9 : 7} fill={fill} stroke="#fff" strokeWidth={2} />
                <text x={12} y={4} fontSize={big ? 12 : 11} fill="currentColor" style={{ pointerEvents: "none" }}>{label(n)}</text>
                <title>{`${LABEL[n.type]}: ${n.label}${n.status ? ` (${n.status})` : ""}`}</title>
              </g>
            );
          })}
        </g>
      </svg>
      <p className="muted small" style={{ margin: 0 }}>Drag an object to move it · click one to light up its links{big ? " · scroll to zoom · drag the background to move all" : " · + / − or Ctrl + scroll to zoom · drag the background to move all"}. KPI colours: green approved, teal proposed.</p>
    </div>
  );
}

export function GraphLineage() {
  const spec = useUseCase().spec;
  const [data, setData] = useState<Lineage | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const load = useCallback(() => {
    setError("");
    insightsApi.lineage(spec?.id).then(setData, (e) => setError(e instanceof ApiError ? e.message : "Could not read the graph"));
  }, [spec?.id]);
  useEffect(() => {
    if (open) load();
  }, [open, load]);
  return (
    <details onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)} style={{ marginBottom: 8 }}>
      <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>Knowledge graph (Neo4j)</summary>
      <div style={{ marginTop: 6 }}>
        {error && <p className="small" role="alert">{error}</p>}
        {data && !data.connected && <p className="muted small">Neo4j is not connected: run `make infra-up` and restart the service.</p>}
        {data?.connected && data.nodes.length === 0 && <p className="muted small">Nothing in the graph for this canvas yet: run the flow.</p>}
        {data?.connected && data.nodes.length > 0 && (
          <>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
              <Button size="sm" variant="ghost" onClick={load}>Refresh</Button>
            </div>
            <Canvas data={data} big={false} />
          </>
        )}
      </div>
    </details>
  );
}
