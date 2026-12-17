/* Reports follow the selected Subject Area. ShelfGuard Report (the statement's use case) has only its own reports,
 * Results and Validation; Promotion deductions has the run overview; the other subjects show their own KPIs and
 * report sections. */
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { businessAreas } from "@/data/taxonomy";
import { activity, api, onActivity } from "@/lib/backend";
import { showReport, useReportSection } from "@/lib/reportSection";
import { EmptyState } from "@/components/ui/empty-state";
import { ScrollArea } from "@/components/ui/scroll-area";
import { useUseCase } from "@/lib/spec";
import { AiRecommendations } from "./AiRecommendations";
import { ClientReport } from "./ClientReport";
import { CenterLoading } from "./Loading";
import { SubjectReport, type ReportSubject } from "./SubjectReport";

/** The tab a subject without an Overview shows its recommendations in, when its canvas has the card */
const ADVICE = "ai-recommendations";

export function ReportHub({ useCase, area, subjects, overview }: { useCase: number | undefined; area: string; subjects: string[]; overview: ReactNode }) {
  const selection = useReportSection();
  const { spec } = useUseCase();
  const home = subjects[0];
  const scope = `${useCase ?? "new"}:${area}:${home ?? "none"}`;
  const selected = selection.scope === scope ? selection.id : home;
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
  // In the subject's own order (Results, then Validation), whatever order the service lists them in
  // A Subject Area someone made has no fixed report list: it shows the reports copied from the blocks on its canvas
  const blockReports = homeSubject?.own ? available : (homeSubject?.reports ?? []).map((own) => available.find((r) => r.id === own.id)).filter((r): r is { id: string; title: string } => !!r);
  // A subject with no business Overview opens on its first report
  const overviewless = (!!homeSubject?.own && blockReports.some((r) => r.id === "results")) || businessAreas.find((a) => a.id === area)?.subjectAreas.find((s) => s.id === home)?.overview === false;
  const advised = overviewless && !!spec?.graph?.nodes.some((n) => n.type === "sg-recommend" && !n.off);
  const reports = advised && blockReports.length ? [...blockReports, { id: ADVICE, title: "AI recommendations" }] : blockReports;
  const section = overviewless && selected === home ? (reports[0]?.id ?? home) : selected;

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
      {open && open.id === home && reports.length > 0 && (
        <div className="reporthub__tabs">
          <SegmentedControl
            aria-label={`${open.name} reports`}
            kind="tabs"
            size="sm"
            value={homeReport?.id ?? (overviewless ? (reports[0]?.id ?? "") : "overview")}
            onChange={(v) => showReport(v === "overview" ? open.id : v, scope)}
            options={[...(overviewless ? [] : [{ value: "overview", label: "Overview" }]), ...reports.map((r) => ({ value: r.id, label: r.title }))]}
          />
        </div>
      )}
      {!open ? (
        <p className="muted small">Pick a Subject Area on the canvas to see its reports.</p>
      ) : overviewless && open.id === home && !homeReport ? (
        asking ? (
          <CenterLoading label="Loading the reports…" hint="Getting the latest run" />
        ) : (
          <EmptyState bare tall title="Nothing has run yet" text="Start a test run, then open this report." />
        )
      ) : open.id === home ? (
        homeReport?.id === ADVICE ? (
          <ScrollArea className="view" fade>
            <div className="view__inner report">
              <AiRecommendations areaKey={open.areaKey} name={open.name} />
            </div>
          </ScrollArea>
        ) : homeReport ? <ClientReport id={homeReport.id} title={homeReport.title} useCase={useCase} /> : open.id === "promotion-deductions" ? overview : subjectOverview
      ) : (
        subjectOverview
      )}
    </div>
  );
}
