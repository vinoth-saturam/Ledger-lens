/*
 * What shows while something is being fetched, so a screen is never blank: a small spinner with what is happening,
 * and grey shapes (the same shimmer as the KPI cards) where the content will appear. `PageLoading` fills a page,
 * `ReportLoading` stands in for a report (figures, then a table).
 */
import { Spinner } from "@/components/ui/spinner";
import { KpiSkeleton } from "./ApprovedKpis";

/** The whole window, before anything of the Studio is there: a spinner and what is happening, centred */
export function Splash({ label }: { label: string }) {
  return (
    <div className="splash" role="status" aria-live="polite">
      <Spinner size={22} />
      <span>{label}</span>
    </div>
  );
}

export function PageLoading({ label, fill = true }: { label: string; fill?: boolean }) {
  return (
    <div className="pageload" data-fill={fill || undefined} role="status" aria-live="polite">
      <span className="pageload__label">
        <Spinner size={18} />
        <span>{label}</span>
      </span>
      <div className="pageload__body" aria-hidden>
        <KpiSkeleton />
        <TableSkeleton />
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="skel-table" aria-hidden>
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} className="kpi-loading__line" />
      ))}
    </div>
  );
}

/** A report that is still coming: the label says so for a screen reader, the shapes show where the figures will be */
export function ReportLoading({ label = "Loading the report…" }: { label?: string }) {
  return (
    <div className="skel-report" role="status" aria-live="polite">
      <span className="pageload__label">
        <Spinner size={16} />
        <span>{label}</span>
      </span>
      <div aria-hidden>
        <KpiSkeleton />
        <TableSkeleton />
      </div>
    </div>
  );
}

/** A report area that is still coming: one spinner and what is happening, centred in the space it will fill */
export function CenterLoading({ label, hint }: { label: string; hint?: string }) {
  return (
    <div className="centerload" role="status" aria-live="polite">
      <span className="centerload__spin">
        <Spinner size={28} />
      </span>
      <p className="centerload__label">{label}</p>
      {hint && <p className="centerload__hint">{hint}</p>}
    </div>
  );
}
