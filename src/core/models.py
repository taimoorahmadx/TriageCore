from typing import Any, Literal

from pydantic import BaseModel, Field


class ConfidenceEngineInput(BaseModel):
    evidence_type: str = Field(description="The type of evidence being analyzed.")
    source: Literal["qa", "ci", "fix_gate"] = Field(
        description="The source of the evidence: qa (browser), ci (logs) or fix_gate (a proposed test fix, ADR 008)."
    )
    raw_signals: dict[str, Any] = Field(description="Extracted data points to be weighted.")
    context: dict[str, Any] = Field(description="Additional context for the decision (e.g., truncated flags).")

class ConfidenceEngineOutput(BaseModel):
    classification: Literal[
        "flaky", "dependency", "bug", "infra", "stale_selector", "likely_regression", "stale_test", "app_regression"
    ] = Field(description="Diagnosis only. Never an action.")
    diagnosis_reliable: bool = Field(description="Whether the evidence supports reporting the most-probable cause as reliable.")
    confidence_score: int = Field(
        ge=0, le=100, description="100 x P(classification | evidence): how sure the engine is of the diagnosis."
    )
    action_confidence: int = Field(
        default=0,
        ge=0,
        le=100,
        description="100 x P(the best available autonomous action is right); 0 when none was available.",
    )
    reasoning_trace: str = Field(description="Explanation of how the score was calculated.")
    recommended_action: Literal["heal", "escalate", "auto-fix", "flag", "rerun", "accept", "reject"] = Field(
        description="Chosen by minimum expected loss; see docs/contracts/engine_io.md."
    )
