/* Import the other team's complete Statement 3 dataset for this Studio's test runs. */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/backend";
import type { FlowNode } from "@/lib/flow";
import { ancestorsOf } from "@/lib/ports";
import type { Flow } from "@/lib/useFlow";
import { PanelHead, PanelSection } from "./PropertiesPanel";
import { UploadIcon } from "@/lib/icons";

type Requirements = { csv: string[]; metadata: string; documents: string; note: string };
type Done = { dataset: { id: number; name: string; rows: Record<string, number> }; agreements: number; originals: number; amendments: number; asOf: string };
const messageOf = (error: unknown) => error instanceof Error ? error.message : "Upload failed";

async function sendFile(id: string, path: string, file: File) {
  const reply = await fetch(`/api/studio/upload/${id}/file?path=${encodeURIComponent(path)}`, {
    method: "PUT", credentials: "same-origin", headers: { "X-Requested-With": "shelfguard" }, body: file,
  });
  if (!reply.ok) {
    const body = await reply.json().catch(() => null) as { detail?: string } | null;
    throw new ApiError(reply.status, body?.detail ?? `Could not upload ${path}`);
  }
}

export function UploadFilePanel({ node, flow, onClose, onTest }: { node: FlowNode; flow: Flow; onClose: () => void; onTest?: () => void }) {
  const [requirements, setRequirements] = useState<Requirements | null>(null);
  const [chosen, setChosen] = useState<Record<string, File>>({});
  const [error, setError] = useState("");
  const [progress, setProgress] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Done | null>(null);
  useEffect(() => {
    api<Requirements>("/studio/upload/requirements").then(setRequirements, (e) => setError(messageOf(e)));
  }, []);
  const datasetId = typeof node.config.datasetId === "number" ? node.config.datasetId : null;
  useEffect(() => {
    if (!datasetId) return;
    api<Done>(`/studio/upload/datasets/${datasetId}`).then(setDone, (e) => setError(messageOf(e)));
  }, [datasetId]);
  const load = flow.graph.nodes.find((n) => n.type === "sg-load" && !n.off);
  const connected = !node.off && !!load && ancestorsOf(flow.graph, load.id).has(node.id) && [...ancestorsOf(flow.graph, node.id)].some((id) => flow.graph.nodes.find((n) => n.id === id && n.type === "trigger" && !n.off));

  const collect = (files: FileList | null, group: "csv" | "agreements" | "folder") => {
    if (!files) return;
    const next = group === "folder" ? {} as Record<string, File> : { ...chosen };
    if (group === "csv") for (const path of [...(requirements?.csv ?? []), "meta.json"]) delete next[path];
    if (group === "agreements") for (const path of Object.keys(next)) if (path.startsWith("agreements/")) delete next[path];
    for (const file of Array.from(files)) {
      const relative = file.webkitRelativePath || file.name;
      const name = file.name;
      if (requirements?.csv.includes(name) || name === "meta.json") next[name] = file;
      else if (/^A\d{3}(?:_amend_[1-9]\d*)?\.md$/.test(name) && (relative.includes("agreements/") || !file.webkitRelativePath)) next[`agreements/${name}`] = file;
    }
    setChosen(next);
    setError("");
  };

  const csv = requirements?.csv ?? [];
  const dataFileCount = [...csv, "meta.json"].filter((path) => chosen[path]).length;
  const docs = Object.keys(chosen).filter((p) => p.startsWith("agreements/"));
  const originalCount = docs.filter((p) => /^agreements\/A\d{3}\.md$/.test(p)).length;
  const ready = !!requirements && csv.every((p) => chosen[p]) && !!chosen["meta.json"] && originalCount >= 120;
  const upload = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    setDone(null);
    let id = "";
    try {
      ({ id } = await api<{ id: string }>("/studio/upload", "POST"));
      const entries = Object.entries(chosen);
      for (const [index, [path, file]] of entries.entries()) {
        setProgress(`Uploading ${index + 1} of ${entries.length}: ${path}`);
        await sendFile(id, path, file);
      }
      setProgress("Checking files and attaching the dataset…");
      const result = await api<Done>(`/studio/upload/${id}/finish`, "POST");
      flow.setConfig(node.id, "datasetId", result.dataset.id);
      setDone(result);
      setChosen({});
      setProgress("");
    } catch (e) {
      setError(messageOf(e));
      setProgress("");
      if (id) await api(`/studio/upload/${id}`, "DELETE").catch(() => undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel panel--props" role="region" aria-label="Upload file">
      <PanelHead icon={UploadIcon} title="Upload file" subtitle="Attach another team’s dataset to this canvas" actions={<Button size="sm" variant="ghost" onClick={onClose}>Close</Button>} />
      <div className="panel__body" style={{ overflowY: "auto" }}>
        <PanelSection title="Required files">
          <p className="small">“Load the data” reads these six CSV files. The agreement steps also read the agreement and amendment Markdown files. Include <code>meta.json</code> so the run has its date and filing limit.</p>
          <ul className="details__list upload-required__list">
            {csv.map((name) => <li key={name} className="upload-required__row"><span className="mono small">{name}</span><span className="muted small upload-required__status">{chosen[name] ? "Selected" : done ? `Attached · ${(done.dataset.rows[name.replace(".csv", "")] ?? 0).toLocaleString()} rows` : "Needed"}</span></li>)}
            <li className="upload-required__row"><span className="mono small">meta.json</span><span className="muted small upload-required__status">{chosen["meta.json"] ? "Selected" : done ? "Attached" : "Needed"}</span></li>
            <li className="upload-required__row upload-required__row--agreements"><span className="mono small">agreements/*.md</span><span className="muted small upload-required__status">{docs.length ? originalCount : done?.originals ?? 0} of 120 originals · {docs.length ? docs.length - originalCount : done?.amendments ?? 0} amendments</span></li>
          </ul>
          {docs.length > 0 && <p className="muted small">Selected: {docs.slice(0, 8).map((p) => p.split("/").at(-1)).join(", ")}{docs.length > 8 ? `, and ${docs.length - 8} more` : ""}</p>}
        </PanelSection>
        <PanelSection title="Choose files">
          <label className="upload-pick">
            <span className="upload-pick__label">CSV files and meta.json</span>
            <span className="upload-pick__button">Choose data files</span>
            <span className="upload-pick__count">{dataFileCount} of {csv.length + 1} selected</span>
            <input type="file" multiple accept=".csv,.json" disabled={busy} onChange={(e) => { collect(e.target.files, "csv"); e.target.value = ""; }} />
          </label>
          <label className="upload-pick">
            <span className="upload-pick__label">Agreement and amendment files</span>
            <span className="upload-pick__button">Choose agreement files</span>
            <span className="upload-pick__count">{docs.length} selected</span>
            <input type="file" multiple accept=".md" disabled={busy} onChange={(e) => { collect(e.target.files, "agreements"); e.target.value = ""; }} />
          </label>
          <label className="upload-pick">
            <span className="upload-pick__label">Complete dataset folder</span>
            <span className="upload-pick__button">Choose folder</span>
            <span className="upload-pick__count">Replaces the current selection</span>
            <input type="file" multiple disabled={busy} ref={(el) => el?.setAttribute("webkitdirectory", "")} onChange={(e) => { collect(e.target.files, "folder"); e.target.value = ""; }} />
          </label>
          <p className="muted small">The answer key in <code>_key/</code> is ignored. Choose all original and amendment files from <code>agreements/</code>.</p>
          <Button className="upload-pick__submit" size="sm" disabled={!ready || busy} loading={busy} onClick={() => void upload()}>{busy ? "Uploading…" : "Upload and attach to this block"}</Button>
          {progress && <p className="small" role="status">{progress}</p>}
          {error && <p className="small runs__err" role="alert">{error}</p>}
          {done && <p className="small" role="status">Attached {done.dataset.name}, as of {done.asOf}. {done.agreements} agreement files and {Object.entries(done.dataset.rows).filter(([name]) => name !== "agreements").map(([name, rows]) => `${name}: ${rows.toLocaleString()} rows`).join(" · ")}.</p>}
          <p className="muted small">{connected ? "Trigger → Upload file → Load the data: this canvas will read the attached files. Remove that path and Load the data uses the default local dataset." : "Connect Trigger → Upload file → Load the data to use these files. Without that path, Load the data uses the default local dataset."}</p>
          {done && onTest && <Button size="sm" variant="secondary" disabled={!connected} onClick={onTest}>Test flow with these files</Button>}
        </PanelSection>
      </div>
    </div>
  );
}
