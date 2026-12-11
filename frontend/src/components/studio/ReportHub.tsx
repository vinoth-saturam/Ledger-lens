/* Reports follow the selected Subject Area. Promotion deductions has the run overview;
 * other subjects show their own KPIs and report sections. */
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { businessAreas } from "@/data/taxonomy";
import { activity, api, onActivity } from "@/lib/backend";
import { showReport, useReportSection } from "@/lib/reportSection";
import { ClientReport } from "./ClientReport";
import { SubjectReport, type ReportSubject } from "./SubjectReport";

export function ReportHub({ useCase, area, subjects, overview }: { useCase: number | undefined; area: string; subjects: string[]; overview: ReactNode }) {
  const selection = useReportSection();
  const home = subjects[0];
  const scope = `${useCase ?? "new"}:${area}:${home ?? "none"}`;
  const section = selection.scope === scope ? selection.id : home;
  const [loaded, setLoaded] = useState<{ scope: string; reports: { id: string; title: string }[] }>({ scope: "", reports: [] });
  const available = loaded.scope === scope ? loaded.reports : [];
  // Until the service says which reports have rows, the Subject Area's reports show as loading
  const asking = !!useCase && !!home && loaded.scope !== scope;
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => {
    let live = true;
    if (!useCase || !home) {
      setLoaded({ scope, reports: [] });
      return;
    }
    api<{ reports: { id: string; title: string }[] }>(`/studio/reports/available?useCase=${useCase}`).then(
      (r) => live && setLoaded({ scope, reports: r.reports }),
      () => live && setLoaded({ scope, reports: [] }),
    );
    return () => { live = false; };
  }, [useCase, area, home, stamp]);

  const named = (id: string): ReportSubject | undefined => {
    const business = businessAreas.find((a) => a.id === area);
    const s = business?.subjectAreas.find((x) => x.id === id);
    return s && { id: s.id, name: s.name, areaName: business?.name ?? "", areaKey: `${area}/${s.id}`, reports: s.reports, own: s.custom, problem: s.problem, tables: s.goldTables };
  };
  const picked = subjects.map(named).filter((s): s is ReportSubject => !!s);
  const list = picked;
  const homeSubject = list.find((s) => s.id === home);
  const reports = available.filter((r) => homeSubject?.reports?.some((own) => own.id === r.id));

  // A report id (the library opens "ledger" or "agreements") opens the Subject Area that holds it
  const open = list.find((s) => s.id === section) ?? list.find((s) => reports.some((r) => r.id === section) && s.id === home) ?? homeSubject ?? list[0];
  const homeReport = open?.id === home ? reports.find((r) => r.id === section) : undefined;
  const subjectOverview = open && <SubjectReport key={open.id} subject={{ ...open, reports: open.own ? [] : open.reports?.filter((r) => reports.some((a) => a.id === r.id)) }} useCase={useCase} loading={asking && open.id === home} />;
  return (
    <div className="reporthub">
      {list.length > 1 && <div className="reporthub__tabs">
        <SegmentedControl
          aria-label="Subject Area reports"
          kind="tabs"
          size="sm"
          variant="underline"
          value={open?.id ?? ""}
          onChange={(id) => showReport(id, scope)}
          options={list.map((s) => ({ value: s.id, label: s.name }))}
        />
      </div>}
      {open && open.id === home && !open.own && reports.length > 0 && (
        <div className="reporthub__tabs">
          <SegmentedControl
            aria-label={`${open.name} reports`}
            kind="tabs"
            size="sm"
            value={homeReport?.id ?? "overview"}
            onChange={(v) => showReport(v === "overview" ? open.id : v, scope)}
            options={[{ value: "overview", label: "Overview" }, ...reports.map((r) => ({ value: r.id, label: r.title }))]}
          />
        </div>
      )}
      {!open ? (
        <p className="muted small">Pick a Subject Area on the canvas to see its reports.</p>
      ) : open.id === home ? (
        homeReport ? <ClientReport id={homeReport.id} title={homeReport.title} useCase={useCase} /> : open.id === "promotion-deductions" ? overview : subjectOverview
      ) : (
        subjectOverview
      )}
    </div>
  );
}
