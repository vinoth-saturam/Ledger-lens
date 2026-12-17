/*
 * The AI recommendations of one Subject Area (the recommend_actions_agent block): what its report says in a sentence or
 * two, what to improve for a better return, each with its effect on the business and the figures it rests on, and apart from them general good practice. Advice only: nothing here
 * changes a finding, an amount or a filing. Read again whenever a run ends. Shown only while the block is on the canvas.
 */
import { useEffect, useState, useSyncExternalStore } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { activity, onActivity } from "@/lib/backend";
import { SparklesIcon } from "@/lib/icons";
import { insightsApi, type Advice, type AreaAdvice } from "@/lib/insights";
import { useSession } from "@/lib/session";
import { useUseCase } from "@/lib/spec";
import { businessAreas } from "@/data/taxonomy";
import { ApprovedKpis, KpiSkeleton } from "./ApprovedKpis";
import { Icon } from "./Icon";

const tones = { high: "danger", medium: "warning", low: "neutral" } as const;
const levels = { high: "High priority", medium: "Medium priority", low: "Low priority" } as const;
const goals = {
  recover_money: "Recover money",
  earn_more: "Earn more from what works",
  cut_spend: "Cut fees that do not pay",
  fix_execution: "Fix store execution",
  strengthen_proof: "Strengthen the proof",
} as const;
const say = (e: unknown) => (e instanceof Error ? e.message : "The request failed");

function Item({ item }: { item: Advice }) {
  return (
    <li>
      <Card>
        <CardContent className="advice__body">
          <span className="advice__head">
            <span className="advice__action">{item.action}</span>
            {item.kind === "data" && <Badge tone={tones[item.priority]}>{levels[item.priority]}</Badge>}
          </span>
          {item.why && <p className="muted small">{item.why}</p>}
          {item.impact && (
            <p className="advice__impact small">
              <strong>{item.goal ? goals[item.goal] : "Business effect"}</strong>
              <span>{item.impact}</span>
            </p>
          )}
          {item.evidence.length > 0 && (
            <details className="advice__facts small">
              <summary>{`Based on ${item.evidence.length} ${item.evidence.length === 1 ? "figure" : "figures"}`}</summary>
              <ul>
                {item.evidence.map((f) => (
                  <li key={f.id}>
                    {f.text} <span className="muted mono">{f.table}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </CardContent>
      </Card>
    </li>
  );
}

function Group({ title, text, items }: { title: string; text: string; items: Advice[] }) {
  if (!items.length) return null;
  return (
    <div className="advice__group">
      <h3 className="advice__title">{title}</h3>
      <p className="muted small">{text}</p>
      <ul className="advice__list">
        {items.map((item) => (
          <Item key={item.action} item={item} />
        ))}
      </ul>
    </div>
  );
}

export function AiRecommendations({ areaKey, name }: { areaKey: string; name: string }) {
  const [areas, setAreas] = useState<AreaAdvice[] | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [attempt, setAttempt] = useState(0);
  const role = useSession()?.role ?? "";
  const { spec } = useUseCase();
  const useCase = spec?.id;
  const onCanvas = !!spec?.graph?.nodes.some((n) => n.type === "sg-recommend" && !n.off);
  const stamp = useSyncExternalStore(onActivity, () => `${activity().latest?.id}:${activity().latest?.state}`);
  const running = /queued|running/i.test(activity().latest?.state ?? "");
  useEffect(() => {
    if (!onCanvas) return;
    let current = true;
    setError("");
    insightsApi.recommendations().then(
      (r) => current && setAreas(r.areas),
      (e: unknown) => current && setError(say(e)),
    );
    return () => { current = false; };
  }, [useCase, stamp, attempt, onCanvas]);

  if (!onCanvas) return null;
  const mine = areas?.find((a) => a.areaKey === areaKey);
  const items = mine?.items ?? [];
  const ask = () => {
    setMessage("");
    insightsApi.recommend().then(
      () => setMessage("Started. The flow runs up to the recommendations as a dry run; they appear here when it ends."),
      (e: unknown) => setMessage(say(e)),
    );
  };
  return (
    <section className="report__section" aria-label={`AI recommendations for ${name}`}>
      <div className="advice__bar">
        <h2 className="report__subhead">
          <Icon icon={SparklesIcon} size={16} />
          AI recommendations
          {mine && items.length > 0 && <Badge tone={mine.source === "agent" ? "info" : "neutral"}>{mine.source === "agent" ? "Written by AI" : "From rules, no AI"}</Badge>}
        </h2>
        {(role === "admin" || role === "analyst") && (
          <Button size="sm" variant="secondary" onClick={ask} disabled={running}>{running ? "Run in progress…" : "Get new recommendations"}</Button>
        )}
      </div>
      {message && <p className="muted small" role="status">{message}</p>}
      {error ? (
        <div role="alert" className="kpi-loading__error">
          <span>Could not load the recommendations: {error}</span>
          <Button size="sm" variant="secondary" onClick={() => setAttempt((n) => n + 1)}>Retry</Button>
        </div>
      ) : areas === null ? (
        <KpiSkeleton />
      ) : !items.length ? (
        <p className="muted small">The latest run gave no recommendations. Check that the AI recommendations block is connected, then run the flow.</p>
      ) : (
        <>
          {mine?.reading && <p className="advice__reading">{mine.reading}</p>}
          <Group title="What to improve for a better return" text="From this report's figures and the blocks connected to the card. Open “Based on” to check them before you act." items={items.filter((i) => i.kind === "data")} />
          {mine?.note && <p className="muted small">{mine.note}</p>}
          <Group title="General good practice" text="Advice for this kind of work. It does not come from your data." items={items.filter((i) => i.kind === "general")} />
          <p className="muted small">{`Advice only: it changes no finding, amount or filing.${mine?.runId ? ` From run ${mine.runId}.` : ""}`}</p>
        </>
      )}
    </section>
  );
}

/** What the canvas adds to a Subject Area's overview: its approved KPIs, then the AI recommendations */
export function AreaInsights({ area, subject }: { area: string; subject: string }) {
  const name = businessAreas.find((a) => a.id === area)?.subjectAreas.find((s) => s.id === subject)?.name ?? "this Subject Area";
  return (
    <>
      <ApprovedKpis areaKey={`${area}/${subject}`} name={name} />
      <AiRecommendations areaKey={`${area}/${subject}`} name={name} />
    </>
  );
}
