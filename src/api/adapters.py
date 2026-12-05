"""Adapters converting internal QA, CI, and fix_gate outputs into canonical Run/Alert schemas (S4).

Internal pipelines (`run_flow`, `run_case`, `run_and_verify`) and the CLI stay unchanged; these
adapters wrap their outputs into Section 3 `Run`, `Decision`, `Stage`, and `Alert` models with
exact Section 1 diagram zones.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from src.api.schemas import (
    Action,
    Alert,
    AlertRef,
    CheckRunPreview,
    Decision,
    DemoMeta,
    EngineDetails,
    GroundTruth,
    HealerRun,
    LLMInfo,
    Mutant,
    Patch,
    RiskTier,
    Run,
    RunOutcome,
    SlackPayload,
    Stage,
    Subject,
    Trigger,
)
from src.core.engine import ConfidenceEngine
from src.core.models import ConfidenceEngineInput

MAX_FIELD_CHARS = 1800


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _trim(value: Any, limit: int = MAX_FIELD_CHARS) -> Any:
    """Keep stage inputs/outputs compact and display-ready (<= 2 KB, no full logs/HTML)."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[: limit - 3] + "..."
    if isinstance(value, list):
        return [_trim(v, min(limit, 300)) for v in value[:12]]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:20]:
            out[str(k)] = _trim(v, min(limit, 600))
        return out
    return value


def _to_engine_details(raw: dict[str, Any] | None) -> EngineDetails | None:
    if not raw:
        return None
    thresholds = {
        str(k): float(v)
        for k, v in (raw.get("thresholds") or {}).items()
        if v is not None
    }
    return EngineDetails(
        group_states=dict(raw.get("group_states") or {}),
        contributions={
            str(g): {str(h): float(v) for h, v in vals.items()}
            for g, vals in (raw.get("contributions") or {}).items()
        },
        missing_groups=list(raw.get("missing_groups") or []),
        posterior={str(k): float(v) for k, v in (raw.get("posterior") or {}).items()},
        fit=float(raw.get("fit", 0.0)),
        diagnosis_reliability_reason=raw.get("diagnosis_reliability_reason"),
        risk_tier=raw.get("risk_tier", "medium"),
        expected_loss={str(k): float(v) for k, v in (raw.get("expected_loss") or {}).items()},
        blocked={str(k): str(v) for k, v in (raw.get("blocked") or {}).items()},
        thresholds=thresholds,
    )


def _to_llm_info(raw: dict[str, Any] | None) -> LLMInfo | None:
    if not raw or raw.get("source") not in {"live", "recorded"} or not raw.get("model"):
        return None
    return LLMInfo(source=raw["source"], model=str(raw["model"]))


def _decision_title_from_ci(result: dict[str, Any], case: dict[str, Any] | None) -> str:
    workflow = result.get("workflow") or (case or {}).get("workflow")
    if workflow:
        return str(workflow)
    return str(result.get("case_id") or (case or {}).get("id") or "CI failure")


# ---------------------------------------------------------------- QA adapter

def qa_result_to_run(
    result: dict[str, Any],
    *,
    app: str | None = None,
    trigger: Trigger = "ui",
    mutant: Mutant | None = None,
    created_at: str | None = None,
) -> Run:
    run_id = str(result.get("run_id") or uuid4())
    flow_title = str(result.get("title") or result.get("flow_id") or "QA flow")
    title = f"{flow_title} on {app}" if app else flow_title

    decisions: list[Decision] = []
    for idx, step in enumerate(result.get("steps") or []):
        step_id = str(step.get("step_id") or f"step-{idx + 1}")
        risk_tier: RiskTier = step.get("risk_tier") or "medium"
        raw_status = str(step.get("status") or "not_run")
        engine_out = step.get("engine") or {}
        details = _to_engine_details(step.get("details"))
        action: Action = step.get("action") or ("pass" if raw_status == "passed" else "escalate")
        summary = str(step.get("summary") or ("not run (earlier step escalated)" if raw_status == "not_run" else ""))

        if raw_status == "passed":
            dec_status = "passed"
        elif raw_status == "not_run":
            dec_status = "not_run"
        elif raw_status in {"error", "failed"}:
            dec_status = "error" if raw_status == "error" else "triaged"
        else:
            dec_status = "triaged"

        stages: list[Stage] = []
        if raw_status not in {"passed", "not_run"}:
            timings = step.get("timings_ms") or {}
            sig = step.get("raw_signals") or {}
            ctx = step.get("context") or {}
            obs = step.get("observations") or {}

            # 1. Ingestion: run_step
            stages.append(
                Stage(
                    name="run_step",
                    label="Run test step and collect browser telemetry",
                    zone="ingestion",
                    kind="collector",
                    status="failed" if raw_status == "error" else "ok",
                    duration_ms=timings.get("first_try"),
                    inputs=_trim({"selector": step.get("selector"), "url": result.get("url")}),
                    outputs=_trim({
                        "original_resolved_after_wait": sig.get("original_resolved_after_wait"),
                        "action_succeeded": sig.get("action_succeeded"),
                        "expected_state_reached": sig.get("expected_state_reached"),
                        "uncaught_page_errors": sig.get("uncaught_page_errors"),
                        "failed_requests": sig.get("failed_requests"),
                        "observations": {k: v for k, v in obs.items() if v},
                    }),
                    note=summary if raw_status == "error" else None,
                )
            )

            # 2. Extraction: relocate (LLM)
            resolved_after_wait = bool(sig.get("original_resolved_after_wait"))
            reloc_err = step.get("relocation_error")
            if raw_status == "error" or resolved_after_wait:
                reloc_status = "skipped"
                reloc_note = "original element appeared after re-wait" if resolved_after_wait else "collector failed"
            elif reloc_err:
                reloc_status = "failed"
                reloc_note = str(reloc_err)
            else:
                reloc_status = "ok"
                reloc_note = None
            stages.append(
                Stage(
                    name="relocate",
                    label="Ask the LLM for a replacement selector",
                    zone="extraction",
                    kind="llm",
                    status=reloc_status,
                    duration_ms=timings.get("relocation"),
                    llm=None if reloc_status == "skipped" else _to_llm_info(step.get("llm")),
                    inputs=_trim({"original_selector": step.get("selector"), "scope": ctx.get("relocation_scope")}),
                    outputs=_trim({
                        "proposed_selector": ctx.get("proposed_selector"),
                        "match_count": sig.get("relocated_match_count"),
                    }),
                    note=reloc_note,
                )
            )

            # 3. Engine
            if engine_out and details is not None:
                stages.append(
                    Stage(
                        name="engine",
                        label="Compute cause probabilities and minimum expected loss",
                        zone="engine",
                        kind="engine",
                        status="ok",
                        duration_ms=int(round(float(timings.get("engine", 0)))),
                        inputs=_trim({"risk_tier": risk_tier, "group_states": details.group_states}),
                        outputs=_trim({
                            "classification": engine_out.get("classification"),
                            "confidence_score": engine_out.get("confidence_score"),
                            "recommended_action": action,
                            "expected_loss": details.expected_loss,
                        }),
                    )
                )
            else:
                stages.append(
                    Stage(
                        name="engine",
                        label="Compute cause probabilities and minimum expected loss",
                        zone="engine",
                        kind="engine",
                        status="skipped",
                        note="skipped after collector error; fail-safe escalate",
                    )
                )

            # 4. Persistence: store
            stages.append(
                Stage(
                    name="store",
                    label="Record run and step decision in SQLite",
                    zone="persistence",
                    kind="output",
                    status="ok",
                    outputs={"run_id": run_id, "step_id": step_id},
                )
            )

            # 5. Remediation: suggest_patch or escalate
            if action in {"heal", "flag"}:
                stages.append(
                    Stage(
                        name="suggest_patch",
                        label="Suggest selector patch (never applied automatically)"
                        if action == "heal"
                        else "Flag step as flaky (keep original selector)",
                        zone="remediation",
                        kind="policy",
                        status="ok",
                        outputs=_trim({
                            "action": action,
                            "suggested_selector": step.get("suggested_selector"),
                            "applied": False,
                        }),
                    )
                )
            else:
                stages.append(
                    Stage(
                        name="escalate",
                        label="Escalate to a human reviewer",
                        zone="remediation",
                        kind="policy",
                        status="ok",
                        outputs=_trim({"action": "escalate", "reason": summary}),
                    )
                )

        patch: Patch | None = None
        if step.get("suggested_patch"):
            patch = Patch(
                kind="flow_selector",
                diff=str(step["suggested_patch"]),
                applied=False,
                note="Suggested selector update for the flow file (never applied automatically).",
            )
        elif action == "heal" and step.get("suggested_selector"):
            patch = Patch(
                kind="flow_selector",
                diff=f"- selector: {step.get('selector')!r}\n+ selector: {step.get('suggested_selector')!r}\n",
                applied=False,
                note="Suggested selector replacement (never applied automatically).",
            )

        gt: GroundTruth | None = None
        if mutant is not None and step_id == mutant.step:
            gt = GroundTruth(
                expected_cause=mutant.expected_cause,
                source=f"mutant:{mutant.app}/{mutant.step}/{mutant.operator}",
            )

        decisions.append(
            Decision(
                id=f"{run_id}:{step_id}",
                step_id=step_id,
                title=str(step.get("name") or step_id),
                risk_tier=risk_tier,
                status=dec_status,
                classification=engine_out.get("classification") if engine_out else None,
                diagnosis_reliable=engine_out.get("diagnosis_reliable") if engine_out else None,
                confidence_score=engine_out.get("confidence_score") if engine_out else None,
                action_confidence=engine_out.get("action_confidence") if engine_out else None,
                recommended_action=action,
                summary=summary,
                stages=stages,
                engine=details,
                reasoning_trace=engine_out.get("reasoning_trace") if engine_out else None,
                patch=patch,
                ground_truth=gt,
            )
        )

    outcome: RunOutcome = result.get("outcome") or "needs_human"
    run_status = "error" if any(d.status == "error" for d in decisions) else "done"
    return Run(
        id=run_id,
        created_at=created_at or _now_iso(),
        source="qa",
        trigger=trigger,
        title=title,
        status=run_status,
        outcome=outcome,
        duration_ms=int(result.get("duration_ms") or 0),
        subject=Subject(
            app=app,
            flow_id=result.get("flow_id"),
            url=result.get("url"),
        ),
        demo=DemoMeta(mutant=mutant, healer_run_id=None),
        decisions=decisions,
        alert=None,
    )


# ---------------------------------------------------------------- CI adapter

def ci_result_to_run(
    result: dict[str, Any],
    *,
    case: dict[str, Any] | None = None,
    trigger: Trigger = "ui",
    run_id: str | None = None,
    created_at: str | None = None,
) -> Run:
    rid = run_id or str(uuid4())
    repo = result.get("repo") or (case or {}).get("repo")
    gh_run_id = result.get("run_id") or (case or {}).get("run_id")
    case_id = str(result.get("case_id") or (case or {}).get("id") or "ci-case")
    title = f"{repo} · CI #{gh_run_id}" if repo and gh_run_id else f"CI · {case_id}"

    status_raw = str(result.get("status") or "ok")
    action: Action = result.get("recommended_action") or "escalate"
    details = _to_engine_details(result.get("details"))
    extraction_err = result.get("extraction_error")
    err = result.get("error")
    failed = status_raw in {"extraction_failed", "error"}

    if status_raw == "ok":
        summary = (
            f"Diagnosed {result.get('classification')} ({result.get('confidence_score')}%) "
            f"-> {action}"
        )
        dec_status = "triaged"
    elif status_raw == "extraction_failed":
        summary = f"Fact extraction failed ({extraction_err}); escalated to human"
        dec_status = "error"
    else:
        summary = f"CI triage failed ({err}); escalated to human"
        dec_status = "error"

    facts = result.get("facts") or {}
    trace = result.get("trace") or {}
    raw_signals = result.get("raw_signals") or {}

    stages: list[Stage] = [
        Stage(
            name="receive_run",
            label="Receive CI failure metadata",
            zone="ingestion",
            kind="collector",
            status="ok",
            inputs=_trim({"trigger": trigger, "case_id": case_id, "repo": repo, "run_id": gh_run_id}),
            outputs=_trim({"workflow": result.get("workflow") or (case or {}).get("workflow")}),
        ),
        Stage(
            name="fetch_logs",
            label="Load failed workflow job logs",
            zone="ingestion",
            kind="collector",
            status="ok",
            outputs=_trim({"log_excerpt_chars": len(str(result.get("log_excerpt") or ""))}),
        ),
        Stage(
            name="queue_job",
            label="Queue webhook job in SQLite",
            zone="persistence",
            kind="output",
            status="ok" if trigger == "webhook" else "skipped",
            note=None if trigger == "webhook" else "direct UI/CLI triage (no webhook queue)",
        ),
        Stage(
            name="focus_log",
            label="Strip timestamps, mask secrets, and focus around errors",
            zone="extraction",
            kind="rule",
            status="ok" if status_raw != "error" else "failed",
            outputs=_trim({"truncated": raw_signals.get("truncated")}),
            note=str(err) if status_raw == "error" else None,
        ),
        Stage(
            name="extract_facts",
            label="Extract schema-validated failure facts with Groq",
            zone="extraction",
            kind="llm",
            status="failed" if failed else "ok",
            llm=_to_llm_info(result.get("llm")),
            inputs=_trim({"log_excerpt": result.get("log_excerpt")}),
            outputs=_trim(facts) if not failed else {},
            note=str(extraction_err or err) if failed else None,
        ),
        Stage(
            name="trace_commits",
            label="Match failing files against recent commits",
            zone="extraction",
            kind="rule",
            status="skipped" if failed else "ok",
            inputs=_trim({"failing_files": facts.get("failing_files")}),
            outputs=_trim(trace) if not failed else {},
            note="skipped after extraction failure" if failed else None,
        ),
        Stage(
            name="engine",
            label="Compute cause probabilities and minimum expected loss",
            zone="engine",
            kind="engine",
            status="skipped" if failed or details is None else "ok",
            inputs=_trim({"group_states": details.group_states}) if details else {},
            outputs=_trim({
                "classification": result.get("classification"),
                "confidence_score": result.get("confidence_score"),
                "recommended_action": action,
                "expected_loss": details.expected_loss if details else {},
            })
            if not failed and details
            else {},
            note="skipped after extraction failure; fail-safe escalate" if failed else None,
        ),
        Stage(
            name="store",
            label="Record CI run and decision in SQLite",
            zone="persistence",
            kind="output",
            status="ok",
            outputs={"run_id": rid},
        ),
        Stage(
            name="escalate" if action == "escalate" else "suggest_action",
            label="Escalate to a human reviewer"
            if action == "escalate"
            else f"Suggest `{action}` (never applied automatically)",
            zone="remediation",
            kind="policy",
            status="ok",
            outputs=_trim({"action": action, "summary": summary}),
        ),
    ]

    label = (result.get("label") or (case or {}).get("label") or "").strip()
    gt = (
        GroundTruth(
            expected_cause=label,
            source=str((case or {}).get("label_source") or "tests/ci_corpus"),
        )
        if label
        else None
    )

    outcome: RunOutcome = (
        "error"
        if status_raw == "error"
        else ("needs_human" if action == "escalate" else "action_suggested")
    )
    run_url = result.get("url") or (
        f"https://github.com/{repo}/actions/runs/{gh_run_id}"
        if repo and str(gh_run_id or "").isdigit()
        else None
    )
    decision = Decision(
        id=f"{rid}:ci",
        step_id=None,
        title=_decision_title_from_ci(result, case),
        risk_tier="default",
        status=dec_status,
        classification=result.get("classification"),
        diagnosis_reliable=result.get("diagnosis_reliable"),
        confidence_score=result.get("confidence_score"),
        action_confidence=result.get("action_confidence"),
        recommended_action=action,
        summary=summary,
        stages=stages,
        engine=details,
        reasoning_trace=result.get("reasoning_trace"),
        patch=None,
        ground_truth=gt,
    )
    return Run(
        id=rid,
        created_at=created_at or _now_iso(),
        source="ci",
        trigger=trigger,
        title=title,
        status="error" if status_raw == "error" else "done",
        outcome=outcome,
        duration_ms=int(round(float(result.get("duration_ms") or 0))),
        subject=Subject(
            repo=repo,
            run_url=run_url,
            branch=result.get("branch") or (case or {}).get("branch"),
            head_sha=result.get("head_sha") or (case or {}).get("head_sha"),
            workflow=result.get("workflow") or (case or {}).get("workflow"),
        ),
        demo=DemoMeta(mutant=None, healer_run_id=None),
        decisions=[decision],
        alert=None,
    )


# ---------------------------------------------------------------- Verify / fix_gate adapter

def verify_result_to_run(
    result: dict[str, Any],
    *,
    spec_name: str = "tests/app.spec.ts",
    healer_run: HealerRun | None = None,
    diff: str = "",
    app: str | None = None,
    mutant: Mutant | None = None,
    trigger: Trigger = "ui",
    engine: ConfidenceEngine | None = None,
    run_id: str | None = None,
    duration_ms: int = 0,
    created_at: str | None = None,
) -> Run:
    rid = run_id or str(uuid4())
    status_raw = str(result.get("status") or "error")
    risk_tier: RiskTier = result.get("risk_tier") or "medium"
    action: Action = result.get("recommended_action") or "escalate"
    ev = result.get("evidence") or {}
    raw_signals = ev.get("raw_signals") or {}

    details_raw = result.get("details")
    if details_raw is None and status_raw == "ok" and raw_signals:
        eng = engine or ConfidenceEngine()
        _, details_raw = eng.evaluate_detailed(
            ConfidenceEngineInput(
                evidence_type="test_fix",
                source="fix_gate",
                raw_signals=raw_signals,
                context={"risk_tier": risk_tier},
            )
        )
    details = _to_engine_details(details_raw)

    title = (
        f"Fix for {healer_run.app} {healer_run.step}"
        if healer_run is not None
        else f"Verify {spec_name}"
    )
    summary = str(result.get("next_step") or result.get("error") or f"Fix gate decided {action}")
    patched_run = result.get("patched_run") or {}
    failed = status_raw != "ok"

    stages: list[Stage] = [
        Stage(
            name="load_fix",
            label="Load healer patch and baseline test spec",
            zone="ingestion",
            kind="collector",
            status="ok",
            inputs=_trim({
                "spec_name": spec_name,
                "healer_run_id": healer_run.id if healer_run else None,
            }),
            outputs=_trim({
                "changed_files": ev.get("changed_files") or [],
                "changed_steps": ev.get("changed_steps") or [],
            }),
        ),
        Stage(
            name="run_patched_test",
            label="Re-run patched test against live app and capture trace",
            zone="ingestion",
            kind="collector",
            status="failed" if failed else "ok",
            duration_ms=int(round(float(patched_run.get("seconds", 0)) * 1000))
            if patched_run.get("seconds") is not None
            else None,
            inputs=_trim({"url": result.get("url"), "baseline_url": result.get("baseline_url")}),
            outputs=_trim({
                "patched_test_status": result.get("patched_test_status"),
                "errors": patched_run.get("errors") or [],
            }),
            note=str(result.get("error")) if failed else None,
        ),
        Stage(
            name="classify_patch",
            label="Classify diff deterministically (no LLM)",
            zone="extraction",
            kind="rule",
            status="skipped" if failed else "ok",
            outputs=_trim({
                "patch_category": raw_signals.get("patch_category"),
                "patch_flags": ev.get("patch_flags") or [],
            }),
            note="skipped after verification error" if failed else None,
        ),
        Stage(
            name="compare_element",
            label="Compare resolved element role, name, and tag against baseline",
            zone="extraction",
            kind="rule",
            status="skipped" if failed else "ok",
            outputs=_trim({
                "target_same_kind": raw_signals.get("target_same_kind"),
                "element_pairs": ev.get("element_pairs") or [],
            }),
            note="skipped after verification error" if failed else None,
        ),
        Stage(
            name="engine",
            label="Compute fix_gate probabilities and minimum expected loss",
            zone="engine",
            kind="engine",
            status="skipped" if failed or details is None else "ok",
            inputs=_trim({"risk_tier": risk_tier, "group_states": details.group_states}) if details else {},
            outputs=_trim({
                "classification": result.get("classification"),
                "confidence_score": result.get("confidence_score"),
                "recommended_action": action,
                "expected_loss": details.expected_loss if details else {},
            })
            if not failed and details
            else {},
            note="skipped after verification error; fail-safe escalate" if failed else None,
        ),
        Stage(
            name="store",
            label="Record verification run and decision in SQLite",
            zone="persistence",
            kind="output",
            status="ok",
            outputs={"run_id": rid},
        ),
        Stage(
            name=action if action in {"accept", "reject", "escalate"} else "escalate",
            label={
                "accept": "Recommend accepting the fix (never merged automatically)",
                "reject": "Reject fix: likely hides an app regression",
                "escalate": "Escalate fix for human review",
            }.get(action, "Escalate fix for human review"),
            zone="remediation",
            kind="policy",
            status="ok",
            outputs=_trim({"action": action, "summary": summary}),
        ),
    ]

    patch_obj = (
        Patch(
            kind="test_fix",
            diff=diff or (healer_run.diff if healer_run else ""),
            applied=False,
            note="Proposed test fix from the external healer (never applied automatically).",
        )
        if (diff or (healer_run and healer_run.diff))
        else None
    )
    gt: GroundTruth | None = None
    if healer_run is not None:
        gt = GroundTruth(
            expected_cause=mutant.expected_cause if mutant else None,
            benchmark_outcome=healer_run.benchmark_outcome,
            source="results/healer_bench/opencode__openrouter_nvidia_nemotron-3-ultra-550b-a55b_free/runs.jsonl",
        )

    outcome: RunOutcome = (
        "error"
        if failed
        else {
            "accept": "fix_accepted",
            "reject": "fix_rejected",
        }.get(action, "needs_human")
    )
    total_ms = duration_ms or int(round(float(patched_run.get("seconds", 0)) * 1000))
    decision = Decision(
        id=f"{rid}:verify",
        step_id=None,
        title="Proposed test fix",
        risk_tier=risk_tier,
        status="error" if failed else "triaged",
        classification=result.get("classification"),
        diagnosis_reliable=result.get("diagnosis_reliable"),
        confidence_score=result.get("confidence_score"),
        action_confidence=result.get("action_confidence"),
        recommended_action=action,
        summary=summary,
        stages=stages,
        engine=details,
        reasoning_trace=result.get("reasoning_trace"),
        patch=patch_obj,
        ground_truth=gt,
    )
    return Run(
        id=rid,
        created_at=created_at or _now_iso(),
        source="fix_gate",
        trigger=trigger,
        title=title,
        status="error" if failed else "done",
        outcome=outcome,
        duration_ms=total_ms,
        subject=Subject(
            app=app or (healer_run.app if healer_run else None),
            url=result.get("url"),
            spec_name=spec_name,
        ),
        demo=DemoMeta(
            mutant=mutant,
            healer_run_id=healer_run.id if healer_run else None,
        ),
        decisions=[decision],
        alert=None,
    )


# ---------------------------------------------------------------- Alert builder

def build_alert(run: Run, *, ui_base_url: str | None = None) -> Alert | None:
    """Create a contract-compliant Alert (Slack Block Kit + PR/check preview) when action/review is needed."""
    triaged = [d for d in run.decisions if d.status in {"triaged", "error"}]
    if not triaged:
        return None
    primary = next(
        (d for d in triaged if d.recommended_action in {"escalate", "reject"}),
        triaged[-1],
    )
    needs_human = primary.recommended_action in {"escalate", "reject"} or run.status == "error"
    severity = "action_needed" if needs_human else "info"
    alert_id = f"alert-{run.id[:8]}"
    base = (ui_base_url or os.environ.get("TRIAGECORE_UI_URL") or "http://localhost:5173").rstrip("/")
    run_link = f"{base}/runs/{run.id}"

    conf_str = f"{primary.confidence_score}%" if primary.confidence_score is not None else "n/a"
    cause_str = primary.classification or "unknown"
    trace_str = primary.reasoning_trace or primary.summary

    top_evidence: list[str] = []
    if primary.engine is not None:
        for grp, state in primary.engine.group_states.items():
            if state is not None:
                top_evidence.append(f"`{grp}={state}`")
    evidence_line = ", ".join(top_evidence[:4]) or "none"

    headline = f"TriageCore [{run.source.upper()}]: {run.title} -> {primary.recommended_action.upper()}"
    slack_text = f"{headline} ({cause_str}, confidence {conf_str}) — {run_link}"
    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": headline[:150]},
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Decision:*\n`{primary.recommended_action}`"},
                {"type": "mrkdwn", "text": f"*Diagnosis:*\n`{cause_str}` ({conf_str})"},
                {"type": "mrkdwn", "text": f"*Source / Trigger:*\n`{run.source}` / `{run.trigger}`"},
                {"type": "mrkdwn", "text": f"*Risk Tier:*\n`{primary.risk_tier}`"},
            ],
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Top evidence:* {evidence_line}\n*Summary:* {primary.summary}"},
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Open Run in TriageCore"},
                    "url": run_link,
                }
            ],
        },
    ]

    # AGENTS rule 4: PR comment preview must include confidence_score and reasoning_trace.
    pr_markdown = (
        f"### TriageCore {run.source.upper()} Triage — `{primary.recommended_action}`\n\n"
        f"- **Diagnosis:** `{cause_str}` (`confidence_score`: {primary.confidence_score})\n"
        f"- **Risk tier:** `{primary.risk_tier}`\n"
        f"- **Summary:** {primary.summary}\n"
        f"- **Reasoning trace:** {trace_str}\n\n"
        f"_Preview only — TriageCore never applies fixes or merges PRs automatically._\n"
    )
    conclusion = (
        "action_required"
        if primary.recommended_action in {"escalate", "reject"}
        else ("success" if primary.recommended_action in {"accept", "pass"} else "neutral")
    )
    check_summary = (
        f"**{primary.recommended_action.upper()}** ({cause_str}, confidence {conf_str}) — {primary.summary}"
    )

    return Alert(
        id=alert_id,
        run_id=run.id,
        severity=severity,
        title=headline,
        slack=SlackPayload(text=slack_text, blocks=blocks),
        pr_comment_markdown=pr_markdown,
        check_run=CheckRunPreview(conclusion=conclusion, summary_markdown=check_summary),
        sent=[],
    )


def attach_alert(run: Run, *, ui_base_url: str | None = None) -> tuple[Run, Alert | None]:
    alert = build_alert(run, ui_base_url=ui_base_url)
    if alert is None:
        return run, None
    run.alert = AlertRef(id=alert.id, severity=alert.severity, sent=[])
    for dec in run.decisions:
        if dec.status in {"triaged", "error"}:
            dec.stages.append(
                Stage(
                    name="alert",
                    label="Prepare Slack alert and PR/check preview",
                    zone="remediation",
                    kind="output",
                    status="ok",
                    outputs={"alert_id": alert.id, "severity": alert.severity},
                )
            )
    return run, alert
