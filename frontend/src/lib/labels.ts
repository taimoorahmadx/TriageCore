// One place for display names and tones, so every screen uses the same words for the same thing.
import {
  Bot,
  Download,
  FileOutput,
  FlaskConical,
  GitBranch,
  ListChecks,
  Scale,
  ShieldCheck,
  Sigma,
  type LucideIcon,
} from "lucide-react";

import type { Action, RunOutcome, Source, StageKind } from "@/api/types";

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

export const SOURCE: Record<Source, { label: string; long: string; icon: LucideIcon }> = {
  qa: { label: "QA", long: "QA flow", icon: FlaskConical },
  ci: { label: "CI", long: "CI run", icon: GitBranch },
  fix_gate: { label: "Verify", long: "Fix verification", icon: ShieldCheck },
};

export const OUTCOME: Record<RunOutcome, { label: string; tone: Tone }> = {
  passed: { label: "Passed", tone: "success" },
  passed_with_suggestions: { label: "Suggestion", tone: "info" },
  action_suggested: { label: "Action suggested", tone: "info" },
  needs_human: { label: "Needs human", tone: "warning" },
  fix_accepted: { label: "Fix accepted", tone: "success" },
  fix_rejected: { label: "Fix rejected", tone: "danger" },
  error: { label: "Error", tone: "danger" },
};

export const ACTION: Record<Action, { label: string; tone: Tone }> = {
  pass: { label: "pass", tone: "success" },
  heal: { label: "heal", tone: "info" },
  flag: { label: "flag", tone: "info" },
  rerun: { label: "rerun", tone: "info" },
  "auto-fix": { label: "auto-fix", tone: "info" },
  accept: { label: "accept", tone: "success" },
  reject: { label: "reject", tone: "danger" },
  escalate: { label: "escalate", tone: "warning" },
};

/** Badge classes per tone; colours come from the theme tokens in index.css. */
export const TONE_CLASS: Record<Tone, string> = {
  success: "border-success/30 bg-success/10 text-success",
  warning: "border-warning/30 bg-warning/10 text-warning",
  danger: "border-destructive/30 bg-destructive/10 text-destructive",
  info: "border-info/30 bg-info/10 text-info",
  neutral: "border-border bg-muted text-muted-foreground",
};

export const DOT_CLASS: Record<Tone, string> = {
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
  info: "bg-info",
  neutral: "bg-muted-foreground",
};

export const STAGE_KIND: Record<StageKind, { label: string; icon: LucideIcon }> = {
  collector: { label: "collector", icon: Download },
  llm: { label: "LLM", icon: Bot },
  rule: { label: "rule", icon: ListChecks },
  engine: { label: "engine", icon: Sigma },
  policy: { label: "policy", icon: Scale },
  output: { label: "output", icon: FileOutput },
};
