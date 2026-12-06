"""HTTP routes for CI triage.

POST /api/ci/triage              triage one failed GitHub Actions run by URL (needs GITHUB_TOKEN)
GET  /api/ci/cases               corpus and fixture cases for the demo catalogue
POST /api/ci/run                 triage one catalogue case
GET  /api/ci/benchmark/latest    corpus benchmark report (src/eval/ci_benchmark.py)
GET  /api/ci/evaluation/latest   two-fixture smoke evaluation (legacy)
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from src.agents.ci_pipeline import REPO_ROOT, load_demo_cases, run_case
from src.api.adapters import attach_alert, ci_result_to_run
from src.api.qa_routes import get_engine
from src.api.schemas import CIRunRequest, CITriageRequest
from src.ci.facts import GroqFactExtractor
from src.ci.github import GitHubError, fetch_failed_run
from src.db.store import default_store
from src.eval.evaluate_ci import RESULTS_DIR
from src.llm_cache import (
    DEFAULT_CI_FACTS_CACHE,
    CachingFactExtractor,
    default_fact_extractor,
    llm_mode,
)

router = APIRouter(prefix="/api/ci", tags=["ci"])


@router.get("/cases")
def cases() -> list[dict[str, Any]]:
    result = []
    for case in load_demo_cases():
        historical = case.get("source_type") == "historical_github_actions"
        repo, run_id = case.get("repo"), case.get("run_id")
        safe_repo = isinstance(repo, str) and all(
            part and part not in {".", ".."} and part.replace("-", "").replace("_", "").isalnum()
            for part in repo.split("/")
        ) and len(repo.split("/")) == 2
        title = (
            f"{repo} · CI #{run_id}"
            if repo and run_id
            else str(case.get("workflow") or case["id"])
        )
        result.append({
            "id": case["id"],
            "repo": repo or "fixture",
            "title": title,
            "label_hidden": True,
            "run_id": run_id,
            "source_type": case.get("source_type", "fixture"),
            "source_url": f"https://github.com/{repo}/actions/runs/{run_id}"
            if historical and safe_repo and str(run_id).isdigit() else None,
        })
    return result


@router.post("/run")
def run(req: CIRunRequest) -> dict[str, Any]:
    case = next((c for c in load_demo_cases() if c["id"] == req.case_id), None)
    if case is None:
        raise HTTPException(status_code=404, detail=f"unknown CI case_id {req.case_id!r}")
    mode = llm_mode()
    extractor = CachingFactExtractor(
        None if mode == "replay" else GroqFactExtractor(),
        DEFAULT_CI_FACTS_CACHE,
        mode=mode,
        prefer_cache=True,
    )
    store = default_store()
    raw_result = run_case(case, get_engine(), extractor, store)
    run_obj = ci_result_to_run(raw_result, case=case, trigger="ui")
    run_obj, alert = attach_alert(run_obj)
    store.save_run(run_obj.model_dump())
    if alert is not None:
        store.save_alert(alert.model_dump())
    return run_obj.model_dump()


@router.get("/evaluation/latest", include_in_schema=False)
def latest_evaluation() -> dict[str, Any]:
    path = RESULTS_DIR / "ci_eval_latest.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No CI evaluation has been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("runs", None)
    return report


@router.post("/triage")
def triage(req: CITriageRequest) -> dict[str, Any]:
    try:
        case = fetch_failed_run(req.run_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GitHubError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    store = default_store()
    raw_result = run_case(case, get_engine(), default_fact_extractor(), store)
    raw_result.update({k: case.get(k) for k in ("url", "workflow", "branch", "head_sha") if case.get(k)})
    run_obj = ci_result_to_run(raw_result, case=case, trigger="ui")
    run_obj, alert = attach_alert(run_obj)
    store.save_run(run_obj.model_dump())
    if alert is not None:
        store.save_alert(alert.model_dump())
    return run_obj.model_dump()


@router.get("/benchmark/latest")
def benchmark_latest() -> dict[str, Any]:
    path = REPO_ROOT / "results" / "ci_benchmark" / "report.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="The CI benchmark has not been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("rows", None)
    return report
