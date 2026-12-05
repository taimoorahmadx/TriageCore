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
from pydantic import BaseModel

from src.agents.ci_pipeline import REPO_ROOT, load_demo_cases, run_case, run_cases
from src.api.qa_routes import get_engine
from src.ci.github import GitHubError, fetch_failed_run
from src.db.store import default_store
from src.eval.evaluate_ci import RESULTS_DIR
from src.llm_cache import default_fact_extractor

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
        result.append({
            "id": case["id"], "repo": repo, "run_id": run_id,
            "source_type": case.get("source_type", "fixture"),
            "source_url": f"https://github.com/{repo}/actions/runs/{run_id}"
            if historical and safe_repo and str(run_id).isdigit() else None,
            **({} if historical else {"label": case.get("label")}),
        })
    return result


class RunRequest(BaseModel):
    case_id: str


@router.post("/run")
def run(req: RunRequest) -> dict[str, Any]:
    try:
        return run_cases([req.case_id], engine=get_engine(), extractor=default_fact_extractor(), store=default_store())[0]
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/evaluation/latest")
def latest_evaluation() -> dict[str, Any]:
    path = RESULTS_DIR / "ci_eval_latest.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No CI evaluation has been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("runs", None)
    return report


class TriageRequest(BaseModel):
    run_url: str


@router.post("/triage")
def triage(req: TriageRequest) -> dict[str, Any]:
    try:
        case = fetch_failed_run(req.run_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GitHubError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result = run_case(case, get_engine(), default_fact_extractor(), default_store())
    result.update({k: case.get(k) for k in ("url", "workflow", "branch", "head_sha")})
    return result


@router.get("/benchmark/latest")
def benchmark_latest() -> dict[str, Any]:
    path = REPO_ROOT / "results" / "ci_benchmark" / "report.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="The CI benchmark has not been run yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("rows", None)
    return report
