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
import { activity, onActivity } from "@/lib/backend";
import { insightsApi } from "@/lib/insights";
import { showReport, useReportSection } from "@/lib/reportSection";
import { ClientReport } from "./ClientReport";
import { SubjectReport, type ReportSubject } from "./SubjectReport";

export function ReportHub({ useCase, subjects, overview }: { useCase: number | undefined; subjects: string[]; overview: ReactNode }) {
  const section = useReportSection();
  const home = ownSubject();
  const [made, setMade] = useState<ReportSubject[]>([]);
  const [withKpis, setWithKpis] = useState<{ id: string; name: string; areaName: string; areaKey: string; builtin: boolean }[]>([]);
  // The Subject Areas created by hand, and the ones with an approved KPI (whichever area the use case is in): read again
  // whenever this screen opens and whenever a run ends
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => {
    let live = true;
    Promise.all([insightsApi.areas(), insightsApi.kpis()]).then(
      ([r, k]) => {
        if (!live) return;
        const approved = new Set(k.kpis.filter((x) => x.status === "approved").map((x) => x.areaKey));
        setMade(
          r.areas.flatMap((a) =>
            a.subjects.filter((s) => !s.builtin).map((s) => ({ id: `${a.key}/${s.key}`, name: s.name, areaName: a.name, areaKey: `${a.key}/${s.key}`, problem: s.problem, tables: s.tables, own: true })),
          ),
        );
        setWithKpis(r.areas.flatMap((a) => a.subjects.filter((s) => s.builtin && approved.has(`${a.key}/${s.key}`)).map((s) => ({ id: s.key, name: s.name, areaName: a.name, areaKey: `${a.key}/${s.key}`, builtin: true }))));
      },
      () => {
        if (!live) return;
        setMade([]);
        setWithKpis([]);
      },
    );
    return () => void (live = false);
  }, [stamp]);

  const named = (id: string): ReportSubject | undefined => {
    const s = allSubjectAreas.find((x) => x.id === id);
    const area = businessAreas.find((a) => a.subjectAreas.some((x) => x.id === id));
    return s && { id: s.id, name: s.name, areaName: area?.name ?? "", areaKey: `${area?.id}/${s.id}`, reports: s.reports };
  };
  const picked = subjects.map(named).filter((s): s is ReportSubject => !!s);
  const first = picked.length ? picked : [named(home)].filter((s): s is ReportSubject => !!s);
  // A Subject Area with an approved KPI has its report even when the use case is in another one
  const extra = withKpis.filter((w) => !first.some((f) => f.id === w.id)).map((w): ReportSubject => ({ ...named(w.id), id: w.id, name: w.name, areaName: w.areaName, areaKey: w.areaKey }));
  const list = [...first, ...extra, ...made.filter((m) => !first.some((f) => f.id === m.id))];

  // A report id (the library opens "ledger" or "agreements") opens the Subject Area that holds it
  const open = list.find((s) => s.id === section) ?? list.find((s) => (s.reports ?? []).some((r) => r.id === section)) ?? list.find((s) => s.id === home) ?? list[0];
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
