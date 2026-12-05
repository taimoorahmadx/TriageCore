"""HTTP routes for recorded real healer runs exported in S3 (Endpoint 5, S5)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query

from src.api.schemas import HealerRun

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALER_BENCH_DIR = REPO_ROOT / "results" / "healer_bench"
DEFAULT_HEALER_DIR = "opencode__openrouter_nvidia_nemotron-3-ultra-550b-a55b_free"
HEALER_LABEL = "Playwright healer via opencode · nemotron-3-ultra (free)"
PATCHES_DIR = HEALER_BENCH_DIR / "patches"

router = APIRouter(prefix="/api/healer", tags=["healer"])


def _recorded_at_iso(path: Path) -> str:
    ts = path.stat().st_mtime if path.exists() else 0.0
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_healer_runs(
    *,
    app: str | None = None,
    outcome: str | None = None,
    bench_dir: Path = HEALER_BENCH_DIR,
) -> list[HealerRun]:
    runs_file = bench_dir / DEFAULT_HEALER_DIR / "runs.jsonl"
    patches_root = bench_dir / "patches"
    if not runs_file.is_file() or not patches_root.is_dir():
        return []
    recorded_at = _recorded_at_iso(runs_file)
    items: list[HealerRun] = []
    for line in runs_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        run_id = str(row["id"]).replace("/", "__")
        patch_file = patches_root / run_id / "patch.diff"
        if not patch_file.is_file():
            continue
        if app and row.get("app") != app:
            continue
        if outcome and row.get("outcome") != outcome:
            continue
        items.append(
            HealerRun(
                id=run_id,
                healer=HEALER_LABEL,
                app=str(row["app"]),
                step=str(row["step"]),
                operator=str(row["operator"]),
                split=row["split"],
                patch_category=str(row.get("patch_category") or "none"),
                diff=patch_file.read_text(encoding="utf-8"),
                recorded_at=recorded_at,
                benchmark_outcome=row["outcome"],
            )
        )
    return items


def get_healer_run(
    healer_run_id: str,
    *,
    bench_dir: Path = HEALER_BENCH_DIR,
) -> tuple[HealerRun, Path] | None:
    for item in load_healer_runs(bench_dir=bench_dir):
        if item.id == healer_run_id:
            return item, bench_dir / "patches" / item.id
    return None


@router.get("/runs")
def list_healer_runs(
    app: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return [
        item.model_dump()
        for item in load_healer_runs(app=app or None, outcome=outcome or None)
    ]
