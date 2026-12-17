/*
 * Configure: the data this installation works on, as one page that follows the way the data goes.
 *   1 Datasets      bring data in: a folder on this machine, an upload, or made-up data from a seed
 *   2 Data quality  check one dataset and say whether it is fit for the use case (DataQuality.tsx)
 *   3 Data source   where a run puts it: raw, checked, clean and KPI tables, and how they link (DataSource.tsx)
 * The three boxes on top show the state of each and jump to it. The model, email and users are under Settings, in the
 * profile menu (SettingsView.tsx).
 */
import { useRef, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { NumberInput } from "@/components/ui/number-input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { api } from "@/lib/backend";
import { rupees } from "@/lib/format";
import { DatabaseIcon, PlusIcon, ShieldCheckIcon, UploadIcon, WorkflowIcon, type IconData } from "@/lib/icons";
import { useSession } from "@/lib/session";
import { useDatasetUpload } from "@/lib/upload";
import { refresh } from "@/lib/workspace";
import { TileIcon } from "./Dashboard";
import { DataQuality, FIT, type Quality } from "./DataQuality";
import { DataSourceView } from "./DataSource";
import { Icon } from "./Icon";
import { PageLoading } from "./Loading";
import { link, say, useSetup, type SetupDataset, type Tone } from "./Setup";
import { UploadPicks } from "./UploadPicks";

/** Datasets listed before "Show all" */
const FEW = 6;
const n = (v: number) => v.toLocaleString("en-IN");

/** Where a dataset came from, by the name the service gives its folder */
const sourceOf = (d: SetupDataset): { label: string; tone: "info" | "purple" | "neutral" } =>
  d.name.startsWith("import_") ? { label: "Uploaded", tone: "info" } : d.name.startsWith("seed_") ? { label: "Generated", tone: "purple" } : { label: "Local folder", tone: "neutral" };
/** An upload's folder has a 32-character id; the first few tell them apart */
const shortName = (name: string) => (name.startsWith("import_") ? `${name.slice(0, 15)}…` : name);

function Step({ number, title, text, action, id, children }: { number: number; title: string; text: string; action?: ReactNode; id: string; children: ReactNode }) {
  return (
    <section className="cfgs" id={id} aria-label={title} tabIndex={-1}>
      <header className="cfgs__head">
        <span className="cfgs__n" aria-hidden>{number}</span>
        <div className="cfgs__title">
          <h2>{title}</h2>
          <p className="muted small">{text}</p>
        </div>
        {action && <div className="cfgs__action">{action}</div>}
      </header>
      <div className="cfgs__body">{children}</div>
    </section>
  );
}

const PARTS = ["cfg-datasets", "cfg-quality", "cfg-source"];

/** Upload a dataset: what is needed, the files chosen so far, and the upload */
function UploadPanel({ onDone, onBusy }: { onDone: (id: number) => void; onBusy: (busy: boolean) => void }) {
  const up = useDatasetUpload((done) => onDone(done.dataset.id));
  const row = (name: string, state: string, ok: boolean) => (
    <li key={name} className="upload-required__row">
      <span className="mono small">{name}</span>
      <span className="small upload-required__status" data-ok={ok || undefined}>{state}</span>
    </li>
  );
  const start = () => {
    onBusy(true);
    void up.upload().finally(() => onBusy(false));
  };
  return (
    <div className="cfgs__add" role="region" aria-label="Upload a dataset">
      <div>
        <h3>Files needed</h3>
        <p className="muted small">The same layout as <code>data/out</code>, described in <code>data/SCHEMA.md</code>.</p>
        <ul className="details__list upload-required__list">
          {[...up.csv, "meta.json"].map((f) => row(f, up.chosen[f] ? "Selected" : "Needed", !!up.chosen[f]))}
          {row("agreements/*.md", `${up.originals} of 120 originals, ${up.docs.length - up.originals} amendments`, up.originals >= 120)}
        </ul>
      </div>
      <div>
        <h3>Choose them</h3>
        <UploadPicks up={up} />
        <p className="muted small">Choosing the folder is quickest. The answer key in <code>_key/</code> is ignored. The files are kept on this machine in <code>data/import_…</code>, then checked.</p>
        <Button size="sm" disabled={!up.ready || up.busy} loading={up.busy} onClick={start}>Upload and check</Button>
        {up.progress && <p className="small" role="status">{up.progress}</p>}
        {up.error && <p className="small runs__err" role="alert">{up.error}</p>}
      </div>
    </div>
  );
}

/** Made-up data from the project's generator. The same seed always gives the same files */
function SeedPanel({ taken, onDone, onBusy }: { taken: (name: string) => boolean; onDone: (id: number) => void; onBusy: (busy: boolean) => void }) {
  const [seed, setSeed] = useState<number | null>(101);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const name = `seed_${seed ?? ""}`;
  const exists = seed !== null && taken(name);
  const make = () => {
    if (seed === null) return;
    setBusy(true);
    onBusy(true);
    setError("");
    api<{ id: number; name: string }[]>("/datasets", "POST", { seed })
      .then((all) => {
        const made = all.find((d) => d.name === name);
        if (made) onDone(made.id);
      })
      .catch((e: unknown) => setError(say(e)))
      .finally(() => {
        setBusy(false);
        onBusy(false);
      });
  };
  return (
    <div className="cfgs__add" role="region" aria-label="Generate sample data">
      <div>
        <h3>Sample data from a seed</h3>
        <p className="muted small">Makes a complete made-up dataset: 600 deductions with planted cases, agreements, store visits and sales. The same seed always gives the same files, and no model is called.</p>
        <p className="muted small">Same as <code>make data SEED={seed ?? "n"} OUT=data/{name}</code>.</p>
      </div>
      <div className="cfgs__seed">
        <NumberInput size="sm" label="Seed" value={seed} onValueChange={setSeed} min={0} max={1000000} formatOptions={{ useGrouping: false }} disabled={busy} hint={exists ? undefined : "Any whole number"} error={exists ? `${name} is already in the list` : undefined} />
        <Button size="sm" disabled={busy || seed === null || exists} loading={busy} onClick={make}>{busy ? "Generating…" : "Generate and check"}</Button>
        {error && <p className="small runs__err" role="alert">{error}</p>}
      </div>
    </div>
  );
}

export function ConfigureView() {
  const role = useSession()?.role ?? "";
  const { data, status, error: loadError, load } = useSetup();
  const [picked, setPicked] = useState<number | null>(null);
  const [adding, setAdding] = useState<"upload" | "seed" | null>(null);
  /** An upload or a generation is under way: its panel stays open until it ends */
  const [addBusy, setAddBusy] = useState(false);
  const [all, setAll] = useState(false);
  const [error, setError] = useState("");
  const [checking, setChecking] = useState<number | null>(null);
  /** The check has answered; its steps are being shown one by one, and only then is it over */
  const [arrived, setArrived] = useState(false);
  const onShow = useRef<number | null>(null);
  const [checkError, setCheckError] = useState<{ id: number; text: string } | null>(null);
  const page = useRef<HTMLDivElement>(null);
  /** The part being read, marked in the boxes that stay on top */
  const [here, setHere] = useState<string>(PARTS[0]);
  const follow = () => {
    const nav = page.current?.querySelector(".cfg-jumps");
    if (!page.current || !nav) return;
    const line = nav.getBoundingClientRect().bottom + 80;
    const parts = PARTS.filter((id) => (page.current?.querySelector(`#${id}`)?.getBoundingClientRect().top ?? Infinity) <= line);
    setHere(parts[parts.length - 1] ?? PARTS[0]);
  };
  if (!data) return loadError ? <p className="small runs__err settings__error" role="alert">{loadError}</p> : <PageLoading label="Loading the data setup…" />;

  const isAdmin = role === "admin";
  const canCheck = isAdmin || role === "analyst";
  const active = data.datasets.find((d) => d.active) ?? null;
  const shown = data.datasets.find((d) => d.id === picked) ?? active ?? data.datasets[0] ?? null;
  const sorted = [...data.datasets].sort((a, b) => Number(b.active) - Number(a.active));
  onShow.current = shown?.id ?? null;
  const settle = () => {
    setChecking(null);
    setArrived(false);
  };
  const choose = (id: number) => {
    if (arrived && id !== checking) settle();
    setPicked(id);
  };
  // The one on show is always listed, also when the list is cut short
  const listed = all ? sorted : sorted.filter((d, i) => i < FEW || d.id === shown?.id);
  const warehouse = link(status?.warehouse);
  const graph = link(status?.neo4j);

  const jump = (id: string) => {
    const el = page.current?.querySelector<HTMLElement>(`#${id}`);
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
    el?.focus({ preventScroll: true });
  };
  const use = (id: number) => {
    setError("");
    void api("/studio/dataset", "PUT", { id }).then(load).then(refresh).catch((e: unknown) => setError(say(e)));
  };
  const check = (id: number) => {
    setChecking(id);
    setArrived(false);
    setCheckError(null);
    void api<Quality>(`/studio/datasets/${id}/quality`, "POST")
      .then(load)
      // Nobody is looking at its steps: there is nothing to show one by one
      .then(() => (onShow.current === id ? setArrived(true) : settle()))
      .catch((e: unknown) => {
        setCheckError({ id, text: say(e) });
        settle();
      });
  };
  const added = (id: number) => {
    setAdding(null);
    setPicked(id);
    void load().then(() => {
      check(id);
      jump("cfg-quality");
    });
  };

  const fitOf = (q: Quality | null): { tone: Tone; label: string } => (q ? FIT[q.verdict.status] : { tone: "neutral", label: "Not checked" });
  const choice = (d: SetupDataset) => ({ value: String(d.id), label: shortName(d.name), description: `${d.active ? "Active · " : ""}${fitOf(d.quality).label} · as of ${d.asOf}` });
  const box = (id: string, number: number, icon: IconData, title: string, tone: Tone, state: string, line: string) => (
    <button type="button" className="cfg-jump" aria-current={here === id ? "step" : undefined} onClick={() => jump(id)}>
      <span className="cfg-jump__top"><TileIcon icon={icon} active /><Badge tone={tone} dot>{state}</Badge></span>
      <span className="cfg-jump__title">{`${number}. ${title}`}</span>
      <span className="muted small">{line}</span>
    </button>
  );

  return (
    <ScrollArea className="view" onScroll={follow}>
      <div className="view__inner cfgp" ref={page}>
        <header className="view__head">
          <div className="view__title">
            <h1><TileIcon icon={DatabaseIcon} />Configure</h1>
            <p className="muted small">Bring data in, check it is fit for the use case, and see where a run puts it.</p>
          </div>
        </header>

        <nav className="cfg-jumps" aria-label="The way the data goes">
          {box("cfg-datasets", 1, DatabaseIcon, "Datasets", active ? "success" : "warning", active ? "Active" : "None active", active ? `${shortName(active.name)} is in use · ${data.datasets.length} available` : "Choose one to run on")}
          {box(
            "cfg-quality", 2, ShieldCheckIcon, "Data quality",
            checking !== null && checking === active?.id ? "neutral" : fitOf(active?.quality ?? null).tone,
            checking !== null && checking === active?.id ? "Checking…" : fitOf(active?.quality ?? null).label,
            checking !== null && checking === active?.id ? "The active dataset is being checked" : active?.quality ? `${active.quality.passed} of ${active.quality.checks.length} checks passed on the active dataset` : "The active dataset has not been checked",
          )}
          {box("cfg-source", 3, WorkflowIcon, "Data source", warehouse.tone, warehouse.label, "From the files to the reports")}
        </nav>

        <Step
          id="cfg-datasets"
          number={1}
          title="Datasets"
          text="Every run reads the active dataset. Pick a row to see its quality below."
          action={
            isAdmin && (
              <>
                <Button size="sm" variant="secondary" icon={<Icon icon={PlusIcon} />} disabled={addBusy} aria-expanded={adding === "seed"} onClick={() => setAdding(adding === "seed" ? null : "seed")}>Generate sample data</Button>
                <Button size="sm" icon={<Icon icon={UploadIcon} />} disabled={addBusy} aria-expanded={adding === "upload"} onClick={() => setAdding(adding === "upload" ? null : "upload")}>Upload dataset</Button>
              </>
            )
          }
        >
          {adding === "upload" && <UploadPanel onDone={added} onBusy={setAddBusy} />}
          {adding === "seed" && <SeedPanel taken={(name) => data.datasets.some((d) => d.name === name)} onDone={added} onBusy={setAddBusy} />}
          {error && <p className="small runs__err" role="alert">{error}</p>}
          {data.datasets.length === 0 ? (
            <p className="muted small">No dataset yet. {isAdmin ? "Upload one, or generate sample data." : "An admin can upload one or generate sample data."}</p>
          ) : (
            <div className="rtable cfg-sets">
              <table>
                <thead>
                  <tr>
                    <th>Dataset</th>
                    <th>Came from</th>
                    <th>As of</th>
                    <th data-num>Deductions</th>
                    <th data-num>Visits</th>
                    <th data-num>Agreement files</th>
                    <th data-num>Filing limit</th>
                    <th>Quality</th>
                    <th>Runs use</th>
                  </tr>
                </thead>
                <tbody>
                  {listed.map((d) => {
                    const source = sourceOf(d);
                    const fit = fitOf(d.quality);
                    return (
                      <tr key={d.id} data-picked={d.id === shown?.id || undefined}>
                        <td>
                          <button type="button" className="cfg-sets__pick" title={d.name} aria-pressed={d.id === shown?.id} onClick={() => choose(d.id)}>{shortName(d.name)}</button>
                        </td>
                        <td><Badge tone={source.tone}>{source.label}</Badge></td>
                        <td>{d.asOf}</td>
                        <td data-num>{n(d.rows.deductions ?? 0)}</td>
                        <td data-num>{n(d.rows.visits ?? 0)}</td>
                        <td data-num>{n(d.rows.agreements ?? 0)}</td>
                        <td data-num>{d.limit ? rupees(d.limit) : "-"}</td>
                        <td><Badge tone={checking === d.id ? "neutral" : fit.tone} dot>{checking === d.id ? "Checking…" : fit.label}</Badge></td>
                        <td>
                          {d.active ? (
                            <Badge tone="success" dot>Active</Badge>
                          ) : isAdmin ? (
                            <Button variant="secondary" size="sm" onClick={() => use(d.id)}>{d.quality?.verdict.status === "not_fit" ? "Use anyway" : "Use this data"}</Button>
                          ) : (
                            <span className="muted">-</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {sorted.length > FEW && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${sorted.length}`}</Button>}
        </Step>

        <Step id="cfg-quality" number={2} title="Data quality" text="Choose a dataset and check it before a run uses it. The row checks are the same ones a run makes.">
          {shown && (
            <DataQuality
              key={shown.id}
              choices={sorted.map(choice)}
              chosen={choice(shown)}
              onChoose={(id) => choose(Number(id))}
              plan={data.qualityPlan}
              quality={shown.quality}
              busy={checking === shown.id}
              ready={arrived}
              onSettled={settle}
              error={checkError?.id === shown.id ? checkError.text : ""}
              canRun={canCheck && checking === null}
              onRun={() => check(shown.id)}
              onUse={isAdmin && !shown.active ? () => use(shown.id) : undefined}
            />
          )}
        </Step>

        <Step
          id="cfg-source"
          number={3}
          title="Data source"
          text="How the data travels, from the files to the reports. Pick a step to see what it holds."
          action={
            <>
              <Badge tone={warehouse.tone} dot>{`Warehouse: ${warehouse.label}`}</Badge>
              <Badge tone={graph.tone} dot>{`Neo4j: ${graph.label}`}</Badge>
            </>
          }
        >
          {warehouse.tone === "danger" && <p className="muted small">{`Warehouse: ${warehouse.detail}`}</p>}
          {graph.tone === "danger" && <p className="muted small">{`Neo4j: ${graph.detail}`}</p>}
          <DataSourceView dataset={active} canvasDataset={status?.dataset && active && status.dataset !== active.name ? status.dataset : undefined} onQuality={() => jump("cfg-quality")} />
        </Step>
      </div>
    </ScrollArea>
  );
}
