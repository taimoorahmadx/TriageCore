// Small, shared status elements. Every badge on every screen comes from here, so a word or a colour
// always means the same thing.
import {
  Bot,
  CircleCheck,
  CircleDashed,
  CircleSlash,
  CircleX,
  Cog,
  TriangleAlert,
  Wrench,
} from "lucide-react";

import type {
  Action,
  Decision,
  RiskTier,
  RunOutcome,
  Source,
  Stage,
  StageKind,
} from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { ACTION, OUTCOME, SOURCE, STAGE_KIND, TONE_CLASS, type Tone } from "@/lib/labels";
import { cn } from "@/lib/utils";

export function ToneBadge({
  tone,
  children,
  className,
  title,
}: {
  tone: Tone;
  children: React.ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <Badge variant="outline" className={cn("font-medium", TONE_CLASS[tone], className)} title={title}>
      {children}
    </Badge>
  );
}

export function OutcomeBadge({ outcome }: { outcome: RunOutcome }) {
  const o = OUTCOME[outcome];
  return <ToneBadge tone={o.tone}>{o.label}</ToneBadge>;
}

export function ActionBadge({ action, className }: { action: Action; className?: string }) {
  const a = ACTION[action];
  return (
    <ToneBadge tone={a.tone} className={cn("font-mono", className)}>
      {a.label}
    </ToneBadge>
  );
}

export function RiskBadge({ tier }: { tier: RiskTier }) {
  return (
    <Badge variant="outline" className="font-mono font-normal text-muted-foreground">
      risk: {tier}
    </Badge>
  );
}

export function SourceIcon({ source, className }: { source: Source; className?: string }) {
  const Icon = SOURCE[source].icon;
  return <Icon className={cn("size-4 text-muted-foreground", className)} aria-label={SOURCE[source].long} />;
}

export function LlmBadge({ llm }: { llm: NonNullable<Stage["llm"]> }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1 font-mono font-normal",
        llm.source === "live" ? TONE_CLASS.info : "text-muted-foreground",
      )}
      title={`Model: ${llm.model}`}
    >
      <Bot className="size-3" aria-hidden />
      LLM · {llm.source}
    </Badge>
  );
}

/** Icon for a decision in the step list: what happened to the step. */
export function DecisionIcon({ decision, className }: { decision: Decision; className?: string }) {
  const c = cn("size-4 shrink-0", className);
  switch (decision.status) {
    case "passed":
      return <CircleCheck className={cn(c, "text-success")} aria-label="passed" />;
    case "not_run":
      return <CircleDashed className={cn(c, "text-muted-foreground")} aria-label="not run" />;
    case "error":
      return <CircleX className={cn(c, "text-destructive")} aria-label="error" />;
    case "triaged":
      if (decision.recommended_action === "escalate") {
        return <TriangleAlert className={cn(c, "text-warning")} aria-label="escalated" />;
      }
      if (decision.recommended_action === "reject") {
        return <CircleX className={cn(c, "text-destructive")} aria-label="rejected" />;
      }
      if (decision.recommended_action === "accept") {
        return <CircleCheck className={cn(c, "text-success")} aria-label="accepted" />;
      }
      return <Wrench className={cn(c, "text-info")} aria-label="action suggested" />;
  }
}

export function StageStatusIcon({ status }: { status: Stage["status"] }) {
  if (status === "ok") return <CircleCheck className="size-3.5 text-success" aria-label="ok" />;
  if (status === "failed") return <CircleX className="size-3.5 text-destructive" aria-label="failed" />;
  return <CircleSlash className="size-3.5 text-muted-foreground" aria-label="skipped" />;
}

export function StageKindIcon({ kind }: { kind: StageKind }) {
  const Icon = STAGE_KIND[kind]?.icon ?? Cog;
  return <Icon className="size-3.5 text-muted-foreground" aria-label={STAGE_KIND[kind]?.label} />;
}
