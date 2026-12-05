#!/usr/bin/env python3
"""Sign and replay a stored GitHub `workflow_run` webhook payload into /api/ci/webhook (S9).

    python scripts/replay_webhook.py tests/fixtures/webhooks/demo_workflow_run.json
    python scripts/replay_webhook.py --url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PAYLOAD = REPO_ROOT / "tests" / "fixtures" / "webhooks" / "demo_workflow_run.json"


def sign_payload(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("payload", nargs="?", type=Path, default=DEFAULT_PAYLOAD, help="path to workflow_run JSON")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="TriageCore API base URL")
    parser.add_argument("--wait", type=float, default=15.0, help="seconds to poll for the triaged Run")
    args = parser.parse_args(argv)

    load_dotenv()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    if not secret:
        print("error: GITHUB_WEBHOOK_SECRET is not set (add it to .env)", file=sys.stderr)
        return 2
    if not args.payload.is_file():
        print(f"error: payload file not found: {args.payload}", file=sys.stderr)
        return 2

    body = args.payload.read_bytes()
    base = args.url.rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "workflow_run",
        "X-GitHub-Delivery": f"replay-{uuid4()}",
        "X-Hub-Signature-256": sign_payload(body, secret),
    }
    req = urllib.request.Request(f"{base}/api/ci/webhook", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - local demo API
            accepted = json.loads(resp.read().decode("utf-8"))
            print(f"POST /api/ci/webhook -> {resp.status}: {accepted}")
    except urllib.error.HTTPError as exc:
        print(f"webhook failed: HTTP {exc.code} {exc.read().decode('utf-8', errors='replace')}", file=sys.stderr)
        return 1

    triage_run_id = accepted.get("triage_run_id")
    if not triage_run_id:
        return 0

    deadline = time.monotonic() + args.wait
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/api/runs/{triage_run_id}", timeout=10) as resp:  # noqa: S310
                run = json.loads(resp.read().decode("utf-8"))
                dec = (run.get("decisions") or [{}])[0]
                alert = run.get("alert") or {}
                print(
                    f"Run ready: id={run['id']} trigger={run['trigger']} outcome={run['outcome']} "
                    f"classification={dec.get('classification')} action={dec.get('recommended_action')} "
                    f"confidence={dec.get('confidence_score')}% alert={alert.get('id')} sent={alert.get('sent')}"
                )
                return 0
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                print(f"poll error: HTTP {exc.code}", file=sys.stderr)
                return 1
        time.sleep(0.4)

    print(f"timed out waiting for Run {triage_run_id}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
