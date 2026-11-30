"""GitHub REST API access for CI triage: run attempts, failed-job logs and recent commits.

Shared by the live `triagecore ci <run URL>` command and scripts/collect_ci_corpus.py.
Needs GITHUB_TOKEN (GitHub serves Actions logs only to authenticated requests).
"""

from __future__ import annotations

import http.client
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

API_ROOT = "https://api.github.com"
SECRET_PATTERNS = (
    re.compile(
        r"https?://[^\s\]\)\"']*(?:\?|&)(?:[^#\s\]\)\"']*&)?"
        r"(?:sig|token|signature)=[^&#\s\]\)\"']+(?:&[^#\s\]\)\"']*)?",
        re.IGNORECASE,
    ),
    re.compile(r"ghp_[A-Za-z0-9]+"),
    re.compile(r"gsk_[A-Za-z0-9]+"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"Bearer\s+\S+", re.IGNORECASE),
)

class GitHubError(RuntimeError):
    """An HTTP or response error from the GitHub REST API."""


def _http_error_message(error: urllib.error.HTTPError) -> str:
    try:
        response = json.loads(error.read())
    except (UnicodeDecodeError, json.JSONDecodeError):
        return f"GitHub returned HTTP {error.code}"
    message = response.get("message") if isinstance(response, dict) else None
    if not isinstance(message, str) or not message:
        return f"GitHub returned HTTP {error.code}"
    return f"GitHub returned HTTP {error.code}: {_mask_secrets(message)}"


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward GitHub credentials to a redirected log-storage host."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        redirected = super().redirect_request(request, fp, code, message, headers, new_url)
        if redirected and urllib.parse.urlparse(request.full_url).netloc != urllib.parse.urlparse(new_url).netloc:
            redirected.remove_header("Authorization")
            redirected.remove_header("Proxy-Authorization")
        return redirected


_URL_OPENER = urllib.request.build_opener(_SafeRedirectHandler())


def _github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    env_file = Path(".env")
    if not env_file.is_file():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if entry.startswith("export "):
            entry = entry[7:].lstrip()
        key, separator, value = entry.partition("=")
        if separator and key.strip() == "GITHUB_TOKEN":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value or None
    return None


def _request(url: str, *, binary: bool = False, authenticated: bool = True) -> bytes:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "User-Agent": "TriageCore-CI-Corpus-Collector",
    }
    token = _github_token() if authenticated else None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with _URL_OPENER.open(request, timeout=30) as response:
            content = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and "Authorization" in headers:
            raise GitHubError("GitHub rejected the configured GITHUB_TOKEN (HTTP 401)") from None
        raise GitHubError(
            f"{_http_error_message(exc)} for {url.split('?')[0]}"
        ) from None
    except TimeoutError:
        raise GitHubError("GitHub request timed out") from None
    except (http.client.IncompleteRead, ConnectionError):
        raise GitHubError("GitHub response was interrupted") from None
    except urllib.error.URLError as exc:
        raise GitHubError(f"Could not reach GitHub: {exc.reason}") from None
    if not binary:
        try:
            json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GitHubError("GitHub returned an invalid JSON response") from None
    return content


def _get_json(path: str, params: dict[str, Any] | None = None) -> Any:
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    return json.loads(_request(f"{API_ROOT}{path}{query}"))


def _normalise_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _failed_job_logs(archive: bytes, jobs: list[dict[str, Any]]) -> str:
    failed_jobs = [
        job for job in jobs if job.get("conclusion") in {"failure", "timed_out", "cancelled"}
    ]
    if not failed_jobs:
        raise GitHubError("No failed job was available for the failed workflow attempt")

    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        members = [item for item in bundle.infolist() if not item.is_dir()]
        selected: list[zipfile.ZipInfo] = []
        for job in failed_jobs:
            job_name = _normalise_name(str(job.get("name", "")))
            job_id = str(job.get("id", ""))
            # GitHub stores each job's full log as a top-level "<n>_<job name>.txt"; the folder
            # "<job name>/" holds per-step files and a short runner header (system.txt) that every
            # job has, failed or not. Prefer the full log; fall back to the folder's step files.
            full, steps = [], []
            for item in members:
                parts = item.filename.replace("\\", "/").split("/")
                if len(parts) == 1:
                    stem = re.sub(r"^\d+_", "", parts[0]).removesuffix(".txt")
                    if (job_name and _normalise_name(stem) == job_name) or job_id == stem:
                        full.append(item)
                elif (job_name and _normalise_name(parts[0]) == job_name) or job_id in parts:
                    if not parts[-1].endswith("system.txt"):
                        steps.append(item)
            for item in full or steps:
                if item not in selected:
                    selected.append(item)
        if not selected:
            raise GitHubError("Could not match failed jobs to their logs in the run log archive")
        chunks = []
        for item in sorted(selected, key=lambda member: member.filename):
            contents = bundle.read(item).decode("utf-8", errors="replace")
            chunks.append(f"===== {item.filename} =====\n{contents}")
        return "\n".join(chunks)


def _attempts(owner: str, repo: str, run: dict[str, Any]) -> list[dict[str, Any]]:
    run_id = run["id"]
    count = int(run.get("run_attempt", 1))
    attempts = []
    for number in range(1, count + 1):
        details = _get_json(f"/repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{number}")
        attempts.append(
            {
                "attempt": number,
                "head_sha": details.get("head_sha", run.get("head_sha")),
                "conclusion": details.get("conclusion"),
            }
        )
    return attempts


def _failed_attempt_number(attempts: list[dict[str, Any]]) -> int:
    failed = [
        attempt["attempt"]
        for attempt in attempts
        if attempt.get("conclusion") in {"failure", "timed_out", "cancelled"}
    ]
    if not failed:
        raise GitHubError("No failed workflow attempt was found")
    return failed[-1]


def _run_log(owner: str, repo: str, run_id: int, attempt: int) -> str:
    jobs_response = _get_json(
        f"/repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs",
        {"per_page": 100},
    )
    archive = _request(
        f"{API_ROOT}/repos/{owner}/{repo}/actions/runs/{run_id}/logs",
        binary=True,
    )
    return _failed_job_logs(archive, jobs_response.get("jobs", []))


def _commits(owner: str, repo: str, head_sha: str) -> list[dict[str, Any]]:
    response = _get_json(
        f"/repos/{owner}/{repo}/commits",
        {"sha": head_sha, "per_page": 10},
    )
    def commit_record(listed_commit: dict[str, Any]) -> dict[str, Any]:
        commit = _get_json(f"/repos/{owner}/{repo}/commits/{listed_commit['sha']}")
        author = commit.get("author") or {}
        commit_data = commit.get("commit") or {}
        return {
            "sha": commit["sha"],
            "author": author.get("login") or (commit_data.get("author") or {}).get("name", "unknown"),
            "files": [item["filename"] for item in commit.get("files", [])],
        }

    with ThreadPoolExecutor(max_workers=8) as executor:
        return list(executor.map(commit_record, response[:10]))


def _mask_secrets(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text




RUN_URL = re.compile(r"github\.com/([^/\s]+)/([^/\s]+)/actions/runs/(\d+)(?:/attempts/(\d+))?")


def parse_run_url(url: str) -> tuple[str, str, int, int | None]:
    """owner, repo, run id and optional attempt from a GitHub Actions run URL."""
    match = RUN_URL.search(url)
    if not match:
        raise ValueError("expected a GitHub Actions run URL like https://github.com/OWNER/REPO/actions/runs/123")
    owner, repo, run_id, attempt = match.groups()
    return owner, repo, int(run_id), int(attempt) if attempt else None


def fetch_failed_run(url: str) -> dict[str, Any]:
    """Everything the CI pipeline needs about one failed run, in the corpus case format."""
    owner, repo, run_id, attempt = parse_run_url(url)
    run = _get_json(f"/repos/{owner}/{repo}/actions/runs/{run_id}")
    attempts = _attempts(owner, repo, run)
    failed = attempt or _failed_attempt_number(attempts)
    return {
        "id": f"{owner}/{repo}#{run_id}",
        "repo": f"{owner}/{repo}",
        "run_id": run_id,
        "url": run.get("html_url", url),
        "workflow": run.get("name"),
        "branch": run.get("head_branch"),
        "head_sha": run.get("head_sha"),
        "run_attempts": attempts,
        "commits": _commits(owner, repo, run["head_sha"]),
        "log": _mask_secrets(_run_log(owner, repo, run_id, failed)),
        "risk_tier": "default",
    }
