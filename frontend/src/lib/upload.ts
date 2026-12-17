/*
 * Uploading a whole dataset (the six CSV files, meta.json and agreements/*.md): what was chosen, what is still missing,
 * and the upload itself. Used by Configure and by the Upload file card, so both take the same files in the same way. The
 * service keeps it as a folder named import_<id>; nothing leaves this machine.
 */
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/backend";

type Requirements = { csv: string[]; metadata: string; documents: string; note: string };
export type Uploaded = { dataset: { id: number; name: string; rows: Record<string, number> }; agreements: number; originals: number; amendments: number; asOf: string };
export type FileGroup = "csv" | "agreements" | "folder";
const messageOf = (error: unknown) => (error instanceof Error ? error.message : "Upload failed");
const MIN_AGREEMENTS = 120;

async function sendFile(id: string, path: string, file: File) {
  const reply = await fetch(`/api/studio/upload/${id}/file?path=${encodeURIComponent(path)}`, {
    method: "PUT", credentials: "same-origin", headers: { "X-Requested-With": "shelfguard" }, body: file,
  });
  if (!reply.ok) {
    const body = await reply.json().catch(() => null) as { detail?: string } | null;
    throw new ApiError(reply.status, body?.detail ?? `Could not upload ${path}`);
  }
}

export function useDatasetUpload(onDone: (done: Uploaded) => void) {
  const [requirements, setRequirements] = useState<Requirements | null>(null);
  const [chosen, setChosen] = useState<Record<string, File>>({});
  const [error, setError] = useState("");
  const [progress, setProgress] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Requirements>("/studio/upload/requirements").then(setRequirements, (e) => setError(messageOf(e)));
  }, []);

  const collect = (files: FileList | null, group: FileGroup) => {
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
  const docs = Object.keys(chosen).filter((p) => p.startsWith("agreements/"));
  const originals = docs.filter((p) => /^agreements\/A\d{3}\.md$/.test(p)).length;
  const ready = !!requirements && csv.every((p) => chosen[p]) && !!chosen["meta.json"] && originals >= MIN_AGREEMENTS;

  const upload = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    let id = "";
    try {
      ({ id } = await api<{ id: string }>("/studio/upload", "POST"));
      const entries = Object.entries(chosen);
      for (const [index, [path, file]] of entries.entries()) {
        setProgress(`Uploading ${index + 1} of ${entries.length}: ${path}`);
        await sendFile(id, path, file);
      }
      setProgress("Checking the files…");
      const done = await api<Uploaded>(`/studio/upload/${id}/finish`, "POST");
      setChosen({});
      onDone(done);
    } catch (e) {
      setError(messageOf(e));
      if (id) await api(`/studio/upload/${id}`, "DELETE").catch(() => undefined);
    } finally {
      setProgress("");
      setBusy(false);
    }
  };

  return { csv, chosen, docs, originals, dataFiles: [...csv, "meta.json"].filter((p) => chosen[p]).length, ready, busy, progress, error, setError, collect, upload };
}

export type DatasetUpload = ReturnType<typeof useDatasetUpload>;
