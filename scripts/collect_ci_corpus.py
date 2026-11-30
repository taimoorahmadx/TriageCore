#!/usr/bin/env python3
"""Collect public GitHub Actions failures for the human-verified CI corpus."""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

import yaml

from src.ci.github import (  # noqa: F401  (re-exported for tests and callers)
    GitHubError,
    _attempts,
    _commits,
    _failed_attempt_number,
    _get_json,
    _mask_secrets,
    _request,
    _run_log,
)
from src.ci.tracing import is_dependency_file
from src.ci.truncate import truncate_log

CORPUS_DIR = Path("tests/ci_corpus")
LABELS = ("flaky", "dependency", "bug", "infra")
SOURCES = ("mined", "lca", "bump", "injected")
INFRA_PATTERN = re.compile(
    r"(runner (?:lost|shutdown|unavailable)|hosted runner|service unavailable|"
    r"connection reset|network is unreachable|temporary failure in name resolution|"
    r"timed out|rate limit exceeded)",
    re.IGNORECASE,
)


def _is_dependency_path(path: str) -> bool:
    return is_dependency_file(path)


def _next_successful_run(owner: str, repo: str, run: dict[str, Any]) -> dict[str, Any] | None:
    workflow_id = run.get("workflow_id")
    branch = run.get("head_branch")
    if not workflow_id or not branch:
        return None
    response = _get_json(
        f"/repos/{owner}/{repo}/actions/workflows/{workflow_id}/runs",
        {"branch": branch, "status": "success", "per_page": 100},
    )
    later = [
        item
        for item in response.get("workflow_runs", [])
        if item.get("created_at", "") > run.get("created_at", "")
        and item.get("head_sha") != run.get("head_sha")
    ]
    return min(later, key=lambda item: item.get("created_at", "")) if later else None


def _next_fix_label(owner: str, repo: str, run: dict[str, Any]) -> str | None:
    success = _next_successful_run(owner, repo, run)
    if not success or not success.get("head_sha"):
        return None
    compare = _get_json(
        f"/repos/{owner}/{repo}/compare/{run['head_sha']}...{success['head_sha']}"
    )
    commits = compare.get("commits", [])
    if not commits:
        return None
    first_commit = _get_json(
        f"/repos/{owner}/{repo}/commits/{commits[0]['sha']}"
    )
    files = [item.get("filename", "") for item in first_commit.get("files", [])]
    if files and all(_is_dependency_path(path) for path in files):
        return "dependency"
    if any(not _is_dependency_path(path) for path in files):
        return "bug"
    return None


def _suggest_label(
    owner: str,
    repo: str,
    run: dict[str, Any],
    log: str,
    attempts: list[dict[str, Any]],
) -> str | None:
    failed_shas: set[str] = set()
    for attempt in attempts:
        sha = attempt.get("head_sha")
        if not sha:
            continue
        if attempt.get("conclusion") == "success" and sha in failed_shas:
            return "flaky"
        if attempt.get("conclusion") != "success":
            failed_shas.add(sha)
    if INFRA_PATTERN.search(log):
        return "infra"
    fix_label = _next_fix_label(owner, repo, run)
    if fix_label:
        return fix_label
    return None


def _case_dir_name(owner: str, repo: str, run_id: int) -> str:
    safe_repo = re.sub(r"[^A-Za-z0-9._-]", "-", f"{owner}-{repo}")
    return f"{safe_repo}-{run_id}"


def _collect_case(owner: str, repo: str, run: dict[str, Any], suggest: bool) -> Path:
    attempts = _attempts(owner, repo, run)
    failed_attempt = _failed_attempt_number(attempts)
    raw_log = _run_log(owner, repo, int(run["id"]), failed_attempt)
    masked_log = _mask_secrets(raw_log)
    truncated = truncate_log(masked_log)
    case = {
        "repo": f"{owner}/{repo}",
        "source": "mined",
        "run_id": int(run["id"]),
        "head_sha": run["head_sha"],
        "run_attempts": attempts,
        "commits": _commits(owner, repo, run["head_sha"]),
        "label": None,
        "label_source": None,
        "risk_tier": "medium",
    }
    if suggest:
        suggested = _suggest_label(owner, repo, run, masked_log, attempts)
        if suggested:
            case["suggested_label"] = suggested
    case_dir = CORPUS_DIR / _case_dir_name(owner, repo, int(run["id"]))
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "log.txt").write_text(truncated.text, encoding="utf-8")
    (case_dir / "case.yaml").write_text(
        yaml.safe_dump(case, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    return case_dir


def _verified_case(case_file: Path) -> dict[str, Any] | None:
    try:
        case = yaml.safe_load(case_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    if case.get("label") not in LABELS:
        return None
    if not case.get("label_source"):
        return None
    return case


def _write_readme() -> None:
    case_files = sorted(CORPUS_DIR.glob("*/case.yaml"))
    for path in case_files:
        text = path.read_text(encoding="utf-8")
        if not re.search(r"^source:", text, re.MULTILINE):
            text = re.sub(r"^(repo:.*)$", r"\1\nsource: mined", text, count=1, flags=re.MULTILINE)
            path.write_text(text, encoding="utf-8")
    all_cases = []
    for path in case_files:
        try:
            case = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        all_cases.append(case)
    verified = [case for path in case_files if (case := _verified_case(path)) is not None]
    counts = {label: sum(case.get("label") == label for case in verified) for label in LABELS}
    source_counts = {
        source: {
            "cases": sum(case.get("source", "mined") == source for case in all_cases),
            "reviewed": sum(
                case.get("source", "mined") == source and case in verified for case in all_cases
            ),
            **{
                label: sum(
                    case.get("source", "mined") == source and case.get("label") == label
                    and case in verified for case in all_cases
                )
                for label in LABELS
            },
        }
        for source in SOURCES
    }
    repos = set()
    for case in all_cases:
        if case.get("repo"):
            repos.add(str(case["repo"]))
    source_rows = "\n".join(
        "| `{}` | {} | {} | {} | {} | {} | {} |".format(
            source,
            source_counts[source]["cases"],
            source_counts[source]["reviewed"],
            *(source_counts[source][label] for label in LABELS),
        )
        for source in SOURCES
    )
    repos = sorted(repos)
    source_list = "\n".join(f"- `{repo}`" for repo in repos) or "- No labeled cases yet."
    label_counts = "\n".join(f"| `{label}` | {counts[label]} |" for label in LABELS)
    readme = f"""# CI failure corpus

This directory contains public GitHub Actions failure logs collected by
`scripts/collect_ci_corpus.py`. Logs are truncated through `src/ci/truncate.py` and common token
patterns are masked before they are written. Workflow logs may still contain identifying project
content; review each saved case before distribution.

## Sources

{source_list}

Logs are public GitHub artifacts fetched from their respective public repositories. Repository
licences vary; consult each source repository's licence and follow its terms when reusing code or
log content. This corpus stores failure logs and run metadata for research and evaluation, not source
code.

## Labels

Heuristic output, when present, is written to `suggested_label` only. It is not ground truth. A human
reviewer must set `label` and provide a one-line `label_source`. Cases missing either field are
excluded from evaluation.

| Reviewed label | Count |
|---|---:|
{label_counts}
| **Total verified** | **{len(verified)}** |

## Cases by source

| Source | Cases | Reviewed | flaky | dependency | bug | infra |
|---|---:|---:|---:|---:|---:|---:|
{source_rows}

Counts are regenerated whenever the collector runs and include only cases with both a reviewed
label and its evidence source.
"""
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    (CORPUS_DIR / "README.md").write_text(readme, encoding="utf-8")


def collect(owner_repo: str, max_runs: int, suggest: bool) -> int:
    if "/" not in owner_repo:
        raise ValueError("repository must be in owner/repo form")
    owner, repo = owner_repo.split("/", 1)
    if not owner or not repo or "/" in repo:
        raise ValueError("repository must be in owner/repo form")
    if max_runs < 1:
        raise ValueError("--max-runs must be positive")

    page = 1
    processed = 0
    saved = 0
    while processed < max_runs:
        page_size = min(100, max_runs - processed)
        response = _get_json(
            f"/repos/{owner}/{repo}/actions/runs",
            {"status": "failure", "per_page": page_size, "page": page},
        )
        runs = response.get("workflow_runs", [])
        if not runs:
            break
        for run in runs:
            if processed >= max_runs:
                break
            processed += 1
            case_dir = CORPUS_DIR / _case_dir_name(owner, repo, int(run["id"]))
            if (case_dir / "case.yaml").exists():
                print(f"Already collected run {run['id']}; skipping")
                continue
            try:
                case_dir = _collect_case(owner, repo, run, suggest)
            except (GitHubError, KeyError, ValueError, zipfile.BadZipFile) as exc:
                print(f"Skipping run {run.get('id', 'unknown')}: {exc}", file=sys.stderr)
                continue
            saved += 1
            print(f"Saved {case_dir}")
        page += 1
    _write_readme()
    print(f"Collected {saved} case(s); {processed} failed run(s) examined.")
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("owner_repo", help="public GitHub repository in owner/repo form")
    parser.add_argument("--max-runs", type=int, default=30, help="maximum failed runs to examine")
    parser.add_argument(
        "--suggest-labels",
        action="store_true",
        help="write a non-binding suggested_label when the log supports a heuristic",
    )
    args = parser.parse_args()
    try:
        collect(args.owner_repo, args.max_runs, args.suggest_labels)
    except (GitHubError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
