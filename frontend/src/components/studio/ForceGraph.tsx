/*
 * A graph drawn on a small canvas: nodes grouped by colour, links with arrows. The layout is worked out once
 * (a short force simulation that keeps each group in its own band); then every node can be dragged,
 * hovering or clicking one lights up what it touches, the wheel or the buttons zoom, and the background pans.
 */
import { useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

export type GNode = { id: string; label: string; group: string; sub?: string };
export type GLink = { from: string; to: string; label?: string };
/** `col`: in the column layout, groups with the same `col` share a column (e.g. approved and suggested KPIs) */
export type GGroup = { id: string; label: string; color: string; col?: number };

/** `name`: where a crowded column writes its names, so they never run into the next node. Unset: above, with `sub` below */
type Pos = Record<string, { x: number; y: number; name?: "right" | "line"; cut?: boolean }>;
const W = 1000;
const H = 560;
/** Below this gap a node has no room for a line above and a line below it */
const ROOM = 56;
/** Below this one, not even for a line above it: the name goes beside the node, whatever the column */
const TIGHT = 30;
/** The least height a row of names takes: a column with more nodes than fit makes the picture taller */
const ROW = 17;
/** The most letters of a name that fit before the next column; the whole name shows on hover */
const CUT = 44;

/** Deterministic: starting places come from the group's band and the node's order, never from a random number */
function simulate(nodes: GNode[], links: GLink[], groups: GGroup[]): Pos {
  const pos: Pos = {};
  const band = (g: string) => 90 + (Math.max(0, groups.findIndex((x) => x.id === g)) * (W - 180)) / Math.max(1, groups.length - 1);
  const seen: Record<string, number> = {};
  const count = (g: string) => nodes.filter((n) => n.group === g).length;
  for (const n of nodes) {
    const i = (seen[n.group] = (seen[n.group] ?? -1) + 1);
    pos[n.id] = { x: band(n.group), y: 40 + ((i + 0.5) / Math.max(1, count(n.group))) * (H - 80) };
  }
  const vel: Pos = Object.fromEntries(nodes.map((n) => [n.id, { x: 0, y: 0 }]));
  const ids = nodes.map((n) => n.id);
  for (let step = 0; step < 320; step++) {
    const cool = 1 - step / 320;
    for (let a = 0; a < ids.length; a++)
      for (let b = a + 1; b < ids.length; b++) {
        const p = pos[ids[a]];
        const q = pos[ids[b]];
        const dx = p.x - q.x || 0.01;
        const dy = p.y - q.y || 0.01;
        const d2 = Math.max(dx * dx + dy * dy, 400);
        const f = 5200 / d2;
        const d = Math.sqrt(d2);
        vel[ids[a]].x += (dx / d) * f;
        vel[ids[a]].y += (dy / d) * f;
        vel[ids[b]].x -= (dx / d) * f;
        vel[ids[b]].y -= (dy / d) * f;
      }
    for (const l of links) {
      const p = pos[l.from];
      const q = pos[l.to];
      if (!p || !q) continue;
      const dx = q.x - p.x;
      const dy = q.y - p.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - 150) * 0.02;
      vel[l.from].x += (dx / d) * f;
      vel[l.from].y += (dy / d) * f;
      vel[l.to].x -= (dx / d) * f;
      vel[l.to].y -= (dy / d) * f;
    }
    for (const n of nodes) {
      const v = vel[n.id];
      const p = pos[n.id];
      v.x += (band(n.group) - p.x) * 0.012;
      v.y += (H / 2 - p.y) * 0.004;
      p.x = Math.min(W - 50, Math.max(50, p.x + v.x * 0.5 * cool));
      p.y = Math.min(H - 30, Math.max(30, p.y + v.y * 0.5 * cool));
      v.x *= 0.6;
      v.y *= 0.6;
    }
  }
  return pos;
}

/** Columns left to right, one per group (or per `col`), nodes spread evenly down each column in the order given */
function columns(nodes: GNode[], groups: GGroup[]): { pos: Pos; height: number } {
  const colOf = (g: string) => {
    const i = groups.findIndex((x) => x.id === g);
    return groups[i]?.col ?? Math.max(0, i);
  };
  const used = [...new Set(nodes.map((n) => colOf(n.group)))].sort((a, b) => a - b);
  const height = Math.max(H, 72 + ROW * Math.max(0, ...used.map((c) => nodes.filter((n) => colOf(n.group) === c).length)));
  const pos: Pos = {};
  // A crowded column that is not the last one needs the room to its right for its names
  const crowded = used.findIndex((c, ci) => ci < used.length - 1 && (height - 72) / nodes.filter((n) => colOf(n.group) === c).length < TIGHT);
  const place = (ci: number) => (crowded > 0 ? (ci <= crowded ? 90 + (ci * 370) / crowded : 460 + ((ci - crowded) * (W - 110 - 460)) / (used.length - 1 - crowded)) : 110 + (ci * (W - 220)) / (used.length - 1));
  used.forEach((c, ci) => {
    const here = nodes.filter((n) => colOf(n.group) === c);
    const gap = (height - 72) / here.length;
    const tight = gap < ROOM;
    const last = ci === used.length - 1;
    const name = !tight ? undefined : last || gap < TIGHT ? "right" : "line";
    const x = used.length === 1 ? W / 2 : last && tight ? W - 240 : place(ci) - (tight && crowded < 0 && ci > 0 ? 60 * (ci / (used.length - 1)) : 0);
    here.forEach((n, i) => {
      pos[n.id] = { x, y: 36 + ((i + 0.5) / here.length) * (height - 72), name, cut: name === "right" && !last };
    });
  });
  return { pos, height };
}

export function ForceGraph({ nodes, links, groups, layout = "force" }: { nodes: GNode[]; links: GLink[]; groups: GGroup[]; layout?: "force" | "columns" }) {
  const { pos: base, height } = useMemo(() => (layout === "columns" ? columns(nodes, groups) : { pos: simulate(nodes, links, groups), height: H }), [nodes, links, groups, layout]);
  const [moved, setMoved] = useState<Pos>({});
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const [lit, setLit] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: string | null; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);
  const at = (id: string) => moved[id] ?? base[id];
  const color = (g: string) => groups.find((x) => x.id === g)?.color ?? "#64748b";
  const focus = pinned ?? lit;
  const near = useMemo(() => {
    if (!focus) return null;
    const set = new Set([focus]);
    for (const l of links) {
      if (l.from === focus) set.add(l.to);
      if (l.to === focus) set.add(l.from);
    }
    return set;
  }, [focus, links]);

  const scale = () => {
    const r = svg.current?.getBoundingClientRect();
    return r ? W / r.width / view.k : 1;
  };
  const onDown = (e: React.PointerEvent, id: string | null) => {
    e.stopPropagation();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    const p = id ? at(id) : view;
    drag.current = { id, sx: e.clientX, sy: e.clientY, ox: p.x, oy: p.y, moved: false };
  };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.sx;
    const dy = e.clientY - d.sy;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (d.id) setMoved((m) => ({ ...m, [d.id as string]: { x: d.ox + dx * scale(), y: d.oy + dy * scale() } }));
    else setView((v) => ({ ...v, x: d.ox + dx * (W / (svg.current?.getBoundingClientRect().width || W)), y: d.oy + dy * (W / (svg.current?.getBoundingClientRect().width || W)) }));
  };
  const onUp = (id: string | null) => {
    const d = drag.current;
    drag.current = null;
    if (d && !d.moved) setPinned((p) => (id && p !== id ? id : null));
  };
  const zoom = (f: number) => setView((v) => ({ ...v, k: Math.min(3, Math.max(0.4, v.k * f)) }));
  const width = (l: GLink) => (focus && (l.from === focus || l.to === focus) ? 2 : 1.2);

  return (
    <div className="fg">
      <div className="fg__bar">
        <div className="fg__legend">
          {groups.filter((g) => nodes.some((n) => n.group === g.id)).map((g) => (
            <span key={g.id} className="fg__key">
              <i style={{ background: g.color }} />
              {g.label}
            </span>
          ))}
        </div>
        <div className="fg__tools">
          <Button size="sm" variant="ghost" onClick={() => zoom(1.2)} aria-label="Zoom in">+</Button>
          <Button size="sm" variant="ghost" onClick={() => zoom(1 / 1.2)} aria-label="Zoom out">−</Button>
          <Button size="sm" variant="ghost" onClick={() => { setMoved({}); setView({ x: 0, y: 0, k: 1 }); setPinned(null); }}>Reset</Button>
        </div>
      </div>
      <svg
        ref={svg}
        className="fg__svg"
        viewBox={`0 0 ${W} ${height}`}
        style={height > H ? { maxHeight: "none" } : undefined}
        role="img"
        aria-label="Graph"
        onPointerDown={(e) => onDown(e, null)}
        onPointerMove={onMove}
        onPointerUp={() => onUp(null)}
        onWheel={(e) => zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1)}
      >
        <defs>
          <marker id="fg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0 0 L10 5 L0 10 z" fill="#94a3b8" />
          </marker>
        </defs>
        <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
          {links.map((l, i) => {
            const p = base[l.from] && at(l.from);
            const q = base[l.to] && at(l.to);
            if (!p || !q) return null;
            const dim = near && !(near.has(l.from) && near.has(l.to));
            const dx = q.x - p.x;
            const dy = q.y - p.y;
            const d = Math.sqrt(dx * dx + dy * dy) || 1;
            const x2 = q.x - (dx / d) * 16;
            const y2 = q.y - (dy / d) * 16;
            return (
              <g key={`${l.from}>${l.to}>${i}`} opacity={dim ? 0.12 : 1}>
                <line x1={p.x} y1={p.y} x2={x2} y2={y2} stroke={dim ? "#cbd5e1" : "#94a3b8"} strokeWidth={width(l)} markerEnd="url(#fg-arrow)" />
                {l.label && !dim && near && <text x={(p.x + q.x) / 2} y={(p.y + q.y) / 2 - 4} className="fg__edge" textAnchor="middle">{l.label}</text>}
                <title>{l.label ?? ""}</title>
              </g>
            );
          })}
          {nodes.map((n) => {
            const p = at(n.id);
            const dim = near && !near.has(n.id);
            const on = focus === n.id;
            return (
              <g
                key={n.id}
                transform={`translate(${p.x} ${p.y})`}
                opacity={dim ? 0.2 : 1}
                className="fg__node"
                onPointerDown={(e) => onDown(e, n.id)}
                onPointerMove={onMove}
                onPointerUp={() => onUp(n.id)}
                onPointerEnter={() => setLit(n.id)}
                onPointerLeave={() => setLit(null)}
              >
                <circle r={on ? 13 : 10} fill={color(n.group)} stroke="#fff" strokeWidth={2.5} />
                {base[n.id].name ? (
                  <text {...(base[n.id].name === "right" ? { x: 18, y: 4 } : { y: -16, textAnchor: "middle" })} className="fg__label">
                    {base[n.id].cut && n.label.length > CUT ? `${n.label.slice(0, CUT - 1).trimEnd()}…` : n.label}
                    {n.sub && !base[n.id].cut && <tspan dx={6} className="fg__sub fg__sub--line">{n.sub}</tspan>}
                  </text>
                ) : (
                  <>
                    <text y={-16} textAnchor="middle" className="fg__label">{n.label}</text>
                    {n.sub && <text y={25} textAnchor="middle" className="fg__sub">{n.sub}</text>}
                  </>
                )}
                <title>{`${n.label}${n.sub ? ` · ${n.sub}` : ""}`}</title>
              </g>
            );
          })}
        </g>
      </svg>
      <p className="muted small fg__hint">Drag a point to move it, click one to hold its links, scroll to zoom, drag the background to move the picture.</p>
    </div>
  );
}
