import { Check, Copy, Eye, EyeOff, X } from "lucide-react";
import { useState } from "react";

import type { Decision, Source } from "@/api/types";
import { PatchDiff } from "@/components/patch-diff";
import { ActionBadge, RiskBadge } from "@/components/status";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EnginePanel } from "@/pages/run/engine-panel";
import { PipelineView } from "@/pages/run/pipeline-view";
import { cn } from "@/lib/utils";

function Stat({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("min-w-0", className)}>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1">{children}</dd>
    </div>
  );
}

function Score({ value }: { value: number | null }) {
  if (value === null) return <span className="text-lg text-muted-foreground">–</span>;
  return <span className="font-mono text-lg font-semibold tabular-nums">{value}</span>;
}

/**
 * Ground truth stays hidden until the user asks (contract principle 5). For QA and CI the label is a
 * cause, so it is compared with the diagnosis by name; a fix_gate label is a benchmark outcome, which
 * is shown as is.
 */
function GroundTruth({ decision, source }: { decision: Decision; source: Source }) {
  const [shown, setShown] = useState(false);
  const gt = decision.ground_truth;
  if (!gt) return null;

  if (!shown) {
    return (
      <Button variant="outline" size="sm" onClick={() => setShown(true)}>
        <Eye />
        Reveal ground truth
      </Button>
    );
  }

  const comparable = source !== "fix_gate" && gt.expected_cause && decision.classification;
  const match = comparable && gt.expected_cause === decision.classification;

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border px-3 py-1.5 text-sm">
      {source === "fix_gate" && gt.benchmark_outcome ? (
        <span>
          Benchmark outcome <span className="font-mono font-medium">{gt.benchmark_outcome}</span>
        </span>
      ) : (
        <span>
          Expected cause <span className="font-mono font-medium">{gt.expected_cause ?? "–"}</span>
        </span>
      )}
      {comparable && (
        <span className={cn("flex items-center gap-1 text-xs", match ? "text-success" : "text-destructive")}>
          {match ? <Check className="size-3.5" /> : <X className="size-3.5" />}
          {match ? "matches the diagnosis" : "differs from the diagnosis"}
        </span>
      )}
      <span className="w-full truncate font-mono text-xs text-muted-foreground" title={gt.source}>
        {gt.source}
      </span>
      <Button variant="ghost" size="icon" className="size-6" onClick={() => setShown(false)} aria-label="Hide ground truth">
        <EyeOff />
      </Button>
    </div>
  );
}

function Trace({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="relative">
      <Button
        variant="outline"
        size="sm"
        className="absolute top-2 right-2"
        onClick={() => {
          void navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
      >
        {copied ? <Check /> : <Copy />}
        {copied ? "Copied" : "Copy"}
      </Button>
      <pre className="max-h-[32rem] overflow-auto rounded-lg border bg-muted/40 p-3 pr-24 font-mono text-xs leading-relaxed whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}

export function DecisionPanel({
  decision,
  source,
  animate,
}: {
  decision: Decision;
  source: Source;
  animate: boolean;
}) {
  const triaged = decision.stages.length > 0;
  const tabs = [
    { id: "pipeline", label: "Pipeline", show: triaged },
    { id: "engine", label: "Engine", show: !!decision.engine },
    { id: "patch", label: "Patch", show: !!decision.patch },
    { id: "trace", label: "Reasoning trace", show: !!decision.reasoning_trace },
  ].filter((t) => t.show);

  return (
    <div className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="truncate text-lg font-semibold">{decision.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            {decision.step_id && <span className="font-mono text-xs text-muted-foreground">{decision.step_id}</span>}
            <RiskBadge tier={decision.risk_tier} />
            <span className="font-mono text-xs text-muted-foreground">{decision.status}</span>
          </div>
        </div>
        <GroundTruth key={decision.id} decision={decision} source={source} />
      </div>

      <div className="rounded-lg border p-4">
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Stat label="Recommended action">
            <ActionBadge action={decision.recommended_action} className="h-7 px-2.5 text-sm" />
          </Stat>
          <Stat label="Diagnosis">
            {decision.classification ? (
              <span className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-sm font-medium">{decision.classification}</span>
                {decision.diagnosis_reliable === false && (
                  <span className="text-xs text-warning" title={decision.engine?.diagnosis_reliability_reason ?? undefined}>
                    unreliable
                  </span>
                )}
              </span>
            ) : (
              <span className="text-muted-foreground">–</span>
            )}
          </Stat>
          <Stat label="Confidence in diagnosis">
            <Score value={decision.confidence_score} />
          </Stat>
          <Stat label="Confidence in action">
            <Score value={decision.action_confidence} />
          </Stat>
        </dl>
        <p className="mt-3 border-t pt-3 text-sm">{decision.summary}</p>
      </div>

      {decision.patch && (
        <Alert>
          <AlertDescription className="text-sm">
            <span className="font-medium text-foreground">Not applied.</span> {decision.patch.note}
          </AlertDescription>
        </Alert>
      )}

      {tabs.length > 0 && (
        <Tabs defaultValue={tabs[0].id} key={decision.id}>
          <TabsList>
            {tabs.map((t) => (
              <TabsTrigger key={t.id} value={t.id}>
                {t.label}
              </TabsTrigger>
            ))}
          </TabsList>
          <TabsContent value="pipeline" className="mt-3">
            <PipelineView stages={decision.stages} animate={animate} />
          </TabsContent>
          <TabsContent value="engine" className="mt-3">
            <EnginePanel decision={decision} />
          </TabsContent>
          {decision.patch && (
            <TabsContent value="patch" className="mt-3">
              <PatchDiff diff={decision.patch.diff} />
            </TabsContent>
          )}
          {decision.reasoning_trace && (
            <TabsContent value="trace" className="mt-3">
              <Trace text={decision.reasoning_trace} />
            </TabsContent>
          )}
        </Tabs>
      )}
    </div>
  );
}
