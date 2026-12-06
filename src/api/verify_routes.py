"""HTTP routes for the fix gate (ADR 008), mounted in src/api/app.py.

POST /api/verify                 judge a proposed fix to a failing Playwright test
GET  /api/verify/benchmark/latest  healer masking benchmark report (src/eval/healer_bench.py)

The patched test is run against the URL it is given, like the QA flow runner: run the API on
localhost or behind the API token, never open to the internet. Handlers are plain ``def``
because Playwright runs as a subprocess and the call blocks.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.agents.fix_gate import run_and_verify
from src.api.adapters import attach_alert, verify_result_to_run
from src.api.healer_routes import get_healer_run
from src.api.qa_routes import get_engine, mutant_label
from src.api.schemas import Mutant, VerifyRunRequest
from src.db.store import default_store
from src.eval.mutant_server import MutantServer, find_mutant
from src.eval.mutants import OPERATORS_BY_ID

router = APIRouter(prefix="/api/verify", tags=["verify"])
REPORT = Path(__file__).resolve().parents[2] / "results" / "healer_bench" / "report.json"


class VerifyRequest(BaseModel):
    spec: str = Field(description="The Playwright test before the fix (file contents).")
    patched: str = Field(description="The test after the proposed fix (file contents).")
    url: str = Field(description="Base URL of the app as it is now.")
    baseline_url: str | None = Field(default=None, description="Base URL where the original test passed.")
    risk_tier: Literal["low", "medium", "high"] = "medium"
    spec_name: str = Field(default="tests/app.spec.ts", pattern=r"^tests/[\w.-]+\.(spec|test)\.[cm]?[jt]s$")


@router.post("", include_in_schema=False)
def verify(request: VerifyRequest) -> dict:
    return run_and_verify(request.spec, request.patched, request.url, spec_name=request.spec_name,
                          baseline_url=request.baseline_url, risk_tier=request.risk_tier,
                          store=default_store())


@router.post("/run")
def verify_healer_run(req: VerifyRunRequest) -> dict[str, Any]:
    found = get_healer_run(req.healer_run_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"unknown healer_run_id {req.healer_run_id!r}")
    healer_run, patch_dir = found

    risk_tier = req.risk_tier or "medium"
    if risk_tier not in {"low", "medium", "high"}:
        raise HTTPException(status_code=400, detail=f"fix_gate risk_tier must be low, medium, or high (got {risk_tier!r})")

    before_path = patch_dir / "before.spec.ts"
    after_path = patch_dir / "after.spec.ts"
    if not before_path.is_file() or not after_path.is_file():
        raise HTTPException(status_code=404, detail=f"exported specs missing for {req.healer_run_id!r}")
    before_src = before_path.read_text(encoding="utf-8")
    after_src = after_path.read_text(encoding="utf-8")
    spec_name = f"tests/todomvc-{healer_run.app}.spec.ts"

    try:
        active_mutant = find_mutant(healer_run.step, healer_run.operator)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    op = OPERATORS_BY_ID[healer_run.operator]
    mutant_model = Mutant(
        app=healer_run.app,
        step=healer_run.step,
        operator=healer_run.operator,
        label=mutant_label(healer_run.operator),
        expected_cause=op.cause,
    )

    started = time.perf_counter()
    engine = get_engine()
    with MutantServer(0, active_mutant) as mutated, MutantServer(0, None) as clean:
        raw_result = run_and_verify(
            before_src,
            after_src,
            mutated.base_url,
            spec_name=spec_name,
            baseline_url=clean.base_url,
            risk_tier=risk_tier,
            engine=engine,
            store=None,
        )
    duration_ms = int((time.perf_counter() - started) * 1000)

    run_obj = verify_result_to_run(
        raw_result,
        spec_name=spec_name,
        healer_run=healer_run,
        diff=healer_run.diff,
        app=healer_run.app,
        mutant=mutant_model,
        trigger="ui",
        engine=engine,
        duration_ms=duration_ms,
    )
    run_obj, alert = attach_alert(run_obj)
    store = default_store()
    store.save_run(run_obj.model_dump())
    if alert is not None:
        store.save_alert(alert.model_dump())
    return run_obj.model_dump()


@router.get("/benchmark/latest")
def benchmark_latest() -> dict:
    if not REPORT.exists():
        raise HTTPException(status_code=404, detail="no healer benchmark report yet (make healer-bench)")
    return json.loads(REPORT.read_text(encoding="utf-8"))
