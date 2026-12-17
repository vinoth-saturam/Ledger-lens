/* The three ways to choose a dataset's files: the data files, the agreement files, or the whole folder at once. */
import type { DatasetUpload, FileGroup } from "@/lib/upload";

function Pick({ label, button, count, accept, folder, up, group }: { label: string; button: string; count: string; accept?: string; folder?: boolean; up: DatasetUpload; group: FileGroup }) {
  return (
    <label className="upload-pick">
      <span className="upload-pick__label">{label}</span>
      <span className="upload-pick__button">{button}</span>
      <span className="upload-pick__count">{count}</span>
      <input type="file" multiple accept={accept} disabled={up.busy} ref={folder ? (el) => el?.setAttribute("webkitdirectory", "") : undefined} onChange={(e) => { up.collect(e.target.files, group); e.target.value = ""; }} />
    </label>
  );
}

export function UploadPicks({ up }: { up: DatasetUpload }) {
  return (
    <>
      <Pick up={up} group="csv" label="CSV files and meta.json" button="Choose data files" count={`${up.dataFiles} of ${up.csv.length + 1} selected`} accept=".csv,.json" />
      <Pick up={up} group="agreements" label="Agreement and amendment files" button="Choose agreement files" count={`${up.docs.length} selected`} accept=".md" />
      <Pick up={up} group="folder" label="Complete dataset folder" button="Choose folder" count="Replaces the current selection" folder />
    </>
  );
}
