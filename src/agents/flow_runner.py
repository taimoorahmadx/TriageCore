"""Run a user's flow against a live URL and decide every broken step.

    flow file + URL
      -> open the page in Chromium
      -> for each step: try the original selector; if it breaks, collect evidence
         (re-wait, LLM relocation, post-action observation)       [src/browser/runner.py]
      -> ConfidenceEngine decides heal / flag / escalate           [src/core/engine.py]
      -> heal or flag: continue the flow; escalate: stop, a human must look

Nothing is applied automatically: a heal returns a suggested patch for the flow file.
There is no ground truth here; this is what a user runs on their own app.
"""

from __future__ import annotations

import difflib
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from src.agents.flows import Flow
from src.browser.relocator import Relocator
from src.browser.runner import DEFAULT_TIMING, Timing, collect_step_evidence
from src.core.engine import ConfidenceEngine
from src.core.models import ConfidenceEngineInput
from src.db.store import DecisionStore
from src.llm_cache import default_relocator

PAGE_LOAD_TIMEOUT_MS = 20_000


def healed_selector(context: dict[str, Any]) -> str | None:
    """The selector a healed step should use from now on (scoped to its container if relocation was)."""
    proposed = context.get("proposed_selector")
    if not proposed:
        return None
    scope = context.get("relocation_scope")
    return f"{scope} >> {proposed}" if scope else proposed


def flow_patch(path: Path, step_id: str, original: str, replacement: str) -> str | None:
    """Unified diff that changes one step's `selector:` line in a flow file. The file is not modified."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    in_step = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("- id:"):
            in_step = stripped.split(":", 1)[1].strip().strip("'\"") == step_id
        elif in_step and stripped.startswith("selector:"):
            value = stripped.split(":", 1)[1].strip()
            if value.strip("'\"") != original:
                return None
            indent = line[: len(line) - len(line.lstrip())]
            quoted = "'" + replacement.replace("'", "''") + "'"
            new_lines = list(lines)
            new_lines[index] = f"{indent}selector: {quoted}\n"
            return "".join(difflib.unified_diff(lines, new_lines, fromfile=path.name, tofile=path.name))
    return None


def _decide(engine: ConfidenceEngine, raw_signals: dict, context: dict) -> tuple[dict, dict]:
    out, details = engine.evaluate_detailed(
        ConfidenceEngineInput(evidence_type="playwright_step", source="qa", raw_signals=raw_signals, context=context)
    )
    return out.model_dump(), details


def run_flow(
    flow: Flow,
    url: str,
    *,
    engine: ConfidenceEngine | None = None,
    relocator: Relocator | None = None,
    store: DecisionStore | None = None,
    headless: bool = True,
    flow_path: Path | None = None,
    timing: Timing = DEFAULT_TIMING,
) -> dict[str, Any]:
    engine = engine or ConfidenceEngine()
    relocator = relocator or default_relocator()
    started = time.perf_counter()
    run_id = str(uuid4())
    steps_out: list[dict[str, Any]] = []
    stopped_reason: str | None = None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            page = browser.new_context().new_page()
            try:
                page.goto(url, timeout=PAGE_LOAD_TIMEOUT_MS, wait_until="load")
            except PlaywrightError as exc:
                stopped_reason = f"could not open {url}: {exc.message.splitlines()[0]}"
            for flow_step in flow.steps:
                spec = flow_step.spec
                if stopped_reason:
                    steps_out.append({"step_id": spec.id, "name": spec.name, "status": "not_run"})
                    continue
                step = _run_step(page, spec, engine, relocator, timing, flow_path)
                steps_out.append(step)
                if step["action"] == "escalate":
                    stopped_reason = f"step '{spec.id}' needs a human: {step['summary']}"
        finally:
            browser.close()

    result = {
        "run_id": run_id,
        "flow_id": flow.id,
        "title": flow.title,
        "url": url,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "outcome": _outcome(steps_out),
        "stopped_reason": stopped_reason,
        "steps": steps_out,
    }
    if store is not None:
        _save(store, result)
    return result


def _run_step(page, spec, engine, relocator, timing, flow_path) -> dict[str, Any]:
    base = {"step_id": spec.id, "name": spec.name, "risk_tier": spec.risk_tier, "selector": spec.original_selector}
    try:
        ev = collect_step_evidence(page, spec, relocator, timing)
    except Exception as exc:  # any collector failure ends in a human decision (fail safe)
        return {**base, "status": "error", "action": "escalate", "summary": f"{type(exc).__name__}: {exc}",
                "engine": None}

    step = {
        **base,
        "status": ev.status,
        "raw_signals": ev.raw_signals,
        "context": ev.context,
        "observations": ev.observations,
        "relocation_error": ev.relocation_error,
        "llm": ev.relocation_llm,
        "timings_ms": ev.timings_ms,
        "engine": None,
        "details": None,
        "suggested_selector": None,
        "suggested_patch": None,
    }
    if ev.status == "passed":
        return {**step, **_check_passed_step(page, spec, timing)}

    t0 = time.perf_counter()
    output, details = _decide(engine, ev.raw_signals, ev.context)
    step["timings_ms"]["engine"] = round((time.perf_counter() - t0) * 1000, 3)
    step["engine"], step["details"], step["action"] = output, details, output["recommended_action"]
    if output["recommended_action"] == "heal":
        new_selector = healed_selector(ev.context)
        step["suggested_selector"] = new_selector
        if flow_path is not None and new_selector:
            step["suggested_patch"] = flow_patch(flow_path, spec.id, spec.original_selector, new_selector)
        step["summary"] = f"selector healed to {new_selector} (patch suggested, not applied)"
    elif output["recommended_action"] == "flag":
        step["summary"] = "the original element appeared late; marked flaky, selector kept"
    else:
        step["summary"] = _escalation_summary(output, details, ev.relocation_error)
    return step


def _check_passed_step(page, spec, timing: Timing) -> dict[str, Any]:
    """The original selector worked. If the step's expected result does not appear, that is not a
    selector problem: it may be a real bug, so a human decides."""
    if not spec.expected_state_selector:
        return {"action": "pass", "summary": "original selector worked"}
    try:
        page.locator(spec.expected_state_selector).first.wait_for(
            state=spec.expected_state, timeout=timing.observation_window_ms + 1500
        )
        return {"action": "pass", "summary": "original selector worked and the expected result appeared"}
    except PlaywrightError:
        return {"status": "failed", "action": "escalate",
                "summary": "the original selector worked but the expected result never appeared (possible bug)"}


def _escalation_summary(output: dict, details: dict, relocation_error: str | None) -> str:
    if relocation_error:
        return f"no usable replacement element ({relocation_error})"
    blocked = details.get("blocked") or {}
    if "heal" in blocked:
        return f"healing blocked: {blocked['heal']}; most likely cause {output['classification']}"
    return (f"most likely cause {output['classification']} ({output['confidence_score']}%), "
            f"not safe enough to act on at risk tier {details.get('risk_tier')}")


def _outcome(steps: list[dict[str, Any]]) -> str:
    actions = [s.get("action") for s in steps if s.get("status") != "not_run"]
    if "escalate" in actions:
        return "needs_human"
    if "heal" in actions or "flag" in actions:
        return "passed_with_suggestions"
    return "passed"


def _save(store: DecisionStore, result: dict[str, Any]) -> None:
    for step in result["steps"]:
        if step.get("status") not in {"triage", "error", "failed"}:
            continue
        output = step.get("engine")
        store.save_decision(
            {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "source": "qa",
                "run_id": result["run_id"],
                "case_id": f"{result['flow_id']} @ {result['url']}",
                "step_id": step["step_id"],
                "status": step["status"],
                "classification": output.get("classification") if output else None,
                "recommended_action": step.get("action"),
                "confidence_score": output.get("confidence_score") if output else None,
                "evidence_json": {k: step.get(k) for k in ("raw_signals", "context", "observations")},
                "output_json": output,
                "details_json": step.get("details"),
                "error": step.get("summary") if step["status"] in {"error", "failed"} else None,
            }
        )
