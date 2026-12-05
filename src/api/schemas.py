"""Canonical API schemas mirroring docs/contracts/api_ui.md (Section 3, v1 frozen).

Every triaging endpoint returns a ``Run`` validated by these Pydantic models.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["qa", "ci", "fix_gate"]
Action = Literal["heal", "flag", "escalate", "rerun", "auto-fix", "accept", "reject", "pass"]
RiskTier = Literal["low", "medium", "high", "default"]
Trigger = Literal["ui", "webhook", "cli"]
RunStatus = Literal["done", "error"]
RunOutcome = Literal[
    "passed",
    "passed_with_suggestions",
    "needs_human",
    "action_suggested",
    "fix_accepted",
    "fix_rejected",
    "error",
]
DecisionStatus = Literal["passed", "triaged", "not_run", "error"]
StageZone = Literal["ingestion", "persistence", "extraction", "engine", "remediation"]
StageKind = Literal["collector", "llm", "rule", "engine", "policy", "output"]
StageStatus = Literal["ok", "skipped", "failed"]
LLMSource = Literal["live", "recorded"]
BenchmarkOutcome = Literal["correct_heal", "masked", "fixme_or_removed", "not_fixed"]
AlertSeverity = Literal["action_needed", "info"]
LLMMode = Literal["live", "fallback", "replay"]


class LLMInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: LLMSource
    model: str


class Stage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    label: str
    zone: StageZone
    kind: StageKind
    status: StageStatus
    duration_ms: int | None = None
    llm: LLMInfo | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None


class EngineDetails(BaseModel):
    model_config = ConfigDict(extra="ignore")

    group_states: dict[str, str | None]
    contributions: dict[str, dict[str, float]]
    missing_groups: list[str]
    posterior: dict[str, float]
    fit: float
    diagnosis_reliability_reason: str | None = None
    risk_tier: RiskTier
    expected_loss: dict[str, float]
    blocked: dict[str, str]
    thresholds: dict[str, float]


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["flow_selector", "test_fix"]
    diff: str
    applied: Literal[False] = False
    note: str


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_cause: str | None = None
    benchmark_outcome: BenchmarkOutcome | None = None
    source: str


class Mutant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str
    step: str
    operator: str
    label: str
    expected_cause: str


class AlertSentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["slack"] = "slack"
    at: str


class AlertRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    severity: AlertSeverity
    sent: list[AlertSentRecord] = Field(default_factory=list)


class SlackPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    blocks: list[Any] = Field(default_factory=list)


class CheckRunPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conclusion: Literal["action_required", "neutral", "success"]
    summary_markdown: str


class Alert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    run_id: str
    severity: AlertSeverity
    title: str
    slack: SlackPayload
    pr_comment_markdown: str
    check_run: CheckRunPreview
    sent: list[AlertSentRecord] = Field(default_factory=list)


class Subject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str | None = None
    flow_id: str | None = None
    url: str | None = None
    repo: str | None = None
    run_url: str | None = None
    branch: str | None = None
    head_sha: str | None = None
    workflow: str | None = None
    spec_name: str | None = None


class DemoMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mutant: Mutant | None = None
    healer_run_id: str | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    step_id: str | None = None
    title: str
    risk_tier: RiskTier
    status: DecisionStatus
    classification: str | None = None
    diagnosis_reliable: bool | None = None
    confidence_score: int | None = None
    action_confidence: int | None = None
    recommended_action: Action
    summary: str
    stages: list[Stage] = Field(default_factory=list)
    engine: EngineDetails | None = None
    reasoning_trace: str | None = None
    patch: Patch | None = None
    ground_truth: GroundTruth | None = None


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    created_at: str
    source: Source
    trigger: Trigger
    title: str
    status: RunStatus
    outcome: RunOutcome
    duration_ms: int
    subject: Subject
    demo: DemoMeta = Field(default_factory=DemoMeta)
    decisions: list[Decision]
    alert: AlertRef | None = None


class HealerRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    healer: str
    app: str
    step: str
    operator: str
    split: Literal["dev", "test"]
    patch_category: str
    diff: str
    recorded_at: str
    benchmark_outcome: BenchmarkOutcome


class PolicyDomain(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    causes: list[str]
    actions: dict[str, list[str]]
    loss: dict[RiskTier, dict[str, dict[str, float]]]
    unknown_pattern_floor: float


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domains: dict[Source, PolicyDomain]


class CacheEntries(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relocation: int
    ci_facts: int


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    llm_mode: LLMMode
    groq_key: bool
    github_token: bool
    slack_configured: bool
    webhook_secret: bool
    chromium: bool
    cache_entries: CacheEntries


# ---------------------------------------------------------------- request bodies (Section 4)

class MutantSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: str
    operator: str


class QARunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str
    flow_id: str = "todomvc"
    mutant: MutantSelection | None = None
    risk_tier_override: dict[str, RiskTier] | None = None


class VerifyRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    healer_run_id: str
    risk_tier: RiskTier | None = None


class CIRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str


class CITriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_url: str


class AlertSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["slack"] = "slack"
