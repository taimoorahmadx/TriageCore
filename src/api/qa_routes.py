"""HTTP routes for the real QA pipeline (engine + browser evidence), mounted in src/api/app.py.

GET  /api/qa/status              engine + Groq readiness
GET  /api/qa/engine              QA weights and decision thresholds
GET  /api/qa/scenarios           scenario catalogue (pages, steps, ground truth)
POST /api/qa/run                 run one scenario live in Chromium, decide every step
POST /api/qa/evaluate            run the whole suite and compare three decision policies
GET  /api/qa/evaluation/latest   most recent saved evaluation
POST /api/qa/run-flow            run a flow (YAML text or a bundled flow id) against a URL
GET  /api/qa/flows               bundled example flows
GET  /api/qa/benchmark/latest    mutation benchmark report (src/eval/qa_fit.py)

The flow runner opens whatever URL it is given. Run the API on localhost, or behind the API
token, never open to the internet.

Handlers are plain ``def`` (not async): FastAPI runs them in a worker thread, which
Playwright's synchronous API requires.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from src.agents.flow_runner import run_flow
from src.agents.flows import load_flow
from src.agents.qa_pipeline import load_scenarios
from src.api.adapters import attach_alert, qa_result_to_run
from src.api.schemas import Mutant, QARunRequest
from src.core.engine import ConfidenceEngine
from src.core.weights import implied_threshold
from src.db.store import default_store
from src.eval.evaluate import RESULTS_DIR, evaluate
from src.eval.mutant_server import MutantServer, find_mutant
from src.eval.mutants import OPERATORS_BY_ID

OPERATOR_LABELS = {
    "rename": "Selector renamed (app works)",
    "rename_console_noise": "Selector renamed + harmless console error",
    "rename_third_party_404": "Selector renamed + third-party 404 noise",
    "rename_noise_both": "Selector renamed + console & third-party 404 noise",
    "rename_throw": "Selector renamed + handler throws error",
    "rename_noop": "Selector renamed + handler silently does nothing",
    "rename_request_fail": "Selector renamed + API request fails (500)",
    "rename_persist_fail": "Selector renamed + UI updates but save API fails",
    "rename_throw_noise": "Selector renamed + handler throws + noise",
    "rename_noop_noise": "Selector renamed + silent noop + noise",
    "rename_persist_fail_noise": "Selector renamed + save API fails + noise",
    "slow_short": "Element appears 1.6s late (flaky)",
    "slow_long": "Element appears 3.0s late (flaky)",
    "slow_throw": "Element appears 1.6s late + handler throws",
}


def mutant_label(operator: str) -> str:
    return OPERATOR_LABELS.get(operator, operator.replace("_", " ").capitalize())

router = APIRouter(prefix="/api/qa", tags=["qa"])
_engine: ConfidenceEngine | None = None
_engine_error: str | None = None


def get_engine() -> ConfidenceEngine:
    """Load once; if weights.yaml is invalid, every request reports why instead of guessing."""
    global _engine, _engine_error
    if _engine is None and _engine_error is None:
        try:
            _engine = ConfidenceEngine()
        except RuntimeError as exc:
            _engine_error = str(exc)
    if _engine is None:
        raise HTTPException(status_code=500, detail=f"ConfidenceEngine unavailable: {_engine_error}")
    return _engine


@router.get("/status", include_in_schema=False)
def status() -> dict[str, Any]:
    try:
        get_engine()
        engine_ok, engine_error = True, None
    except HTTPException as exc:
        engine_ok, engine_error = False, exc.detail
    return {
        "engine_ready": engine_ok,
        "engine_error": engine_error,
        "groq_configured": bool(os.environ.get("GROQ_API_KEY")),
    }


@router.get("/engine", include_in_schema=False)
def engine_summary() -> dict[str, Any]:
    spec = get_engine().weights.domain("qa")
    return {
        "causes": list(spec.hypotheses),
        "priors": spec.priors,
        "groups": {name: {"states": list(g.states), "likelihoods": g.likelihoods} for name, g in spec.groups.items()},
        "actions": {a: sorted(c) for a, c in spec.correct_under.items()},
        "loss": spec.loss,
        "thresholds": {
            tier: {a: implied_threshold(spec, tier, a) for a in spec.autonomous_actions} for tier in spec.loss
        },
        "unknown_pattern_floor": spec.unknown_pattern_floor,
    }


@router.get("/scenarios", include_in_schema=False)
def scenarios() -> list[dict[str, Any]]:
    return [
        {
            "id": s.id,
            "title": s.title,
            "description": s.description,
            "page": s.page,
            "source": "Modern TodoMVC" if s.page.startswith("apps/modern-todomvc/") else "scenario_lab",
            "steps": [
                {
                    "id": spec.id,
                    "name": spec.name,
                    "original_selector": spec.original_selector,
                    "risk_tier": spec.risk_tier,
                    "truth": {"cause": truth.cause, "acceptable": list(truth.acceptable)},
                }
                for spec, truth in s.steps
            ],
        }
        for s in load_scenarios()
    ]


@router.get("/mutants")
def list_mutants(app: str | None = Query(default=None)) -> list[dict[str, Any]]:
    qa_dir = RESULTS_DIR / "qa_benchmark"
    seen: set[tuple[str, str, str]] = set()
    items: list[Mutant] = []
    for path in sorted(qa_dir.glob("validation*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("valid") is not True or row.get("operator") == "control":
                continue
            row_app = str(row.get("app") or "")
            step = str(row.get("step") or "")
            op = str(row.get("operator") or "")
            cause = str(row.get("truth_cause") or "")
            if not (row_app and step and op and cause):
                continue
            if app and row_app != app:
                continue
            key = (row_app, step, op)
            if key in seen:
                continue
            seen.add(key)
            items.append(
                Mutant(
                    app=row_app,
                    step=step,
                    operator=op,
                    label=mutant_label(op),
                    expected_cause=cause,
                )
            )
    items.sort(key=lambda m: (m.app, m.step, m.operator))
    return [m.model_dump() for m in items]


def _resolve_flow(flow_id: str) -> tuple[Any, Path]:
    for path in sorted(FLOWS_DIR.glob("*.yaml")):
        flow = load_flow(path)
        if flow.id == flow_id:
            return flow, path
    raise HTTPException(status_code=404, detail=f"unknown flow_id {flow_id!r}")


@router.post("/run")
def run(req: QARunRequest) -> dict[str, Any]:
    flow, flow_path = _resolve_flow(req.flow_id)
    app_entry = next((a for a in flow.apps if a.id == req.app), None)
    if app_entry is None:
        raise HTTPException(
            status_code=404,
            detail=f"unknown app {req.app!r} for flow {req.flow_id!r}; known: {[a.id for a in flow.apps]}",
        )

    if req.risk_tier_override:
        known_steps = {s.spec.id for s in flow.steps}
        for step_id, tier in req.risk_tier_override.items():
            if step_id not in known_steps:
                raise HTTPException(status_code=400, detail=f"unknown step_id in risk_tier_override: {step_id!r}")
            if tier not in {"low", "medium", "high"}:
                raise HTTPException(status_code=400, detail=f"QA risk_tier must be low, medium, or high (got {tier!r})")
        new_steps = tuple(
            replace(s, spec=replace(s.spec, risk_tier=req.risk_tier_override[s.spec.id]))
            if s.spec.id in req.risk_tier_override
            else s
            for s in flow.steps
        )
        flow = replace(flow, steps=new_steps)

    active_mutant = None
    mutant_model: Mutant | None = None
    if req.mutant is not None:
        try:
            active_mutant = find_mutant(req.mutant.step, req.mutant.operator, flow_file=flow_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        op = OPERATORS_BY_ID[req.mutant.operator]
        mutant_model = Mutant(
            app=app_entry.id,
            step=req.mutant.step,
            operator=req.mutant.operator,
            label=mutant_label(req.mutant.operator),
            expected_cause=op.cause,
        )

    store = default_store()
    with MutantServer(0, active_mutant) as server:
        raw_result = run_flow(
            flow,
            f"{server.base_url}/{app_entry.page}",
            engine=get_engine(),
            store=store,
            headless=True,
            flow_path=flow_path,
        )

    run_obj = qa_result_to_run(raw_result, app=app_entry.id, trigger="ui", mutant=mutant_model)
    run_obj, alert = attach_alert(run_obj)
    store.save_run(run_obj.model_dump())
    if alert is not None:
        store.save_alert(alert.model_dump())
    return run_obj.model_dump()


@router.get("/decisions", include_in_schema=False)
def decisions(limit: int = Query(default=50, ge=1, le=500)) -> list[dict]:
    return default_store().list_decisions(limit, "qa")


@router.post("/evaluate", include_in_schema=False)
def run_evaluation() -> dict[str, Any]:
    get_engine()
    report = evaluate(save=True)
    report.pop("runs", None)  # full browser traces stay on disk; the summary and rows are enough here
    return report


@router.get("/evaluation/latest", include_in_schema=False)
def latest_evaluation() -> dict[str, Any]:
    path = RESULTS_DIR / "qa_eval_latest.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No evaluation has been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("runs", None)
    return report


FLOWS_DIR = RESULTS_DIR.parent / "tests" / "flows"


@router.get("/flows", include_in_schema=False)
def flows() -> list[dict[str, Any]]:
    from src.agents.flows import load_flow

    out = []
    for path in sorted(FLOWS_DIR.glob("*.yaml")):
        flow = load_flow(path)
        out.append({
            "id": flow.id, "title": flow.title, "description": flow.description,
            "yaml": path.read_text(encoding="utf-8"),
            "apps": [{"id": a.id, "framework": a.framework, "url_path": f"/apps/{a.page}"} for a in flow.apps],
        })
    return out


class FlowRunRequest(BaseModel):
    url: str
    flow_yaml: str | None = None
    flow_id: str | None = None
    headless: bool = True


@router.post("/run-flow", include_in_schema=False)
def run_flow_route(req: FlowRunRequest) -> dict[str, Any]:
    import yaml

    from src.agents.flow_runner import run_flow
    from src.agents.flows import load_flow, parse_flow

    if not req.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="url must start with http:// or https://")
    path = None
    try:
        if req.flow_yaml:
            flow = parse_flow(yaml.safe_load(req.flow_yaml))
        elif req.flow_id:
            matches = [p for p in FLOWS_DIR.glob("*.yaml") if load_flow(p).id == req.flow_id]
            if not matches:
                raise HTTPException(status_code=404, detail=f"unknown flow id {req.flow_id!r}")
            path = matches[0]
            flow = load_flow(path)
        else:
            raise HTTPException(status_code=400, detail="give flow_yaml or flow_id")
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid flow: {exc}") from exc
    return run_flow(flow, req.url, engine=get_engine(), store=default_store(), headless=req.headless, flow_path=path)


@router.get("/benchmark/latest")
def benchmark_latest() -> dict[str, Any]:
    path = RESULTS_DIR / "qa_benchmark" / "report.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="The QA benchmark has not been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("rows", None)
    return report
