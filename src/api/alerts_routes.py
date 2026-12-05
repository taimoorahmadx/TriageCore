"""HTTP routes and Slack delivery helper for Alerts (Endpoints 11-12, S8)."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException

from src.api.schemas import Alert, AlertSendRequest
from src.db.store import SqliteStore, default_store

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


def slack_webhook_url() -> str | None:
    load_dotenv()
    url = (os.environ.get("TRIAGECORE_SLACK_WEBHOOK_URL") or "").strip()
    return url or None


def post_slack_webhook(webhook_url: str, slack_payload: dict[str, Any], timeout_s: float = 10.0) -> None:
    """POST a Slack Block Kit payload to an Incoming Webhook URL (never logs the URL)."""
    body = json.dumps(slack_payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "TriageCore/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 - user-configured webhook
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise RuntimeError(f"Slack webhook returned HTTP {status}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Slack webhook returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Slack webhook unreachable: {type(exc).__name__}") from None


def deliver_slack_alert(alert_id: str, store: SqliteStore | None = None) -> dict[str, Any]:
    """Send stored alert to Slack and persist the sent timestamp on both Alert and Run."""
    db = store or default_store()
    raw = db.get_alert(alert_id)
    if raw is None:
        raise KeyError(f"unknown alert id {alert_id!r}")
    webhook = slack_webhook_url()
    if not webhook:
        raise LookupError("Slack webhook is not configured (set TRIAGECORE_SLACK_WEBHOOK_URL)")

    alert = Alert.model_validate(raw)
    post_slack_webhook(webhook, alert.slack.model_dump())

    sent_at = datetime.now(timezone.utc).isoformat()
    sent_entry = {"channel": "slack", "at": sent_at}
    updated = alert.model_dump()
    updated["sent"] = [*updated.get("sent", []), sent_entry]
    db.save_alert(updated)

    run = db.get_run(alert.run_id)
    if run is not None and isinstance(run.get("alert"), dict):
        run["alert"]["sent"] = updated["sent"]
        db.save_run(run)
    return updated


@router.get("/{alert_id}")
def get_alert(alert_id: str) -> dict[str, Any]:
    alert = default_store().get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail=f"unknown alert id {alert_id!r}")
    return alert


@router.post("/{alert_id}/send")
def send_alert(alert_id: str, req: AlertSendRequest) -> dict[str, Any]:
    if req.channel != "slack":
        raise HTTPException(status_code=400, detail=f"unsupported alert channel {req.channel!r}")
    try:
        return deliver_slack_alert(alert_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
