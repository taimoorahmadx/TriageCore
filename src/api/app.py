"""Run: .venv/bin/python -m uvicorn src.api.app:app --port 8000"""

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.alerts_routes import router as alerts_router
from src.api.ci_routes import router as ci_router
from src.api.healer_routes import router as healer_router
from src.api.qa_routes import get_engine
from src.api.qa_routes import router as qa_router
from src.api.runs_routes import router as runs_router
from src.api.schemas import CacheEntries, Health, Policy, PolicyDomain, Source
from src.api.verify_routes import router as verify_router
from src.ci.github import _github_token
from src.ci.webhooks import router as ci_webhook_router
from src.llm_cache import cache_entries, llm_mode

load_dotenv()
REPO_ROOT = Path(__file__).resolve().parents[2]

app = FastAPI(title="TriageCore API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/tests/dummy", StaticFiles(directory=str(REPO_ROOT / "tests" / "dummy")), name="dummy")
app.mount("/apps", StaticFiles(directory=str(REPO_ROOT / "tests" / "apps")), name="apps")
app.include_router(runs_router)
app.include_router(alerts_router)
app.include_router(qa_router)
app.include_router(healer_router)
app.include_router(ci_webhook_router)
app.include_router(ci_router)
app.include_router(verify_router)


DOMAIN_STATUS: dict[Source, str] = {
    "qa": "fitted (ADR 007)",
    "ci": "fitted, preliminary (E5)",
    "fix_gate": "fitted (ADR 008)",
}


@app.get("/api/policy")
def get_policy() -> dict:
    """Read-only loss tables, actions, and provenance from src/core/weights.yaml (Endpoint 13)."""
    weights = get_engine().weights
    domains: dict[Source, PolicyDomain] = {}
    for name in ("qa", "ci", "fix_gate"):
        spec = weights.domain(name)
        collapsed_loss: dict = {}
        for tier, actions_map in spec.loss.items():
            collapsed_loss[tier] = {}
            for action, hyp_costs in actions_map.items():
                per_cause: dict[str, float] = {}
                for h, cost in hyp_costs.items():
                    per_cause.setdefault(spec.cause(h), float(cost))
                collapsed_loss[tier][action] = per_cause
        actions = {
            act: sorted({spec.cause(h) for h in hyps})
            for act, hyps in spec.correct_under.items()
        }
        domains[name] = PolicyDomain(
            status=DOMAIN_STATUS[name],
            causes=list(spec.causes),
            actions=actions,
            loss=collapsed_loss,
            unknown_pattern_floor=spec.unknown_pattern_floor,
        )
    return Policy(domains=domains).model_dump()


def _chromium_installed() -> bool:
    candidates = [
        Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
        else None,
        Path.home() / ".cache" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
        if os.environ.get("LOCALAPPDATA")
        else None,
    ]
    for root in candidates:
        if root and root.is_dir() and any(root.glob("chromium-*")):
            return True
    return False


@app.get("/health")
def health_check() -> dict:
    load_dotenv()
    try:
        get_engine()
        engine_ok = True
    except Exception:  # noqa: BLE001
        engine_ok = False
    try:
        mode = llm_mode()
    except ValueError:
        mode = "live"
        engine_ok = False
    counts = cache_entries()
    return Health(
        ok=engine_ok,
        llm_mode=mode,
        groq_key=bool(os.environ.get("GROQ_API_KEY")),
        github_token=bool(_github_token()),
        slack_configured=bool(os.environ.get("TRIAGECORE_SLACK_WEBHOOK_URL")),
        webhook_secret=bool(os.environ.get("GITHUB_WEBHOOK_SECRET")),
        chromium=_chromium_installed(),
        cache_entries=CacheEntries(**counts),
    ).model_dump()


FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str):
    """Serve built Vite frontend from frontend/dist when present (`make demo`)."""
    if full_path.startswith(("api/", "apps/", "tests/")) or full_path in {"api", "health"}:
        raise HTTPException(status_code=404, detail="Not Found")
    if not FRONTEND_DIST.is_dir():
        raise HTTPException(status_code=404, detail="Frontend not built (run `make demo` or `cd frontend && npm run build`)")
    root = FRONTEND_DIST.resolve()
    candidate = (root / full_path).resolve() if full_path else (root / "index.html")
    if candidate.is_file() and (candidate == root or root in candidate.parents):
        return FileResponse(candidate)
    index = root / "index.html"
    if index.is_file():
        return FileResponse(index)
    raise HTTPException(status_code=404, detail="Frontend index.html missing")
