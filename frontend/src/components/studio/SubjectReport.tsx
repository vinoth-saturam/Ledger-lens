/*
 * The report of ONE Subject Area: its own KPIs (the ones approved on the canvas for it, with their latest value),
 * the AI recommendations, then its client reports, one under the other. Each Subject Area has its own report; they are never merged.
 */
import { ScrollArea } from "@/components/ui/scroll-area";
import { ChartColumnIcon } from "@/lib/icons";
import { activity } from "@/lib/backend";
import { AiRecommendations } from "./AiRecommendations";
import { ApprovedKpis } from "./ApprovedKpis";
import { ClientReport } from "./ClientReport";
import { ReportLoading } from "./Loading";
import { RunResults } from "./RunResults";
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

/** `loading`: which client reports have rows is still being asked; they show once it is known */
export function SubjectReport({ subject, useCase, loading }: { subject: ReportSubject; useCase: number | undefined; loading?: boolean }) {
  const source = activity().report.source;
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
            <span className="small">{subject.problem}{subject.tables?.length ? ` Tables: ${subject.tables.join(", ")}.` : ""} {source ? `Latest ${source.mode} run on “${source.dataset}”.` : "Run this canvas to fill its report."}</span>
          </div>
        )}
        <ApprovedKpis areaKey={subject.areaKey} name={subject.name} />
        <AiRecommendations areaKey={subject.areaKey} name={subject.name} />
        {subject.own && source && (
          <RunResults
            key={source.runId}
            options={[{ value: String(source.runId), label: `Latest ${source.mode} run (run ${source.runId})` }]}
          />
        )}
        {loading && <ReportLoading label="Loading the reports…" />}
        {(subject.reports ?? []).map((r) => (
          <ClientReport key={r.id} id={r.id} title={r.title} useCase={useCase} bare />
        ))}
      </div>
    </ScrollArea>
  );
}
