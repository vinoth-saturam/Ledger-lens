/*
 * What one run found: its totals, every deduction with its finding and route, the evidence behind each (open a
 * citation to read the row or agreement itself), and the run's log.
 */
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { CodeBlock } from "@/components/ui/code-block";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { TextField } from "@/components/ui/text-field";
import { api, type ServerRun, type ServerSlotRun } from "@/lib/backend";
import { rupees, words } from "@/lib/format";
import { ChevronDownIcon, ChevronRightIcon, ListChecksIcon } from "@/lib/icons";
import { TileIcon } from "./Dashboard";
import { TableSkeleton } from "./Loading";
import { Icon } from "./Icon";

type Finding = {
  id: number;
  deduction_id: string;
  retailer_id: string;
  month: string;
  amount_deducted: number;
  reference_text: string;
  agreement_ids: string[];
  finding: string;
  reason: string;
  disputable_amount: number;
  route: "auto_filed" | "analyst" | "none";
  exception: string;
  decided_by: string;
  calculation: string;
  evidence: { source: string; id: string; quote: string | null }[];
};

type Run = {
  id: number;
  dataset_id: number;
  mode: string;
  status: string;
  errors: string[];
  log: string;
  summary: { deductions?: number; by_route?: { key: string; count: number; disputable: number }[] };
};

const PAGE = 25;
const routes = [
  { value: "", label: "All" },
  { value: "auto_filed", label: "Filed automatically" },
  { value: "analyst", label: "Analyst" },
  { value: "none", label: "Nothing to dispute" },
];

export type RunOption = { value: string; label: string };

export function runOptions(test: ServerRun[], sandbox: ServerSlotRun[], live: ServerSlotRun[]): RunOption[] {
  return [
    ...test.map((r) => ({ id: r.runId, label: `Test run #${r.n}` })),
    ...sandbox.map((r) => ({ id: Number(r.id), label: "Sandbox run" })),
    ...live.map((r) => ({ id: Number(r.id), label: "Live run" })),
  ]
    .sort((a, b) => b.id - a.id)
    .map((r) => ({ value: String(r.id), label: `${r.label} (run ${r.id})` }));
}

function Row({ f, dataset }: { f: Finding; dataset: number }) {
  const [open, setOpen] = useState(false);
  const [cited, setCited] = useState<{ key: string; text: string } | null>(null);
  const read = (source: string, id: string) => {
    const key = `${source}:${id}`;
    if (cited?.key === key) return setCited(null);
    api<{ text?: string; row?: Record<string, string> }>(`/datasets/${dataset}/evidence?source=${source}&id=${encodeURIComponent(id)}`).then(
      (r) => setCited({ key, text: r.text ?? JSON.stringify(r.row, null, 2) }),
      (e: unknown) => setCited({ key, text: e instanceof Error ? e.message : String(e) }),
    );
  };
  return (
    <li className="results__item">
      <button type="button" className="runs__head" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon icon={open ? ChevronDownIcon : ChevronRightIcon} />
        <span className="mono small">{f.deduction_id}</span>
        <span className="muted small">{`${f.retailer_id} · ${f.month}`}</span>
        <span className="runs__grow" />
        <span className="small">{`${words(f.finding)}${f.reason ? ` · ${words(f.reason)}` : ""}`}</span>
        <Badge tone={f.route === "auto_filed" ? "success" : f.route === "analyst" ? "warning" : "neutral"}>
          {f.route === "auto_filed" ? "Filed" : f.route === "analyst" ? "Analyst" : "No dispute"}
        </Badge>
        <span className="small mono results__amount">{rupees(f.disputable_amount)}</span>
      </button>
      {open && (
        <div className="results__more">
          <dl className="report__facts">
            <dt className="muted small">Deducted</dt>
            <dd>{rupees(f.amount_deducted)}</dd>
            <dt className="muted small">Reference</dt>
            <dd>{f.reference_text || "–"}</dd>
            <dt className="muted small">Agreements</dt>
            <dd>{f.agreement_ids.join(", ") || "None matched"}</dd>
            {f.exception && (
              <>
                <dt className="muted small">Held because</dt>
                <dd>{words(f.exception)}</dd>
              </>
            )}
            {f.calculation && (
              <>
                <dt className="muted small">Calculation</dt>
                <dd>{f.calculation}</dd>
              </>
            )}
            <dt className="muted small">Decided by</dt>
            <dd>{f.decided_by}</dd>
          </dl>
          <p className="muted small">{`Evidence (${f.evidence.length}). Open one to read it.`}</p>
          <ul className="results__cites">
            {f.evidence.map((e, i) => (
              <li key={`${e.source}-${e.id}-${i}`}>
                <Button variant="secondary" size="sm" aria-expanded={cited?.key === `${e.source}:${e.id}`} onClick={() => read(e.source, e.id)}>
                  {`${e.source} ${e.id}`}
                </Button>
                {e.quote && <span className="muted small">{` “${e.quote}”`}</span>}
              </li>
            ))}
          </ul>
          {cited && <CodeBlock code={cited.text} wrap maxHeight={240} />}
        </div>
      )}
    </li>
  );
}

export function RunResults({ options }: { options: RunOption[] }) {
  const [picked, setPicked] = useState<string | null>(null);
  // The newest run is shown until another is picked
  const id = picked && options.some((o) => o.value === picked) ? picked : (options[0]?.value ?? null);
  const [run, setRun] = useState<Run | null>(null);
  const [route, setRoute] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [found, setFound] = useState<{ key: string; total: number; items: Finding[] }>({ key: "", total: 0, items: [] });

  const state = options.length ? id : null;
  const shownRun = run?.id === Number(state) ? run : null;
  const queryKey = `${shownRun?.id ?? ""}:${route}:${search}:${page}`;
  useEffect(() => {
    if (!state) return setRun(null);
    let stop = false;
    let timer: number | undefined;
    const load = () =>
      api<Run>(`/runs/${state}`).then((r) => {
        if (stop) return;
        setRun(r);
        if (r.status === "queued" || r.status === "running") timer = window.setTimeout(load, 1500);
      });
    void load();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [state]);

  useEffect(() => {
    if (!shownRun) return setFound({ key: "", total: 0, items: [] });
    let stop = false;
    const query = new URLSearchParams({ route, q: search, limit: String(PAGE), offset: String(page * PAGE) });
    api<{ total: number; items: Finding[] }>(`/runs/${shownRun.id}/findings?${query}`).then((r) => !stop && setFound({ key: queryKey, ...r }));
    return () => {
      stop = true;
    };
  }, [shownRun, route, search, page, queryKey]);

  if (!options.length) return null;
  const visible = shownRun && found.key === queryKey ? found : { total: 0, items: [] as Finding[] };
  const pages = Math.max(1, Math.ceil(visible.total / PAGE));
  return (
    <Card className="report__trend">
      <CardHeader icon={<TileIcon icon={ListChecksIcon} active />} title="Results" description="Every deduction one run checked, with what it found and the evidence." titleAs="h2" />
      <CardContent className="report__trend-body">
        <div className="results__bar">
          <Select size="sm" aria-label="Run" options={options} value={id} onChange={(v) => { setPicked(v); setPage(0); }} />
          <SegmentedControl aria-label="Route" size="sm" value={route} onChange={(v) => { setRoute(v); setPage(0); }} options={routes} />
          <TextField size="sm" aria-label="Search by deduction or retailer id" placeholder="Deduction or retailer id" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0); }} />
        </div>
        {shownRun && (
          <p className="small">
            {shownRun.status === "ok"
              ? `${shownRun.summary.deductions ?? 0} deductions checked. ${(shownRun.summary.by_route ?? []).map((g) => `${g.count} ${g.key === "auto_filed" ? "filed automatically" : g.key === "analyst" ? "for the analyst" : "with nothing to dispute"}`).join(", ")}.`
              : shownRun.status === "failed"
                ? `The run failed: ${shownRun.errors.join("; ")}`
                : "The run is still going."}
            {shownRun.status === "ok" && shownRun.mode !== "live" ? " A dry run: nothing was filed." : ""}
          </p>
        )}
        {(!shownRun || found.key !== queryKey) && <TableSkeleton rows={4} />}
        {visible.items.length > 0 && (
          <ul className="results">
            {visible.items.map((f) => (
              <Row key={f.id} f={f} dataset={shownRun!.dataset_id} />
            ))}
          </ul>
        )}
        {visible.total > PAGE && (
          <div className="results__bar">
            <Button variant="secondary" size="sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</Button>
            <span className="muted small">{`Page ${page + 1} of ${pages} · ${visible.total} deductions`}</span>
            <Button variant="secondary" size="sm" disabled={page >= pages - 1} onClick={() => setPage((p) => p + 1)}>Next</Button>
          </div>
        )}
        {shownRun?.log && (
          <details className="psec__fold">
            <summary className="psec__summary">
              <Icon icon={ChevronRightIcon} size={14} className="psec__chev" />
              <span className="small">Run log</span>
            </summary>
            <div className="psec__body">
              <CodeBlock code={shownRun.log} wrap maxHeight={320} copyable />
            </div>
          </details>
        )}
      </CardContent>
    </Card>
  );
}
