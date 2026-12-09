/*
 * The Report screen: one report per Subject Area of the use case, as tabs. The first Subject Area is the whole
 * pipeline, and its report is the overview (ReportView); every other one has its own report (SubjectReport) with only
 * its own KPIs and tables. Nothing is merged into one report.
 */
import type { ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { allSubjectAreas, businessAreas } from "@/data/taxonomy";
import { ownSubject } from "@/lib/catalog";
import { showReport, useReportSection } from "@/lib/reportSection";
import { ClientReport } from "./ClientReport";
import { SubjectReport } from "./SubjectReport";

export function ReportHub({ useCase, subjects, overview }: { useCase: number | undefined; subjects: string[]; overview: ReactNode }) {
  const section = useReportSection();
  const home = ownSubject();
  const chosen = allSubjectAreas.filter((s) => subjects.includes(s.id));
  const list = chosen.length ? chosen : allSubjectAreas.filter((s) => s.id === home);
  // A report id (the library opens "ledger" or "agreements") opens the Subject Area that holds it
  const wanted = list.find((s) => s.id === section) ?? list.find((s) => (s.reports ?? []).some((r) => r.id === section));
  const open = wanted ?? list.find((s) => s.id === home) ?? list[0];
  const area = open ? businessAreas.find((a) => a.subjectAreas.some((s) => s.id === open.id)) : undefined;
  const homeReport = open?.id === home ? (open.reports ?? []).find((r) => r.id === section) : undefined;
  return (
    <div className="reporthub">
      <div className="reporthub__tabs">
        <SegmentedControl
          aria-label="Subject Area reports"
          kind="tabs"
          size="sm"
          variant="underline"
          value={open?.id ?? ""}
          onChange={showReport}
          options={list.map((s) => ({ value: s.id, label: s.name }))}
        />
      </div>
      {open && open.id === home && (open.reports ?? []).length > 0 && (
        <div className="reporthub__tabs">
          <SegmentedControl
            aria-label={`${open.name} reports`}
            kind="tabs"
            size="sm"
            value={homeReport?.id ?? "overview"}
            onChange={(v) => showReport(v === "overview" ? open.id : v)}
            options={[{ value: "overview", label: "Overview" }, ...(open.reports ?? []).map((r) => ({ value: r.id, label: r.title }))]}
          />
        </div>
      )}
      {!open ? overview : open.id === home ? (
        homeReport ? <ClientReport id={homeReport.id} title={homeReport.title} useCase={useCase} /> : overview
      ) : <SubjectReport key={open.id} subject={open} areaName={area?.name ?? ""} areaKey={`${area?.id}/${open.id}`} useCase={useCase} />}
    </div>
  );
}
