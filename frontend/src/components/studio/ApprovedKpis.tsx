/*
 * The approved KPIs of one Subject Area, as cards with their latest value: what the Report shows for the KPIs a person
 * approved on the canvas. Read again whenever a run ends. A KPI that is more than one number (by month, by
 * agreement) shows how many groups it has and its first few rows.
 */
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { activity, onActivity } from "@/lib/backend";
import { insightsApi, type Kpi } from "@/lib/insights";

const num = (v: unknown) => (typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : String(v ?? "–"));
const withUnit = (v: unknown, unit: string) => `${num(v)}${unit && unit !== "count" ? ` ${unit}` : ""}`;

function Rows({ kpi }: { kpi: Kpi }) {
  const rows = (kpi.sample as { label?: unknown; value?: unknown }[]).filter((r) => r && "value" in r).slice(0, 5);
  if (kpi.rows <= 1 || !rows.length) return null;
  return (
    <ul className="muted small" style={{ margin: "6px 0 0", padding: 0, listStyle: "none" }}>
      {rows.map((r, i) => (
        <li key={i} style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{String(r.label ?? "")}</span>
          <span className="mono">{withUnit(r.value, kpi.unit)}</span>
        </li>
      ))}
    </ul>
  );
}

export function ApprovedKpis({ areaKey, name }: { areaKey: string; name: string }) {
  const [kpis, setKpis] = useState<Kpi[]>([]);
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  const load = useCallback(() => {
    insightsApi.kpis().then((r) => setKpis(r.kpis.filter((k) => k.areaKey === areaKey)), () => setKpis([]));
  }, [areaKey]);
  useEffect(load, [load, stamp]);
  const approved = kpis.filter((k) => k.status === "approved");
  const waiting = kpis.filter((k) => k.status === "proposed").length;
  return (
    <section className="report__section" aria-label={`Approved KPIs of ${name}`}>
      <h2 className="report__subhead">
        Approved KPIs{waiting > 0 && <Badge tone="info">{`${waiting} suggested, not approved yet`}</Badge>}
      </h2>
      {approved.length === 0 ? (
        <p className="muted small">No approved KPI for {name} yet. Approve suggestions on the canvas (select “Propose KPIs”); the next run computes them and they show here.</p>
      ) : (
        <div className="report__stats">
          {approved.map((k) => (
            <Card key={k.id} className="report__stat">
              <CardContent className="report__stat-body">
                <span className="muted small" title={k.definition}>{k.name}</span>
                <span className="report__stat-value">{!k.computed ? "next run" : k.rows > 1 ? `${k.rows.toLocaleString()} groups` : withUnit(k.value, k.unit)}</span>
                <Rows kpi={k} />
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}
