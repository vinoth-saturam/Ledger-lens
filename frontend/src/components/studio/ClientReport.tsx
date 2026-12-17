/*
 * One client report (service/reports.py): its figures, its tables, and what is behind a row. Every report has the same
 * shape, so this one screen shows them all, in the Report screen's cards. Tables can be searched, show 50 rows at a
 * time, and export every row as CSV.
 */
import { Fragment, useEffect, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { CodeBlock } from "@/components/ui/code-block";
import { EmptyState } from "@/components/ui/empty-state";
import { ScrollArea } from "@/components/ui/scroll-area";
import { TextField } from "@/components/ui/text-field";
import { activity, api, onActivity } from "@/lib/backend";
import { rupees, when } from "@/lib/format";
import { ChartColumnIcon, ChevronDownIcon, ChevronRightIcon, DownloadIcon, HandCoinsIcon, SearchIcon, TableIcon } from "@/lib/icons";
import { TileIcon } from "./Dashboard";
import { Icon } from "./Icon";
import { ReportLoading, TableSkeleton } from "./Loading";

type Type = "text" | "int" | "number" | "money" | "pct" | "time";
type Column = { key: string; label: string; type: Type };
type Row = Record<string, string | number | null>;
type Section = { id: string; title: string; text: string; columns: Column[]; rows: Row[] };
type Part = { label: string; value: number; pct: number | null; tone: "good" | "warn" | "bad" };
type Data = {
  id: string;
  title: string;
  source: string | null;
  stats: { label: string; value: number | null; type: Type }[];
  sections: Section[];
  /** One whole split into parts, drawn as a bar above the tables */
  split?: { title: string; parts: Part[] } | null;
  note: string;
  empty: string;
};
type Detail = { title: string; text?: string; columns: Column[]; rows: Row[] };

const PAGE = 50;
const numeric = (t: Type) => t === "int" || t === "number" || t === "money" || t === "pct";

function show(value: string | number | null | undefined, type: Type) {
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value !== "number") return value;
  if (type === "money") return rupees(value);
  if (type === "pct") return `${value.toLocaleString("en", { maximumFractionDigits: 1 })}%`;
  if (type === "time") return when(value);
  return value.toLocaleString("en-IN", { maximumFractionDigits: 1 });
}

function Table({ label, columns, rows, open, onOpen, detail }: {
  label: string;
  columns: Column[];
  rows: Row[];
  open?: string | null;
  onOpen?: (key: string) => void;
  detail?: React.ReactNode;
}) {
  return (
    <div className="rtable">
      <table aria-label={label}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" data-num={numeric(c.type) || undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => {
            const key = onOpen && typeof row._key === "string" ? row._key : null;
            const expanded = key !== null && key === open;
            return (
              <Fragment key={key ?? i}>
                <tr data-open={expanded || undefined}>
                  {columns.map((c, j) => (
                    <td key={c.key} data-num={numeric(c.type) || undefined} data-long={String(row[c.key] ?? "").length > 40 || undefined}>
                      {j === 0 && key !== null ? (
                        <button type="button" className="rtable__open" aria-expanded={expanded} onClick={() => onOpen!(key)}>
                          <Icon icon={expanded ? ChevronDownIcon : ChevronRightIcon} size={14} />
                          {show(row[c.key], c.type)}
                        </button>
                      ) : (
                        show(row[c.key], c.type)
                      )}
                    </td>
                  ))}
                </tr>
                {expanded && (
                  <tr className="rtable__detail">
                    <td colSpan={columns.length}>{detail}</td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Behind({ url }: { url: string }) {
  const [data, setData] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setData(null);
    setError("");
    api<Detail>(url).then(
      (d) => current && setData(d),
      (e: Error) => current && setError(e.message),
    );
    return () => void (current = false);
  }, [url]);
  if (error) return <p role="alert" className="small">{error}</p>;
  if (!data) return <TableSkeleton rows={3} />;
  return (
    <div className="rtable__behind">
      <h4 className="small">{data.title}</h4>
      {data.text && (data.columns.length ? <p className="muted small">{data.text}</p> : <CodeBlock code={data.text} language="markdown" maxHeight={360} />)}
      {data.columns.length > 0 && (data.rows.length ? <Table label={data.title} columns={data.columns} rows={data.rows} /> : <p className="muted small">Nothing to show.</p>)}
    </div>
  );
}

/** One whole in parts: ₹100 as one bar, each part's rupees printed in it, and its name and amount below */
function SplitCard({ split }: { split: NonNullable<Data["split"]> }) {
  const parts = split.parts.filter((p) => p.value > 0);
  const per100 = (p: Part) => `₹${Math.round(p.pct ?? 0)}`;
  const said = (p: Part) => `${p.label}: ${per100(p)} of every ₹100, ${rupees(p.value)}`;
  return (
    <Card className="report__trend">
      <CardHeader icon={<TileIcon icon={HandCoinsIcon} active />} title={split.title} titleAs="h2" />
      <CardContent className="report__trend-body">
        <div className="split__bar" role="img" aria-label={parts.map(said).join(". ")}>
          {parts.map((p) => (
            <span key={p.label} className="split__part" data-tone={p.tone} style={{ flexGrow: p.pct ?? 0 }} title={said(p)}>
              {(p.pct ?? 0) >= 4 && per100(p)}
            </span>
          ))}
        </div>
        <ul className="split__legend small">
          {parts.map((p) => (
            <li key={p.label}>
              <i className="split__key" data-tone={p.tone} aria-hidden="true" />
              <span>{p.label}</span>
              <strong>{rupees(p.value)}</strong>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function SectionCard({ report, section, useCase }: { report: string; section: Section; useCase: number | undefined }) {
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [open, setOpen] = useState<string | null>(null);
  const q = query.trim().toLowerCase();
  const rows = q ? section.rows.filter((r) => section.columns.some((c) => String(show(r[c.key], c.type)).toLowerCase().includes(q))) : section.rows;
  const shown = rows.slice(0, limit);
  const scope = useCase ? `useCase=${useCase}` : "";
  const drill = section.rows.some((r) => typeof r._key === "string");
  const searchable = section.rows.length > 10;
  return (
    <Card className="report__trend">
      <CardHeader
        icon={<TileIcon icon={TableIcon} active />}
        title={section.title}
        description={section.text || undefined}
        titleAs="h2"
        action={
          <span className="report__chart-controls">
            {searchable && (
              <TextField
                size="sm"
                aria-label={`Search ${section.title}`}
                placeholder="Search"
                prefix={<Icon icon={SearchIcon} />}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setLimit(PAGE);
                }}
                clearable
              />
            )}
            <a className="rtable__export small" href={`/api/studio/reports/${report}.csv?section=${section.id}${scope && `&${scope}`}`} download>
              <Icon icon={DownloadIcon} size={14} />
              CSV
            </a>
          </span>
        }
      />
      <CardContent className="report__trend-body">
        {shown.length ? (
          <Table
            label={section.title}
            columns={section.columns}
            rows={shown}
            open={open}
            onOpen={drill ? (key) => setOpen((o) => (o === key ? null : key)) : undefined}
            detail={open && <Behind url={`/studio/reports/${report}/detail?key=${encodeURIComponent(open)}${scope && `&${scope}`}`} />}
          />
        ) : (
          <p className="muted small">{q ? `Nothing matches “${query}”.` : "Nothing to show."}</p>
        )}
        <div className="rtable__foot">
          <span className="muted small">{`${shown.length.toLocaleString()} of ${rows.length.toLocaleString()} rows${q ? ` (${section.rows.length.toLocaleString()} in all)` : ""}`}</span>
          {rows.length > shown.length && (
            <Button variant="secondary" size="sm" onClick={() => setLimit((n) => n + PAGE)}>
              {`Show ${Math.min(PAGE, rows.length - shown.length)} more`}
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

/** `bare`: only the figures and tables, for a subject area report that stacks several (its heading and scrolling are the parent's) */
export function ClientReport({ id, title, useCase, bare }: { id: string; title: string; useCase: number | undefined; bare?: boolean }) {
  // Loaded again when a run ends or a case is decided
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}:${activity().report.waiting}`);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setError("");
    api<Data>(`/studio/reports/${id}${useCase ? `?useCase=${useCase}` : ""}`).then(
      (d) => current && setData(d),
      (e: Error) => current && setError(e.message),
    );
    return () => void (current = false);
  }, [id, useCase, stamp]);
  const report = data?.id === id ? data : null;
  const inner = (
    <>
      {bare ? (
        <h2 className="report__subhead">{title}</h2>
      ) : (
        <header className="view__head">
          <div className="view__title">
            <h1>
              <TileIcon icon={ChartColumnIcon} />
              {title}
            </h1>
            <p className="muted small">{report?.source ?? ""}</p>
          </div>
        </header>
      )}
      {error && <p role="alert" className="small">{error}</p>}
      {!report && !error && <ReportLoading label={`Loading ${title}…`} />}
      {report?.note && (
        <div className="view__note" role="note">
          <span className="small">{report.note}</span>
        </div>
      )}
      {report && report.sections.length > 0 && (
        <div className="report__stats">
          {report.stats.map((s) => (
            <Card key={s.label} className="report__stat">
              <CardContent className="report__stat-body">
                <span className="muted small">{s.label}</span>
                <span className="report__stat-value">{show(s.value, s.type)}</span>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      {report?.empty && <EmptyState icon={ChartColumnIcon} title="Nothing to report yet" text={report.empty} />}
      {report?.split && <SplitCard split={report.split} />}
      {report?.sections.map((s) => (
        <SectionCard key={`${id}:${s.id}`} report={id} section={s} useCase={useCase} />
      ))}
    </>
  );
  if (bare) return <section className="report__section" aria-label={title}>{inner}</section>;
  return (
    <ScrollArea className="view" fade>
      <div className="view__inner report">{inner}</div>
    </ScrollArea>
  );
}
