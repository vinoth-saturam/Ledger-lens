/*
 * Two sections of a step's properties panel:
 *  - "What happens here": what the step does, what it takes (and from which step), what it hands on, what it reads and writes
 *  - "KPI suggestions" (semantic / proposals / approved steps): the KPIs the agent proposes, each opening to show its
 *    logic (definition, SQL, lineage) with Approve / Reject; plus "Suggest KPIs" and the Business / Subject Area creator.
 * Approving is a decision about a metric, never about a filing: only approved KPIs are computed, in the next run.
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { CodeBlock } from "@/components/ui/code-block";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { ApiError, activity, onActivity } from "@/lib/backend";
import { allSubjectAreas, areaOf, businessAreas } from "@/data/taxonomy";
import { insightsApi, type AreaCoverage, type Why, type AreaTree, type InsightStatus, type Kpi, type KpiDetail, type StepExplanation } from "@/lib/insights";
import { useUseCase } from "@/lib/spec";
import { Icon } from "./Icon";
import { PlusIcon } from "@/lib/icons";
import { GraphLineage } from "./GraphLineage";
import { KpiSkeleton } from "./ApprovedKpis";
import { PanelSection } from "./PropertiesPanel";

const tone: Record<Kpi["status"], BadgeTone> = { proposed: "info", approved: "success", rejected: "neutral" };
const say = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

/** Why each block of this canvas is used for its Business Area / Subject Area: one answer for the whole canvas */
function useWhy(): { why: Why | null; error: string } {
  const useCase = useUseCase().spec?.id;
  const [why, setWhy] = useState<Why | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    setError("");
    insightsApi.why(useCase ?? undefined).then((r) => live && setWhy(r), (e) => live && setError(say(e)));
    return () => void (live = false);
  }, [useCase]);
  return { why, error };
}

/** Every block of the canvas with the reason it is used here */
export function WhyEachBlock() {
  const { why, error } = useWhy();
  return (
    <details open>
      <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>Why we use each block{why?.scope.length ? ` · ${why.scope.join(", ")}` : ""}</summary>
      {error && <p className="muted small">{error}</p>}
      {!why && !error && <p className="muted small">Reading the blocks…</p>}
      <ol style={{ margin: "6px 0 0", paddingLeft: 18 }}>
        {why?.steps.map((s) => (
          <li key={s.step} className="small" style={{ marginBottom: 6 }}>
            <strong>{s.title}</strong>
            <span className="muted" style={{ display: "block" }}>{s.why}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** What this step does and what data it hands on */
export function WhatHappens({ stepId }: { stepId: string }) {
  const [info, setInfo] = useState<StepExplanation | null>(null);
  const [error, setError] = useState("");
  const useCase = useUseCase().spec?.id;
  const { why } = useWhy();
  const reason = why?.steps.find((x) => x.step === stepId)?.why;
  useEffect(() => {
    let live = true;
    setInfo(null);
    setError("");
    insightsApi
      .explain(stepId, useCase ?? undefined)
      .then((r) => live && setInfo(r))
      .catch((e) => live && setError(say(e)));
    return () => {
      live = false;
    };
  }, [stepId, useCase]);
  return (
    <PanelSection title="What happens here" aside={info?.usesModel ? <Badge tone="purple">Uses a model</Badge> : undefined}>
      {error && <p className="muted small">{error}</p>}
      {!info && !error && <p className="muted small">Reading the block…</p>}
      {info && (
        <>
          <p className="small">{info.narration || info.what}</p>
          {reason && (
            <p className="small">
              <strong>Why it is used here:</strong> {reason}
            </p>
          )}
          {info.inputs.length > 0 && (
            <>
              <p className="eyebrow">Takes</p>
              <ul className="conn-list">
                {info.inputs.map((p) => (
                  <li key={p.name} className="conn-row conn-row--plain">
                    <span className="conn-row__label" title={p.description}><span className="mono small">{p.name}</span> <span className="mono small muted">{p.type}</span></span>
                    {p.fromTitle ? <Badge tone="success">{p.fromTitle}</Badge> : <Badge>settings</Badge>}
                  </li>
                ))}
              </ul>
            </>
          )}
          {info.outputs.length > 0 && (
            <>
              <p className="eyebrow">Output data</p>
              <ul className="conn-list">
                {info.outputs.map((p) => (
                  <li key={p.name} className="conn-row conn-row--plain">
                    <span className="conn-row__label" title={p.description}><span className="mono small">{p.name}</span> <span className="mono small muted">{p.type}</span></span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {info.writes.length > 0 && <p className="muted small">Writes: {info.writes.join(", ")}</p>}
          {info.reads.length > 0 && <p className="muted small">Reads: {info.reads.join(", ")}</p>}
          {info.useWhen.length > 0 && <p className="muted small">Use when: {info.useWhen.join(" · ")}</p>}
        </>
      )}
    </PanelSection>
  );
}

function KpiCard({ kpi, onChanged }: { kpi: Kpi; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<KpiDetail | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (open && !detail) insightsApi.kpi(kpi.id).then(setDetail).catch((e) => setError(say(e)));
  }, [open, detail, kpi.id]);
  const decide = (action: "approve" | "reject" | "reopen") => {
    setBusy(true);
    setError("");
    insightsApi
      .decide(kpi.id, action, note)
      .then(() => {
        setDetail(null);
        onChanged();
      })
      .catch((e) => setError(say(e)))
      .finally(() => setBusy(false));
  };
  return (
    <li className="kpi-box" style={{ border: "1px dashed var(--border, #cbd5e1)", borderRadius: 8, padding: 10, marginBottom: 8, listStyle: "none" }}>
      <button type="button" className="kpi-box__head" onClick={() => setOpen(!open)} aria-expanded={open} style={{ all: "unset", cursor: "pointer", display: "flex", gap: 8, width: "100%", alignItems: "center" }}>
        <span style={{ flex: 1 }}>
          <strong className="small">{kpi.name}</strong>
          <span className="muted small" style={{ display: "block" }}>{kpi.subjectArea || kpi.businessArea}{kpi.unit ? ` · ${kpi.unit}` : ""}</span>
        </span>
        <Badge tone={tone[kpi.status]}>{kpi.status}</Badge>
      </button>
      {open && (
        <div style={{ marginTop: 8 }}>
          <p className="small">{kpi.definition}</p>
          {kpi.rationale && <p className="muted small">Why: {kpi.rationale}</p>}
          {kpi.value !== null && <p className="small">Value on the current data: <strong>{kpi.value}</strong>{kpi.unit && kpi.unit !== "count" ? ` ${kpi.unit}` : ""}</p>}
          <p className="eyebrow">Logic</p>
          <CodeBlock code={kpi.sql} language="sql" wrap maxHeight={200} />
          {detail && detail.lineage.length > 0 && (
            <>
              <p className="eyebrow">Connections</p>
              <ul className="conn-list">
                {detail.lineage.map((l) => (
                  <li key={l.table} className="conn-row conn-row--plain">
                    <span className="conn-row__label"><span className="mono small">{l.table}</span>{l.meaning && <span className="muted small"> · {l.meaning}</span>}</span>
                  </li>
                ))}
              </ul>
              <p className="muted small">Path: {detail.steps.join(" → ")} → this KPI. {detail.when}.</p>
            </>
          )}
          {kpi.status === "proposed" && (
            <>
              <TextField size="sm" label="Note (required to reject)" value={note} onChange={(e) => setNote(e.target.value)} />
              <div className="toolbar__group" style={{ marginTop: 6 }}>
                <Button size="sm" disabled={busy} onClick={() => decide("approve")}>Approve</Button>
                <Button size="sm" variant="ghost" disabled={busy || note.trim().length < 3} onClick={() => decide("reject")}>Reject</Button>
              </div>
            </>
          )}
          {kpi.status !== "proposed" && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide("reopen")}>Reopen</Button>
          )}
          {error && <p className="muted small" role="alert">{error}</p>}
        </div>
      )}
    </li>
  );
}

/** The "+" after the last Subject Area in the library: adds a Subject Area under a Business Area (or a new one) */
export function AddSubjectArea({ areaKey, onDone }: { areaKey: string; onDone: (area: string, subject: string, copyFrom: string) => void | Promise<void> }) {
  const NEW = "__new__";
  const [open, setOpen] = useState(false);
  const [areas, setAreas] = useState<AreaTree>([]);
  const [area, setArea] = useState(areaKey);
  const [newArea, setNewArea] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const [copy, setCopy] = useState("");
  const [created, setCreated] = useState<{ area: string; subject: string; copy: string } | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) insightsApi.areas().then((r) => setAreas(r.areas), () => setAreas([]));
  }, [open]);
  const close = () => {
    setOpen(false);
    setMessage("");
  };
  const go = async () => {
    setBusy(true);
    setMessage("");
    try {
      let done = created;
      if (!done) {
        let key = area;
        if (area === NEW) {
          const madeArea = await insightsApi.newArea(newArea.trim(), "");
          key = madeArea.key;
          setArea(key);
          setAreas((current) => [...current, { key, name: newArea.trim(), user: false, subjects: [] }]);
        }
        if (!key) throw new ApiError(0, "Pick a Business Area");
        const [sourceArea, sourceSubject] = copy.split(":");
        const source = areas.find((b) => b.key === sourceArea)?.subjects.find((s) => s.key === sourceSubject);
        const fallback = businessAreas.find((b) => b.id === sourceArea)?.subjectAreas.find((s) => s.id === sourceSubject);
        const tables = source?.tables ?? fallback?.goldTables.filter((t) => /^(clean|kpi)\./.test(t)) ?? [];
        const made = await insightsApi.newSubject(key, name.trim(), "", problem.trim(), tables, copy);
        done = { area: key, subject: made.key, copy };
        setCreated(done);
      }
      await onDone(done.area, done.subject, done.copy);
      setName("");
      setProblem("");
      setNewArea("");
      setCopy("");
      setArea(done.area);
      setCreated(null);
      close();
    } catch (e) {
      setMessage(say(e));
    } finally {
      setBusy(false);
    }
  };
  const ready = !!created || (name.trim().length >= 3 && problem.trim().length >= 10 && (area !== NEW || newArea.trim().length >= 3));
  return (
    <div className="subject-add" style={{ marginTop: 4 }}>
      {!open ? (
        <Button variant="ghost" size="sm" icon={<Icon icon={PlusIcon} />} onClick={() => setOpen(true)} aria-expanded={false}>
          Add a Subject Area
        </Button>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && !busy) void go();
          }}
          style={{ display: "flex", flexDirection: "column", gap: 10, padding: 12, border: "1px solid var(--border, #e2e8f0)", borderRadius: 10 }}
        >
          <Select
            size="sm"
            label="Business Area"
            value={area}
            onChange={setArea}
            disabled={!!created}
            options={[...areas.map((a) => ({ value: a.key, label: a.name })), { value: NEW, label: "New Business Area…" }]}
          />
          {area === NEW && <TextField size="sm" label="New Business Area name" value={newArea} onChange={(e) => setNewArea(e.target.value)} disabled={!!created} />}
          <TextField size="sm" label="Subject Area name" value={name} onChange={(e) => setName(e.target.value)} disabled={!!created} />
          <TextArea label="Problem it should help solve" value={problem} onChange={(e) => setProblem(e.target.value)} minRows={3} maxRows={6} hint="One or two sentences: the KPI suggestions follow it." disabled={!!created} />
          <Select
            size="sm"
            label="Start from another Subject Area (optional)"
            value={copy}
            onChange={setCopy}
            disabled={!!created}
            options={[
              { value: "", label: "New subject starter canvas" },
              ...businessAreas.flatMap((b) => b.subjectAreas.map((s) => ({ value: `${b.id}:${s.id}`, label: `${b.name} / ${s.name}` }))),
            ]}
          />
          <p className="muted small">Copying starts a separate canvas with the same blocks, settings, and connections. Attach your own files in an Upload file block.</p>
          {message && <p className="small" role="alert">{message}</p>}
          <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
            <Button type="button" size="sm" variant="ghost" onClick={close}>Cancel</Button>
            <Button type="submit" size="sm" disabled={!ready || busy}>{created ? "Open created area" : "Create and open canvas"}</Button>
          </div>
        </form>
      )}
    </div>
  );
}

/** The "Build the semantic layer" step: the Business Area and Subject Area(s) it serves, and what it found for each */
export function SemanticScope() {
  const spec = useUseCase().spec;
  const [coverage, setCoverage] = useState<AreaCoverage[]>([]);
  const [source, setSource] = useState("");
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => {
    insightsApi.semantic().then(
      (r) => {
        setCoverage(r.model?.coverage ?? []);
        setSource(r.source ?? "");
      },
      () => setCoverage([]),
    );
  }, [stamp]);
  const area = areaOf(spec?.area);
  const picked = (spec?.subjects ?? []).map((id) => allSubjectAreas.find((a) => a.id === id)?.name).filter(Boolean);
  // Only this canvas's Business Area and Subject Area(s): what an earlier build said about other areas is not shown
  const mine = coverage.filter((c) => (!area || c.business_area === area.name) && (!picked.length || picked.includes(c.subject_area)));
  return (
    <PanelSection title="Serves" aside={source && <span className="muted small">{source === "model" ? "model-defined" : "rules"}</span>}>
      <p className="small">
        <strong>{area?.name ?? "Every Business Area"}</strong>
        {picked.length > 0 && <> · {picked.join(", ")}</>}
      </p>
      <p className="muted small">The semantic layer is built for this Business Area / Subject Area, and “Propose KPIs” only suggests KPIs for them. Change the Subject Area on the canvas and the next run follows it.</p>
      <WhyEachBlock />
      {mine.length === 0 && <p className="muted small">Not built for this Subject Area yet: run the flow.</p>}
      {mine.map((c) => (
        <div key={`${c.business_area}/${c.subject_area}`} style={{ marginBottom: 6 }}>
          <p className="small" style={{ fontWeight: 600, margin: 0 }}>{c.business_area} / {c.subject_area}</p>
          <p className="muted small" style={{ margin: 0 }}>{c.entities.length} table{c.entities.length === 1 ? "" : "s"}: {c.entities.join(", ") || "none"}</p>
          {c.missing_tables.length > 0 && <p className="small" style={{ margin: 0 }}>Missing: {c.missing_tables.join(", ")}</p>}
          {c.gaps.map((g) => <p key={g} className="muted small" style={{ margin: 0 }}>Gap: {g}</p>)}
        </div>
      ))}
    </PanelSection>
  );
}

/** The KPI boxes for the semantic layer's suggestions */
/** What the KPI step shows: "Propose KPIs" lists every suggestion to review; "Compute approved KPIs" lists only the approved ones */
export function KpiSuggestions({ only }: { only?: "approved" }) {
  const [kpis, setKpis] = useState<Kpi[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [status, setStatus] = useState<InsightStatus | null>(null);
  const [message, setMessage] = useState("");
  const request = useRef(0);
  const useCase = useUseCase().spec?.id;
  const load = useCallback(() => {
    const current = ++request.current;
    setKpis(null);
    setLoadError("");
    insightsApi.kpis().then((r) => { if (request.current === current) setKpis(r.kpis); }, (e) => { if (request.current === current) setLoadError(say(e)); });
    insightsApi.status().then((r) => { if (request.current === current) setStatus(r); }, () => { if (request.current === current) setStatus(null); });
  }, []);
  // Read again whenever a run ends, so the list is what the service holds now, not what it held when this opened
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  useEffect(() => { load(); return () => { request.current++; }; }, [load, stamp, useCase]);
  // The canvas's own Business Area and Subject Area(s) (and the ones added to that Business Area by hand)
  const spec = useUseCase().spec;
  const inScope = (k: Kpi) => {
    if (!spec?.area) return true;
    const [area, subject] = k.areaKey.split("/");
    const builtin = allSubjectAreas.some((a) => a.id === subject);
    return area === spec.area && (!spec.subjects.length || spec.subjects.includes(subject) || !builtin);
  };
  const scoped = (kpis ?? []).filter(inScope);
  const shownKpis = only === "approved" ? scoped.filter((k) => k.status === "approved") : scoped;
  const groups = [...new Set(shownKpis.map((k) => k.subjectArea || k.businessArea))].map((name) => ({ name, items: shownKpis.filter((k) => (k.subjectArea || k.businessArea) === name) }));
  const suggest = () => {
    setMessage("");
    insightsApi.suggest(useCase ?? undefined).then(() => setMessage("Started: the pipeline runs up to the proposals, then refresh."), (e) => setMessage(say(e)));
  };
  const counts = { proposed: scoped.filter((k) => k.status === "proposed").length, approved: scoped.filter((k) => k.status === "approved").length };
  if (only === "approved")
    return (
      <PanelSection title="Approved KPIs" aside={<span className="muted small">{loadError ? "Unavailable" : kpis === null ? "Loading…" : `${counts.approved} approved`}</span>}>
        <p className="muted small">The only KPIs this step computes. Review and approve the rest in “Propose KPIs”.</p>
        {loadError ? <div><p className="small runs__err" role="alert">Could not load KPIs: {loadError}</p><Button size="sm" variant="secondary" onClick={load}>Retry</Button></div> : kpis === null ? <KpiSkeleton count={1} className="kpi-suggestion-loading" /> : shownKpis.length === 0 && <p className="small">Nothing approved yet.</p>}
        {groups.map((g) => (
          <details key={g.name} open style={{ marginBottom: 6 }}>
            <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>
              {g.name} <span className="muted">({g.items.length})</span>
            </summary>
            <ul style={{ padding: 0, margin: "6px 0 0" }}>
              {g.items.map((k) => <KpiCard key={k.id} kpi={k} onChanged={load} />)}
            </ul>
          </details>
        ))}
      </PanelSection>
    );
  return (
    <PanelSection title="KPI suggestions" aside={<span className="muted small">{loadError ? "Unavailable" : kpis === null ? "Loading…" : `${counts.proposed} to review · ${counts.approved} approved`}</span>}>
      {status && (
        <p className="muted small">
          Warehouse {status.warehouse.connected ? "connected" : "not connected"} · Neo4j {status.neo4j.connected ? "connected" : "not connected"}
          {status.semantic ? ` · semantic layer: ${status.semantic.entities} tables, ${status.semantic.measures} measures (${status.semantic.source})` : " · no semantic layer yet"}
        </p>
      )}
      <p className="muted small">
        Suggested for this canvas: {[areaOf(spec?.area)?.name, ...(spec?.subjects ?? []).map((id) => allSubjectAreas.find((a) => a.id === id)?.name)].filter(Boolean).join(" / ") || "every area"}. Only approved KPIs are computed, in the next run. Approving never changes a finding, an amount or a filing.
      </p>
      {loadError ? <p className="small runs__err" role="alert">Could not load KPI suggestions: {loadError}</p> : kpis === null ? <KpiSkeleton count={1} className="kpi-suggestion-loading" /> : kpis.length === 0 && <p className="small">No suggestions yet. Run the flow, or press Suggest KPIs.</p>}
      <GraphLineage />
      {groups.map((g) => (
        <details key={g.name} open style={{ marginBottom: 6 }}>
          <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>
            {g.name} <span className="muted">({g.items.length})</span>
          </summary>
          <ul style={{ padding: 0, margin: "6px 0 0" }}>
            {g.items.map((k) => <KpiCard key={k.id} kpi={k} onChanged={load} />)}
          </ul>
        </details>
      ))}
      <div className="toolbar__group" style={{ margin: "8px 0" }}>
        <Button size="sm" variant="ghost" onClick={suggest}>Suggest KPIs</Button>
        <Button size="sm" variant="ghost" onClick={load}>Refresh</Button>
      </div>
      {message && <p className="muted small" role="status">{message}</p>}
    </PanelSection>
  );
}

export const INSIGHT_STEPS = new Set(["proposals", "approved"]);
