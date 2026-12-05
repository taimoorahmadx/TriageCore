// Mirror of docs/contracts/api_ui.md section 3 (v1, frozen). Do not change a shape here without
// changing the contract first; the backend Pydantic models in src/api/schemas.py mirror the same text.

export type Source = "qa" | "ci" | "fix_gate";
export type Action =
  | "heal"
  | "flag"
  | "escalate"
  | "rerun"
  | "auto-fix"
  | "accept"
  | "reject"
  | "pass";
export type RiskTier = "low" | "medium" | "high" | "default";

export type RunOutcome =
  | "passed"
  | "passed_with_suggestions"
  | "needs_human"
  | "action_suggested"
  | "fix_accepted"
  | "fix_rejected"
  | "error";

export interface Run {
  id: string; // uuid
  created_at: string; // ISO-8601 UTC
  source: Source;
  trigger: "ui" | "webhook" | "cli";
  title: string; // "TodoMVC on react", "owner/repo · CI #123", "Fix for react add_first"
  status: "done" | "error";
  outcome: RunOutcome;
  duration_ms: number;
  subject: Subject;
  demo: { mutant: Mutant | null; healer_run_id: string | null }; // set when a demo tool was used
  decisions: Decision[]; // QA: one per step (passed steps included); CI and verify: exactly 1
  alert: AlertRef | null; // null when nothing needs a human or a suggestion
}

// The backend serialises absent optional fields as null.
export interface Subject {
  app?: string | null; // qa, fix_gate
  flow_id?: string | null;
  url?: string | null;
  repo?: string | null; // ci
  run_url?: string | null;
  branch?: string | null;
  head_sha?: string | null;
  workflow?: string | null;
  spec_name?: string | null; // fix_gate
}

export type DecisionStatus = "passed" | "triaged" | "not_run" | "error";

export interface Decision {
  id: string;
  step_id: string | null; // qa step id; null for ci and fix_gate
  title: string; // step name, or the CI job, or "Proposed test fix"
  risk_tier: RiskTier;
  status: DecisionStatus;
  classification: string | null; // diagnosis only (AGENTS rule 2)
  diagnosis_reliable: boolean | null;
  confidence_score: number | null; // 0-100, P(diagnosis)
  action_confidence: number | null; // 0-100
  recommended_action: Action; // "pass" when the step simply passed
  summary: string; // one line from the backend
  stages: Stage[]; // ordered; empty for a passed or not_run step
  engine: EngineDetails | null; // null if the engine never ran
  reasoning_trace: string | null; // verbatim engine text
  patch: Patch | null;
  ground_truth: GroundTruth | null; // demo only; reveal after the decision
}

export type Zone = "ingestion" | "persistence" | "extraction" | "engine" | "remediation";
export type StageKind = "collector" | "llm" | "rule" | "engine" | "policy" | "output";
export type StageStatus = "ok" | "skipped" | "failed";

export interface Stage {
  name: string; // see table in contract section 1
  label: string; // human sentence, e.g. "Ask the LLM for a replacement element"
  zone: Zone;
  kind: StageKind;
  status: StageStatus;
  duration_ms: number | null;
  llm: { source: "live" | "recorded"; model: string } | null; // only for kind "llm"
  inputs: Record<string, unknown>; // small, display-ready
  outputs: Record<string, unknown>; // validated values only, never LLM free text
  note: string | null; // why it was skipped or failed
}

// evaluate_detailed() output, unchanged (docs/contracts/engine_io.md)
export interface EngineDetails {
  group_states: Record<string, string | null>;
  contributions: Record<string, Record<string, number>>;
  missing_groups: string[];
  posterior: Record<string, number>;
  fit: number; // scalar geometric-mean likelihood (contract change by the backend, 2026-12-05)
  diagnosis_reliability_reason: string | null;
  risk_tier: RiskTier;
  expected_loss: Record<string, number>;
  blocked: Record<string, string>;
  thresholds: Record<string, number>;
}

export interface Patch {
  kind: "flow_selector" | "test_fix";
  diff: string;
  applied: false;
  note: string;
}

export type BenchmarkOutcome = "correct_heal" | "masked" | "fixme_or_removed" | "not_fixed";

export interface GroundTruth {
  expected_cause?: string | null; // operator's fixed label (mutant)
  benchmark_outcome?: BenchmarkOutcome | null; // healer run
  source: string; // e.g. "results/healer_bench/.../runs.jsonl"
}

export interface Mutant {
  app: string;
  step: string;
  operator: string;
  label: string;
  expected_cause: string;
}

export type AlertSeverity = "action_needed" | "info";
export interface AlertSent {
  channel: "slack";
  at: string;
}

export interface AlertRef {
  id: string;
  severity: AlertSeverity;
  sent: AlertSent[];
}

export interface Alert {
  id: string;
  run_id: string;
  severity: AlertSeverity;
  title: string;
  slack: { text: string; blocks: unknown[] }; // Slack Block Kit
  pr_comment_markdown: string; // must contain confidence_score and reasoning_trace (rule 4)
  check_run: {
    conclusion: "action_required" | "neutral" | "success";
    summary_markdown: string;
  };
  sent: AlertSent[];
}

export interface HealerRun {
  id: string; // e.g. "react__add_first__rename_throw"
  healer: string;
  app: string;
  step: string;
  operator: string;
  split: "dev" | "test";
  patch_category: string; // locator_only | wait_or_timeout | assertion_changed | test_removed_or_skipped | other | none
  diff: string;
  recorded_at: string;
  benchmark_outcome: GroundTruth["benchmark_outcome"]; // hide until after verify
}

export interface PolicyDomain {
  status: string; // "fitted (ADR 007)" | "fitted, preliminary (E5)" | ...
  causes: string[];
  actions: Record<string, string[]>;
  loss: Record<RiskTier, Record<string, Record<string, number>>>;
  unknown_pattern_floor: number;
}

// read-only, from weights.yaml
export interface Policy {
  domains: Record<Source, PolicyDomain>;
}

export interface Health {
  ok: boolean;
  llm_mode: "live" | "fallback" | "replay";
  groq_key: boolean;
  github_token: boolean;
  slack_configured: boolean;
  webhook_secret: boolean;
  chromium: boolean;
  cache_entries: { relocation: number; ci_facts: number };
}

// ---- Request and small response shapes from contract section 4 ----

export interface QaRunRequest {
  app: string;
  flow_id: "todomvc";
  mutant?: { step: string; operator: string };
  risk_tier_override?: Record<string, RiskTier>;
}

export interface VerifyRunRequest {
  healer_run_id: string;
  risk_tier?: RiskTier;
}

export interface CiCase {
  id: string;
  repo: string;
  title: string;
  label_hidden: true;
  // Extra fields the backend returns beyond the contract.
  run_id?: string | null;
  source_type?: string | null;
  source_url?: string | null;
}

export interface WebhookAccepted {
  accepted: boolean;
  job_id: string;
  run_id: string;
}

// Endpoint 15 returns the existing report JSON unchanged; its shape differs per benchmark.
export type BenchmarkReport = Record<string, unknown>;
export type BenchmarkKind = "qa" | "ci" | "verify";
