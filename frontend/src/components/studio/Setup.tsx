/* What Configure and Settings share: how this installation is set up, read from the service, and the pieces that show it. */
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { api } from "@/lib/backend";
import type { IconData } from "@/lib/icons";
import { insightsApi, type InsightStatus } from "@/lib/insights";
import { TileIcon } from "./Dashboard";
import type { Quality, QualityPlan } from "./DataQuality";

export type SetupDataset = { id: number; name: string; asOf: string; seed: number | null; rows: Record<string, number>; limit: number | null; active: boolean; quality: Quality | null };
export type Setup = {
  datasets: SetupDataset[];
  /** What a check covers, shown for a dataset nobody has checked yet */
  qualityPlan: QualityPlan;
  model: string;
  email: { mode: string; host: string; port: number; sender: string; allow: string[]; hasPassword: boolean };
  signIn: string;
  users: { name: string; email: string; role: string; active: boolean }[];
};
export type Tone = "success" | "warning" | "danger" | "neutral";

export const say = (e: unknown) => (e instanceof Error ? e.message : "The request failed");

/** Null until read. `load` reads it again and answers with it */
export function useSetup() {
  const [data, setData] = useState<Setup | null>(null);
  const [status, setStatus] = useState<InsightStatus | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(
    () =>
      Promise.all([api<Setup>("/studio/configure"), insightsApi.status().catch(() => null)]).then(
        ([d, s]) => {
          setData(d);
          setStatus(s);
          setError("");
        },
        (e: unknown) => setError(say(e)),
      ),
    [],
  );
  useEffect(() => void load(), [load]);
  return { data, status, error, load };
}

/** A connection's state in words, from the service's own status: `detail` says "Not configured…" when it is not set up */
export function link(s: unknown): { tone: Tone; label: string; detail: string } {
  const x = s as { connected?: boolean; detail?: string } | null | undefined;
  if (!x) return { tone: "neutral", label: "Unknown", detail: "Status could not be read." };
  const detail = x.detail ?? "";
  if (x.connected) return { tone: "success", label: "Connected", detail: detail || "Reachable now." };
  if (/^not configured/i.test(detail)) return { tone: "neutral", label: "Not configured", detail: "Optional: the app runs without it. Set it up to use it." };
  return { tone: "danger", label: "Unreachable", detail: detail || "Could not connect. Check the address and the credentials in .env." };
}

/** Rows of label and value, for one thing's settings */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="cfg-facts">
      {rows.map(([k, v]) => (
        <div key={k} className="cfg-facts__row">
          <dt className="muted small">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Panel({ icon, title, text, action, children }: { icon: IconData; title: string; text?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Card>
      <CardHeader icon={<TileIcon icon={icon} active />} title={title} description={text} titleAs="h3" action={action} />
      <CardContent className="cfg__card">{children}</CardContent>
    </Card>
  );
}
