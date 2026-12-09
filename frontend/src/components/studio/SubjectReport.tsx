/*
 * The report of ONE Subject Area: its own KPIs (the ones approved on the canvas for it, with their latest value),
 * then its client reports, one under the other. Each Subject Area has its own report; they are never merged.
 */
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { ChartColumnIcon } from "@/lib/icons";
import { insightsApi, type Kpi } from "@/lib/insights";
import { ClientReport } from "./ClientReport";
import { TileIcon } from "./Dashboard";

/** What a report needs of a Subject Area: a built-in one has client reports, one you created has a problem and tables */
export type ReportSubject = {
  id: string;
  name: string;
  areaName: string;
  areaKey: string;
  reports?: { id: string; title: string }[];
  problem?: string;
  tables?: string[];
  own?: boolean;
};

const shown = (k: Kpi) => {
  if (k.value === null || k.value === undefined) return "–";
  const n = k.value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  return k.unit && k.unit !== "count" ? `${n} ${k.unit}` : n;
};

export function SubjectReport({ subject, useCase }: { subject: ReportSubject; useCase: number | undefined }) {
  const [kpis, setKpis] = useState<Kpi[]>([]);
  useEffect(() => {
    let live = true;
    insightsApi
      .kpis()
      .then((r) => live && setKpis(r.kpis.filter((k) => k.areaKey === subject.areaKey)))
      .catch(() => live && setKpis([]));
    return () => void (live = false);
  }, [subject.areaKey]);
  const approved = kpis.filter((k) => k.status === "approved");
  const waiting = kpis.filter((k) => k.status === "proposed").length;
  return (
    <ScrollArea className="view" fade>
      <div className="view__inner report">
        <header className="view__head">
          <div className="view__title">
            <h1>
              <TileIcon icon={ChartColumnIcon} />
              {subject.name}
            </h1>
            <p className="muted small">{subject.areaName} · report for this Subject Area only</p>
          </div>
        </header>
        {subject.own && (
          <div className="view__note" role="note">
            <span className="small">{subject.problem}{subject.tables?.length ? ` Tables: ${subject.tables.join(", ")}.` : ""}</span>
          </div>
        )}
        <section className="report__section" aria-label="KPIs of this Subject Area">
          <h2 className="report__subhead">KPIs{waiting > 0 && <Badge tone="info">{`${waiting} suggested, not approved yet`}</Badge>}</h2>
          {approved.length === 0 ? (
            <p className="muted small">No approved KPI for {subject.name} yet. Approve suggestions on the canvas (select the KPI proposals step); each run after that computes them here.</p>
          ) : (
            <div className="report__stats">
              {approved.map((k) => (
                <Card key={k.id} className="report__stat">
                  <CardContent className="report__stat-body">
                    <span className="muted small" title={k.definition}>{k.name}</span>
                    <span className="report__stat-value">{k.computed ? shown(k) : "next run"}</span>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </section>
        {(subject.reports ?? []).map((r) => (
          <ClientReport key={r.id} id={r.id} title={r.title} useCase={useCase} bare />
        ))}
      </div>
    </ScrollArea>
  );
}
