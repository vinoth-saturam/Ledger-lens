/*
 * The Report screen: one report per Subject Area, as tabs: the use case's selected ones, then the ones you created
 * yourself (Business / Subject Area form on the KPI proposals step). The first Subject Area is the whole pipeline,
 * and its report is the overview (ReportView); every other one has its own report (SubjectReport) with only its own
 * KPIs and tables. Nothing is merged into one report.
 */
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { allSubjectAreas, businessAreas } from "@/data/taxonomy";
import { ownSubject } from "@/lib/catalog";
import { activity, api, onActivity } from "@/lib/backend";
import { useUseCase } from "@/lib/spec";
import { insightsApi } from "@/lib/insights";
import { showReport, useReportSection } from "@/lib/reportSection";
import { ClientReport } from "./ClientReport";
import { SubjectReport, type ReportSubject } from "./SubjectReport";

export function ReportHub({ useCase, subjects, overview }: { useCase: number | undefined; subjects: string[]; overview: ReactNode }) {
  const section = useReportSection();
  const home = subjects[0] ?? ownSubject();
  const [made, setMade] = useState<ReportSubject[]>([]);
  const [available, setAvailable] = useState<{ id: string; title: string }[]>([]);
  const area = useUseCase().spec?.area;
  // The Subject Areas added by hand to this canvas's Business Area: read again when this screen opens and when a run ends.
  // Only this canvas's own Business Area and Subject Area(s) have a report here.
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => {
    let live = true;
    insightsApi.areas().then(
      (r) => {
        if (!live) return;
        setMade(
          r.areas
            .filter((a) => !area || a.key === area)
            .flatMap((a) =>
              a.subjects.filter((s) => !s.builtin).map((s) => ({ id: s.key, name: s.name, areaName: a.name, areaKey: `${a.key}/${s.key}`, problem: s.problem, tables: s.tables, own: true })),
            ),
        );
      },
      () => live && setMade([]),
    );
    return () => void (live = false);
  }, [stamp, area]);
  useEffect(() => {
    let live = true;
    if (!useCase) return;
    api<{ reports: { id: string; title: string }[] }>(`/studio/reports/available?useCase=${useCase}`).then(
      (r) => live && setAvailable(r.reports),
      () => live && setAvailable([]),
    );
    return () => { live = false; };
  }, [useCase, stamp]);

  const named = (id: string): ReportSubject | undefined => {
    const s = allSubjectAreas.find((x) => x.id === id);
    const area = businessAreas.find((a) => a.subjectAreas.some((x) => x.id === id));
    return s && { id: s.id, name: s.name, areaName: area?.name ?? "", areaKey: `${area?.id}/${s.id}`, reports: s.reports, own: s.custom, problem: s.problem, tables: s.goldTables };
  };
  const picked = subjects.map(named).filter((s): s is ReportSubject => !!s);
  const first = picked.length ? picked : [named(home)].filter((s): s is ReportSubject => !!s);
  const list = [...first, ...made.filter((m) => !first.some((f) => f.id === m.id))];

  // A report id (the library opens "ledger" or "agreements") opens the Subject Area that holds it
  const open = list.find((s) => s.id === section) ?? list.find((s) => available.some((r) => r.id === section) && s.id === home) ?? list.find((s) => s.id === home) ?? list[0];
  const homeReport = open?.id === home ? available.find((r) => r.id === section) : undefined;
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
      {open && open.id === home && available.length > 0 && (
        <div className="reporthub__tabs">
          <SegmentedControl
            aria-label={`${open.name} reports`}
            kind="tabs"
            size="sm"
            value={homeReport?.id ?? "overview"}
            onChange={(v) => showReport(v === "overview" ? open.id : v)}
            options={[{ value: "overview", label: "Overview" }, ...available.map((r) => ({ value: r.id, label: r.title }))]}
          />
        </div>
      )}
      {!open ? (
        overview
      ) : open.id === home ? (
        homeReport ? <ClientReport id={homeReport.id} title={homeReport.title} useCase={useCase} /> : overview
      ) : (
        <SubjectReport key={open.id} subject={open} useCase={useCase} />
      )}
    </div>
  );
}
