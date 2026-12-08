/*
 * The Report screen: the use case's overview (ReportView), and the client reports beside it.
 */
import type { ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { reportList } from "@/lib/catalog";
import { showReport, useReportSection } from "@/lib/reportSection";
import { ClientReport } from "./ClientReport";

export function ReportHub({ useCase, overview }: { useCase: number | undefined; overview: ReactNode }) {
  const section = useReportSection();
  const reports = reportList();
  const open = reports.find((r) => r.id === section);
  return (
    <div className="reporthub">
      <div className="reporthub__tabs">
        <SegmentedControl
          aria-label="Reports"
          kind="tabs"
          size="sm"
          variant="underline"
          value={open ? section : "overview"}
          onChange={showReport}
          options={[{ value: "overview", label: "Overview" }, ...reports.map((r) => ({ value: r.id, label: r.title }))]}
        />
      </div>
      {open ? <ClientReport id={open.id} title={open.title} useCase={useCase} /> : overview}
    </div>
  );
}
