"""HTTP routes for the fix gate (ADR 008), mounted in src/api/app.py.

POST /api/verify                 judge a proposed fix to a failing Playwright test
GET  /api/verify/benchmark/latest  healer masking benchmark report (src/eval/healer_bench.py)

The patched test is run against the URL it is given, like the QA flow runner: run the API on
localhost or behind the API token, never open to the internet. Handlers are plain ``def``
because Playwright runs as a subprocess and the call blocks.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.agents.fix_gate import run_and_verify
from src.db.store import default_store

router = APIRouter(prefix="/api/verify", tags=["verify"])
REPORT = Path(__file__).resolve().parents[2] / "results" / "healer_bench" / "report.json"


class VerifyRequest(BaseModel):
    spec: str = Field(description="The Playwright test before the fix (file contents).")
    patched: str = Field(description="The test after the proposed fix (file contents).")
    url: str = Field(description="Base URL of the app as it is now.")
    baseline_url: str | None = Field(default=None, description="Base URL where the original test passed.")
    risk_tier: Literal["low", "medium", "high"] = "medium"
    spec_name: str = Field(default="tests/app.spec.ts", pattern=r"^tests/[\w.-]+\.(spec|test)\.[cm]?[jt]s$")


@router.post("")
def verify(request: VerifyRequest) -> dict:
    return run_and_verify(request.spec, request.patched, request.url, spec_name=request.spec_name,
                          baseline_url=request.baseline_url, risk_tier=request.risk_tier,
                          store=default_store())


@router.get("/benchmark/latest")
def benchmark_latest() -> dict:
    if not REPORT.exists():
        raise HTTPException(status_code=404, detail="no healer benchmark report yet (make healer-bench)")
    return json.loads(REPORT.read_text(encoding="utf-8"))
