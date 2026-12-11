/*
 * The properties of the selected step, on the right, one white surface with a line between parts: the header (which
 * step), its settings first (they differ by block type), then its name, what it does and whether it's on, where it
 * connects, what it hands on (folded), and Back / Next.
 */
import { useState, type ReactNode } from "react";
import { AlertIcon, ChevronLeftIcon, ChevronRightIcon, XIcon, CopyIcon, TrashIcon } from "@/lib/icons";
import type { IconData } from "@/lib/icons";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { IconButton } from "@/components/ui/icon-button";
import { NumberInput } from "@/components/ui/number-input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { TagInput } from "@/components/ui/tag-input";
import { TextArea } from "@/components/ui/text-area";
import { TextField } from "@/components/ui/text-field";
import { useScope } from "@/lib/intake";
import { ancestorsOf, canConnect, carriedBy, outputsOf, supplyOf } from "@/lib/ports";
import { defOf, isStep, kindLabel, needsOf, outputOf, runOrder, stageIndexOf, unsetOf, type ConfigValue, type FieldDef, type FlowEdge, type FlowNode } from "@/lib/flow";
import type { Flow } from "@/lib/useFlow";
import { Icon } from "./Icon";
import { allowedConditions, conditionLabel, conditionTone, conditions, type Condition } from "@/lib/conditions";
import { StepActivity, TestNotification, useStepDetail } from "./StepActivity";
import { KindTile } from "./StepNode";
import { INSIGHT_STEPS, KpiSuggestions, SemanticScope, WhatHappens } from "./InsightSections";
import { UploadFilePanel } from "./UploadFilePanel";

/** A side panel's header: the thing's icon on a tile, its name and a quiet line, then actions */
export function PanelHead({ icon, tile, title, subtitle, actions }: { icon: IconData; tile?: ReactNode; title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="phead">
{tile ?? (
              <span className="phead__tile" aria-hidden>
          <Icon icon={icon} size={18} />
        </span>
      )}
      <div className="phead__text">
        <h2 className="panel__title" title={title}>{title}</h2>
        {subtitle && <p className="muted small phead__sub">{subtitle}</p>}
      </div>
      {actions && <div className="toolbar__group toolbar__group--tight">{actions}</div>}
    </header>
  );
}

/** A titled section of a side panel: quiet uppercase heading, optional status on the right */
export function PanelSection({ title, aside, className, children }: { title?: string; aside?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section className={className ? `psec ${className}` : "psec"} aria-label={title}>
      {title && (
        <header className="psec__head">
          <h3 className="eyebrow">{title}</h3>
          {aside}
        </header>
      )}
      <div className="psec__body">{children}</div>
    </section>
  );
}

function Field({ field, value, missing, onChange }: { field: FieldDef; value: ConfigValue | undefined; missing: boolean; onChange: (v: ConfigValue) => void }) {
  const error = missing ? "Needed before this step can run." : undefined;
  switch (field.type) {
    case "select":
      return (
        <Select
          size="sm"
          label={field.label}
          options={field.options.map((o) => ({ value: o, label: o }))}
          value={typeof value === "string" ? value : null}
          onChange={(v) => onChange(v)}
          placeholder={field.placeholder}
          hint={field.hint}
          error={error}
        />
      );
    case "tags":
      return (
        <TagInput
          label={field.label}
          value={Array.isArray(value) ? value : []}
          onChange={(v) => onChange(v)}
          placeholder={field.placeholder}
          hint={field.hint}
          error={error}
        />
      );
    case "number":
      return (
        <NumberInput
          size="sm"
          label={field.label}
          unit={field.unit}
          min={field.min}
          max={field.max}
          step={field.step}
          value={typeof value === "number" ? value : null}
          onValueChange={(v) => onChange(v)}
          hint={field.hint}
        />
      );
    case "text":
      return (
        <TextField
          size="sm"
          label={field.label}
          value={typeof value === "string" ? value : ""}
          onChange={(e) => onChange(e.target.value)}
          placeholder={field.placeholder}
          hint={field.hint}
          error={error}
        />
      );
  }
}

/** One connection: the other step (click to go to it), a failure tag, and unlink */
function ConnectionRow({ edge, other, direction, carries, onGo, onRemove, onWhen, allowed }: { edge: FlowEdge; other: FlowNode | undefined; direction: "from" | "to"; /** The data this connection delivers */ carries: string; onGo: () => void; onRemove: () => void; /** Given for a connection leaving this step: changes when it fires */ onWhen?: (c: Condition) => void; /** The conditions this connection may use */ allowed?: Condition[] }) {
  const title = other?.title ?? "Unknown step";
  return (
    <li className="conn-row">
      <span className="conn-row__dir muted small">{direction === "from" ? "From" : "To"}</span>
      <Button
        variant="ghost"
        size="sm"
        className="conn-row__label"
        icon={other ? <Icon icon={defOf(other).icon} /> : undefined}
        onClick={onGo}
        aria-label={`Go to ${title}`}
      >
        {title}
      </Button>
      {onWhen ? (
        <Select
          size="sm"
          aria-label={`When “${title}” runs`}
          options={conditions.filter((c) => (allowed ?? []).includes(c.value) || c.value === edge.port).map((c) => ({ value: c.value, label: c.label, description: c.hint }))}
          value={edge.port}
          onChange={(c) => onWhen(c as Condition)}
        />
      ) : (
        edge.port !== "out" && <Badge tone={conditionTone(edge.port)}>{conditionLabel(edge.port)}</Badge>
      )}
      {carries && <span className="conn-row__type mono small muted" title="The data this connection hands over">{carries}</span>}
      <IconButton variant="ghost" size="sm" icon={XIcon} label={`Remove the connection ${direction} ${title}`} onClick={onRemove} />
    </li>
  );
}

const kindOfNodeIs = (node: FlowNode, kind: string) => defOf(node).kind === kind;

export function PropertiesPanel({ flow, node, onClose, onTest }: { flow: Flow; node: FlowNode; onClose: () => void; onTest?: () => void }) {
  const { graph } = flow;
  const [output, setOutput] = useState<"schema" | "example">("schema");
  const def = defOf(node);
  const needs = needsOf(node, graph);
  const unset = unsetOf(node);
  const stage = stageIndexOf(node);
  const stageNames = useScope().stages;
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const incoming = graph.edges.filter((e) => e.to === node.id);
  const outgoing = graph.edges.filter((e) => e.from === node.id);
  const candidates = graph.nodes.filter((n) => n.id !== node.id && !outgoing.some((e) => e.to === n.id));
  // Every step is listed; the ones whose data does not fit are greyed out, with the reason
  const verdicts = new Map(candidates.map((n) => [n.id, canConnect(graph, node.id, n.id)]));
  const carryText = (e: FlowEdge) => carriedBy(graph, e).map((p) => p.type).join(", ");
  const takes = supplyOf(graph, node);
  const gives = outputsOf(node);
  const out = outputOf(node);
  const stepId = node.type.startsWith("sg-") && node.type !== "sg-queue" ? node.type.slice(3) : null;
  const detail = useStepDetail(stepId);
  // "Run up to this step" runs the saved pipeline, one block per step: only the card that is the step, and is wired
  // into the flow from the trigger, can start it. A second copy or a loose card would run the other one's flow.
  const firstOfType = graph.nodes.find((n) => n.type === node.type);
  const fromTrigger = [...ancestorsOf(graph, node.id)].some((id) => graph.nodes.find((n) => n.id === id)?.type === "trigger");
  const cannotRun = firstOfType && firstOfType.id !== node.id
    ? `Another “${node.title}” card is already in the flow and runs instead of this copy. Run that one, or remove this copy.`
    : !fromTrigger
      ? "This step is not connected to the flow from the trigger, so it would never run. Connect it first."
      : "";
  const real = detail?.output ? JSON.stringify(detail.output, null, 2) : null;
  // Back and Next walk the steps in run order, the trigger and the exception path included
  const order = runOrder(graph);
  const at = order.findIndex((n) => n.id === node.id);
  const prev = at > 0 ? order[at - 1] : null;
  const next = at >= 0 && at < order.length - 1 ? order[at + 1] : null;
  // Where it is, by the step-counting rule: steps are numbered; the trigger and the failure path are named
  const steps = order.filter(isStep);
  const kindOfNode = defOf(node).kind;
  const position = kindOfNode === "trigger" ? "Trigger" : kindOfNode === "exception" ? "Failure path" : `Step ${steps.findIndex((n) => n.id === node.id) + 1} of ${steps.length}`;

  if (node.type === "upload") return <UploadFilePanel node={node} flow={flow} onClose={onClose} onTest={onTest} />;

  return (
    <div className="panel panel--props" aria-label={`Properties of ${node.title}`} role="region">
      <PanelHead
        icon={def.icon}
        tile={<KindTile type={node.type} />}
        title={node.title}
        subtitle={`${kindLabel[def.kind]}${stage != null ? ` · Stage ${stage + 1}, ${stageNames[stage]}` : ""}`}
        actions={
          <>
            <IconButton variant="ghost" size="sm" icon={CopyIcon} label="Duplicate step" onClick={() => flow.duplicate(node.id)} />
            <IconButton variant="ghost" size="sm" icon={TrashIcon} label="Delete step (Delete)" onClick={() => flow.remove(node.id)} />
            <IconButton variant="ghost" size="sm" icon={XIcon} label="Close (Esc)" onClick={onClose} />
          </>
        }
      />

      <ScrollArea className="panel__body" fade>
        {/* One line on why it won't run; the field that needs a value says so itself */}
        {needs.length > 0 && (
          <div className="props-notice-wrap">
            <p className="props-notice" role="status">
              <Icon icon={AlertIcon} size={14} className="props-notice__icon" />
              {unset.length ? "Runs skip this step until it's set up." : "Nothing leads here yet: connect a step to it, or it never runs."}
            </p>
          </div>
        )}

        {def.fields.length > 0 && (
          <PanelSection title="Settings" aside={unset.length > 0 && <Badge tone="warning">{`${unset.length} needed`}</Badge>}>
            {def.fields.map((f) => (
              <Field
                key={f.key}
                field={f}
                value={node.config[f.key]}
                missing={unset.some((u) => u.key === f.key)}
                onChange={(v) => flow.setConfig(node.id, f.key, v)}
              />
            ))}
          </PanelSection>
        )}

        {kindOfNodeIs(node, "trigger") && <TestNotification />}
        {stepId && <StepActivity stepId={stepId} detail={detail} blocked={cannotRun} />}
        {stepId && <WhatHappens stepId={stepId} />}
        {stepId === "semantic" && <SemanticScope />}
        {stepId && INSIGHT_STEPS.has(stepId) && <KpiSuggestions only={stepId === "approved" ? "approved" : undefined} />}

        <PanelSection title="About this step">
          <TextField size="sm" label="Display name" value={node.title} onChange={(e) => flow.update(node.id, { title: e.target.value })} />
          <TextArea label="What it does" value={node.description} onChange={(e) => flow.update(node.id, { description: e.target.value })} minRows={2} maxRows={5} />
          <Switch
            label="Step active"
            description={node.off ? "Skipped when the flow runs." : "Runs with the flow. Switch off to skip it."}
            checked={!node.off}
            onChange={(e) => flow.setOff(node.id, !e.target.checked)}
          />
        </PanelSection>

        <PanelSection title="Connections" aside={<span className="eyebrow__count small muted">{incoming.length + outgoing.length}</span>}>
          {(incoming.length > 0 || outgoing.length > 0) && (
            <ul className="conn-list">
              {incoming.map((e) => (
                <ConnectionRow key={e.id} edge={e} direction="from" carries={carryText(e)} other={byId.get(e.from)} onGo={() => flow.select(e.from)} onRemove={() => flow.disconnect(e.id)} />
              ))}
              {outgoing.map((e) => (
                <ConnectionRow key={e.id} edge={e} direction="to" carries={carryText(e)} other={byId.get(e.to)} onGo={() => flow.select(e.to)} onRemove={() => flow.disconnect(e.id)} onWhen={allowedConditions(node, byId.get(e.to)).length > 1 ? (c) => flow.setCondition(e.id, c) : undefined} allowed={allowedConditions(node, byId.get(e.to))} />
              ))}
            </ul>
          )}
          <Select
            size="sm"
            aria-label="Connect to another step"
            placeholder="Connect to…"
            options={candidates.map((n) => {
              const v = verdicts.get(n.id);
              return { value: n.id, label: n.title, description: v?.ok ? kindLabel[defOf(n).kind] : v?.reason, disabled: !v?.ok, icon: <Icon icon={defOf(n).icon} /> };
            })}
            value={null}
            onChange={(id) => flow.connect(node.id, id, def.kind === "check" && defOf(byId.get(id)!).kind === "exception" ? "fail" : "out")}
            disabled={!candidates.some((n) => verdicts.get(n.id)?.ok)}
            hint="Only steps that can use this step's data are enabled. Or drag from the dot on its right edge onto another step."
          />
        </PanelSection>

        {(takes.length > 0 || gives.length > 0) && (
          <PanelSection title="Data" aside={<span className="eyebrow__count small muted">{takes.length + gives.length}</span>}>
            <ul className="conn-list">
              {takes.map(({ input, from }) => (
                <li key={`in-${input.name}`} className="conn-row conn-row--data">
                  <span className="conn-row__dir muted small">Takes</span>
                  <span className="conn-row__label"><span className="mono small">{input.name}</span> <span className="mono small muted">{input.type}</span></span>
                  {from ? <Badge tone="success" title={`Comes from “${from.title}”`}>{from.title}</Badge> : <Badge tone="warning" title="No step before this one produces it. Fine if the step does not need it on this path.">Not supplied</Badge>}
                </li>
              ))}
              {gives.map((p) => (
                <li key={`out-${p.name}`} className="conn-row conn-row--data">
                  <span className="conn-row__dir muted small">Hands on</span>
                  <span className="conn-row__label" title={p.description}><span className="mono small">{p.name}</span> <span className="mono small muted">{p.type}</span></span>
                </li>
              ))}
            </ul>
          </PanelSection>
        )}

        {/* What it hands on: for whoever builds the next step, so it starts folded */}
        <section className="psec" aria-label="Output">
          <details className="psec__fold">
            <summary className="psec__summary">
              <Icon icon={ChevronRightIcon} size={14} className="psec__chev" />
              <h3 className="eyebrow">Output</h3>
              <span className="small muted psec__summary-note">What it hands to the next step</span>
            </summary>
            <div className="psec__body">
              <SegmentedControl
                aria-label="Output"
                kind="tabs"
                variant="underline"
                size="sm"
                value={output}
                onChange={setOutput}
                options={[
                  { value: "schema", label: "Schema" },
                  { value: "example", label: "Last output" },
                ]}
              />
              {output === "schema" ? (
                <CodeBlock code={out.schema} language="json" wrap maxHeight={320} />
              ) : real ? (
                <>
                  <p className="muted small">{`A preview from run ${detail!.run.id}: the counts are of everything, then the first 3 records. The next step gets them all.`}</p>
                  <CodeBlock code={real} language="json" wrap maxHeight={320} copyable />
                </>
              ) : (
                <p className="muted small">Run this step to see what it really hands on.</p>
              )}
            </div>
          </details>
        </section>
      </ScrollArea>

      <footer className="panel__nav">
        <Button
          variant="secondary"
          size="sm"
          icon={<Icon icon={ChevronLeftIcon} />}
          disabled={!prev}
          onClick={() => prev && flow.select(prev.id)}
          aria-label={prev ? `Back to ${prev.title}` : "Back"}
          title={prev?.title}
        >
          Back
        </Button>
        <span className="muted small panel__nav-pos">{position}</span>
        <Button
          variant="primary"
          size="sm"
          iconRight={<Icon icon={ChevronRightIcon} />}
          disabled={!next}
          onClick={() => next && flow.select(next.id)}
          aria-label={next ? `Next: ${next.title}` : "Next"}
          title={next?.title}
        >
          Next
        </Button>
      </footer>
    </div>
  );
}
