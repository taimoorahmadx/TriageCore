"""GitHub Actions webhook intake and background triage (Endpoint 10, S9)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse

from src.agents.ci_pipeline import CI_CORPUS_DIR, load_cases, run_case
from src.api.adapters import attach_alert, ci_result_to_run
from src.api.alerts_routes import deliver_slack_alert, slack_webhook_url
from src.api.qa_routes import get_engine
from src.ci.facts import GroqFactExtractor
from src.ci.github import GitHubError, fetch_failed_run
from src.db.store import default_store
from src.llm_cache import DEFAULT_CI_FACTS_CACHE, CachingFactExtractor, llm_mode

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ci", tags=["ci"])


def _find_cached_corpus_case(repo: str, gh_run_id: int) -> dict[str, Any] | None:
    """Match a webhook payload to a local corpus case when already cached (enables offline replay)."""
    target_repo = repo.lower()
    for case in load_cases(CI_CORPUS_DIR):
        if str(case.get("repo") or "").lower() == target_repo and str(case.get("run_id") or "") == str(gh_run_id):
            case["source_type"] = "historical_github_actions"
            return case
    return None


def process_webhook_job(job_id: int, payload: dict[str, Any], triage_run_id: str) -> dict[str, Any]:
    """Triage a stored webhook job in the background -> Run(trigger='webhook') -> optional Slack alert."""
    store = default_store()
    workflow_run = payload.get("workflow_run") or {}
    repo = str((payload.get("repository") or {}).get("full_name") or "")
    gh_run_id = int(workflow_run["id"])
    html_url = str(workflow_run.get("html_url") or f"https://github.com/{repo}/actions/runs/{gh_run_id}")

    try:
        case = _find_cached_corpus_case(repo, gh_run_id)
        if case is None:
            case = fetch_failed_run(html_url)
        else:
            case = {
                **case,
                "url": html_url,
                "workflow": workflow_run.get("name") or case.get("workflow"),
                "branch": workflow_run.get("head_branch") or case.get("branch"),
                "head_sha": workflow_run.get("head_sha") or case.get("head_sha"),
            }
        mode = llm_mode()
        extractor = CachingFactExtractor(
            None if mode == "replay" else GroqFactExtractor(),
            DEFAULT_CI_FACTS_CACHE,
            mode=mode,
            prefer_cache=True,
        )
        raw_result = run_case(case, get_engine(), extractor, store)
        raw_result.update({k: case.get(k) for k in ("url", "workflow", "branch", "head_sha") if case.get(k)})
        run_obj = ci_result_to_run(raw_result, case=case, trigger="webhook", run_id=triage_run_id)
        run_obj, alert = attach_alert(run_obj)
        store.save_run(run_obj.model_dump())
        if alert is not None:
            store.save_alert(alert.model_dump())
            if slack_webhook_url():
                try:
                    deliver_slack_alert(alert.id, store)
                except Exception:  # noqa: BLE001 - Slack failure must never lose the triaged run
                    logger.warning("Slack delivery failed for webhook alert %s", alert.id)
        store.update_ci_job_state(job_id, "done")
        return run_obj.model_dump()
    except (GitHubError, Exception) as exc:  # noqa: BLE001 - fail-safe escalate (AGENTS rule 5)
        logger.exception("Webhook job %s failed", job_id)
        fail_raw = {
            "case_id": f"{repo}#{gh_run_id}",
            "repo": repo,
            "run_id": gh_run_id,
            "url": html_url,
            "workflow": workflow_run.get("name"),
            "branch": workflow_run.get("head_branch"),
            "head_sha": workflow_run.get("head_sha"),
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "recommended_action": "escalate",
            "duration_ms": 0,
        }
        run_obj = ci_result_to_run(fail_raw, trigger="webhook", run_id=triage_run_id)
        run_obj, alert = attach_alert(run_obj)
        store.save_run(run_obj.model_dump())
        if alert is not None:
            store.save_alert(alert.model_dump())
        store.update_ci_job_state(job_id, "failed")
        return run_obj.model_dump()


@router.post("/webhook")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> JSONResponse:
    body = await request.body()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    if not secret:
        return JSONResponse({"detail": "webhook secret not configured"}, status_code=503)

    supplied_signature = request.headers.get("X-Hub-Signature-256", "")
    expected_signature = "sha256=" + hmac.new(
        secret.encode(), body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        return JSONResponse({"detail": "invalid signature"}, status_code=401)

    try:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("webhook payload must be an object")
        event = request.headers.get("X-GitHub-Event")
        if not event:
            return JSONResponse({"detail": "missing event header"}, status_code=400)

        workflow_run = payload.get("workflow_run")
        if event != "workflow_run":
            return JSONResponse(
                {"accepted": False, "reason": "unsupported event"}, status_code=202
            )
        if not isinstance(workflow_run, dict):
            workflow_run = {}
        if payload.get("action") != "completed":
            return JSONResponse(
                {"accepted": False, "reason": "workflow run is not completed"},
                status_code=202,
            )
        if workflow_run.get("conclusion") != "failure":
            return JSONResponse(
                {"accepted": False, "reason": "workflow run did not fail"},
                status_code=202,
            )

        repository = payload.get("repository")
        delivery_id = request.headers.get("X-GitHub-Delivery")
        run_id = workflow_run.get("id")
        head_sha = workflow_run.get("head_sha")
        repo = repository.get("full_name") if isinstance(repository, dict) else None
        if not all((run_id, head_sha, repo, delivery_id)):
            return JSONResponse({"detail": "missing required webhook fields"}, status_code=400)

        job_id = default_store().save_ci_job(
            {
                "delivery_id": delivery_id,
                "repo": repo,
                "run_id": int(run_id),
                "head_sha": head_sha,
                "payload": payload,
                "state": "pending",
            }
        )
        triage_run_id = str(uuid4())
        if background_tasks is not None:
            background_tasks.add_task(process_webhook_job, job_id, payload, triage_run_id)
        return JSONResponse(
            {
                "accepted": True,
                "run_id": int(run_id),
                "job_id": job_id,
                "triage_run_id": triage_run_id,
            },
            status_code=202,
        )
    except Exception:
        logger.exception("Rejected malformed GitHub webhook")
        return JSONResponse({"detail": "invalid webhook payload"}, status_code=400)
