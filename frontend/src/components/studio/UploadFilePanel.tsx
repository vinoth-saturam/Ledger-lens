/* Import the other team's complete Statement 3 dataset for this Studio's test runs. */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/backend";
import type { FlowNode } from "@/lib/flow";
import { ancestorsOf } from "@/lib/ports";
import type { Flow } from "@/lib/useFlow";
import { useDatasetUpload, type Uploaded } from "@/lib/upload";
import { PanelHead, PanelSection } from "./PropertiesPanel";
import { UploadPicks } from "./UploadPicks";
import { UploadIcon } from "@/lib/icons";

export function UploadFilePanel({ node, flow, onClose, onTest }: { node: FlowNode; flow: Flow; onClose: () => void; onTest?: () => void }) {
  const [done, setDone] = useState<Uploaded | null>(null);
  const up = useDatasetUpload((result) => {
    flow.setConfig(node.id, "datasetId", result.dataset.id);
    setDone(result);
  });
  const { csv, chosen, docs, originals: originalCount, ready, busy, progress, error, setError } = up;
  const datasetId = typeof node.config.datasetId === "number" ? node.config.datasetId : null;
  useEffect(() => {
    if (!datasetId) return;
    api<Uploaded>(`/studio/upload/datasets/${datasetId}`).then(setDone, (e: unknown) => setError(e instanceof Error ? e.message : "The dataset could not be read"));
  }, [datasetId, setError]);
  const load = flow.graph.nodes.find((n) => n.type === "sg-load" && !n.off);
  const connected = !node.off && !!load && ancestorsOf(flow.graph, load.id).has(node.id) && [...ancestorsOf(flow.graph, node.id)].some((id) => flow.graph.nodes.find((n) => n.id === id && n.type === "trigger" && !n.off));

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
          <UploadPicks up={up} />
          <p className="muted small">The answer key in <code>_key/</code> is ignored. Choose all original and amendment files from <code>agreements/</code>.</p>
          <Button className="upload-pick__submit" size="sm" disabled={!ready || busy} loading={busy} onClick={() => { setDone(null); void up.upload(); }}>{busy ? "Uploading…" : "Upload and attach to this block"}</Button>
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
