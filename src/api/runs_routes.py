"""HTTP routes for the unified Run inbox and detail views (Endpoints 1-2, S5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from src.db.store import default_store

router = APIRouter(prefix="/api/runs", tags=["runs"])
VALID_SOURCES = {"qa", "ci", "fix_gate"}


@router.get("")
def list_runs(
    source: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[dict[str, Any]]:
    if source is not None and source != "":
        if source not in VALID_SOURCES:
            raise HTTPException(
                status_code=400,
                detail=f"unknown source {source!r}; expected one of {sorted(VALID_SOURCES)}",
            )
        src_filter: str | None = source
    else:
        src_filter = None
    return default_store().list_runs(limit=limit, source=src_filter, summary=True)


@router.get("/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = default_store().get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"unknown run id {run_id!r}")
    return run
