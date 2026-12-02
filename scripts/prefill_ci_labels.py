"""Pre-fill suggested labels for the CI relabel review sheet, then apply human-confirmed labels.

The suggestions come from fixed, written-down rules over GitHub data (no LLM), so they do not
depend on the system being evaluated. They are suggestions only: a case's label changes only when a
human fills `new_label`, `new_label_source` and `reviewer` in the sheet and runs `apply`.

Rules, checked in the order R1, R2, R6, R5, R4, R3 (first that fires wins; any disagreement
lowers the confidence to low, agreement raises medium to high):
  R1 flaky      the same commit (same workflow) later passed: a rerun attempt or a new run.
  R2 infra      failed step or error lines show runner, network, disk, quota or rate-limit trouble.
  R3 diff       the next passing run of the same workflow on the same branch is at most 5 commits
                later; files changed in between: only dependency manifests/lockfiles -> dependency,
                only CI workflow files -> infra (low), any other file -> bug.
  R4 lint       failed step is lint, format, type check or pre-commit -> bug (owner decision pending).
  R5 policy     failed step is a PR-policy check (title, labels, changelog, CLA) -> bug (owner
                decision pending; may instead be excluded).
  R6 dependabot Dependabot's own updater failed -> dependency (low).

    python scripts/prefill_ci_labels.py            # query GitHub, write suggestions into the sheet
    python scripts/prefill_ci_labels.py apply      # copy human-confirmed labels into case.yaml
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from src.ci.github import GitHubError, _get_json  # noqa: E402

CORPUS = REPO_ROOT / "tests" / "ci_corpus"
SHEET = REPO_ROOT / "results" / "ci_relabel_review.csv"
EVIDENCE = REPO_ROOT / "results" / "ci_relabel_evidence.json"
LABELS = {"bug", "dependency", "flaky", "infra"}
HUMAN_COLUMNS = ["new_label", "new_label_source", "reviewer"]
SUGGESTION_COLUMNS = ["suggested_label", "suggestion_confidence", "suggested_rule", "evidence", "fix_compare_url"]
MAX_FIX_COMMITS = 5

INFRA_RE = re.compile(
    r"lost communication|runner .*(offline|shutdown|lost)|no space left|out of memory|oom|"
    r"rate limit|api rate|quota|econnreset|etimedout|connection (reset|refused|timed out)|"
    r"could not resolve host|temporary failure in name resolution|\b50[234]\b|service unavailable|"
    r"the operation was canceled|exceeded the maximum execution time|waiting for a runner",
    re.I,
)
LINT_RE = re.compile(
    r"\blint|ruff|flake8|pylint|eslint|oxlint|prettier|black|isort|mypy|pyright|typecheck|type check|"
    r"tsc\b|clippy|rustfmt|gofmt|pre-commit|ast-grep|format|codespell|check-dist",
    re.I,
)
POLICY_RE = re.compile(
    r"pr title|semantic|conventional commit|label|changelog|news entry|\bcla\b|contributor license|"
    r"dco|sign-?off|pull request policy|pr policy|\breview\b|\bapproval\b|pr template|pr body|milestone",
    re.I,
)
DEPENDABOT_RE = re.compile(r"dependabot", re.I)
MANIFEST_RE = re.compile(
    r"(^|/)(package(-lock)?\.json|yarn\.lock|pnpm-lock\.yaml|npm-shrinkwrap\.json|bun\.lockb?|"
    r"requirements[^/]*\.(txt|in)|constraints[^/]*\.txt|pyproject\.toml|poetry\.lock|uv\.lock|"
    r"Pipfile(\.lock)?|setup\.cfg|Cargo\.(toml|lock)|go\.(mod|sum)|Gemfile(\.lock)?|"
    r"composer\.(json|lock)|pom\.xml|build\.gradle(\.kts)?|gradle\.lockfile|\.github/dependabot\.ya?ml)$"
)
WORKFLOW_RE = re.compile(r"^\.github/(workflows|actions)/")
DOCS_RE = re.compile(r"(\.(md|rst|txt)$|(^|/)(docs?|Misc/NEWS\.d|changelog\.d|news)/)", re.I)


def _when(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def same_sha_passed(owner: str, repo: str, run: dict[str, Any], case: dict[str, Any]) -> str | None:
    """R1: the failing commit passed later in the same workflow (rerun attempt or new run)."""
    for attempt in case.get("run_attempts") or []:
        if attempt.get("conclusion") == "success" and attempt.get("head_sha") == run["head_sha"]:
            return f"attempt {attempt['attempt']} of the same run passed on the same commit"
    runs = _get_json(f"/repos/{owner}/{repo}/actions/runs", {"head_sha": run["head_sha"], "per_page": 100})
    for other in runs.get("workflow_runs", []):
        if (other["workflow_id"] == run["workflow_id"] and other["id"] != run["id"]
                and other.get("conclusion") == "success"):
            return f"run {other['id']} of the same workflow passed on the same commit ({other['html_url']})"
    return None


def next_passing_run(owner: str, repo: str, run: dict[str, Any]) -> dict[str, Any] | None:
    start = _when(run["created_at"])
    window = f"{start.isoformat().replace('+00:00', 'Z')}..{(start + timedelta(days=30)).date()}"
    params = {"branch": run["head_branch"], "status": "success", "created": window, "per_page": 100}
    found: list[dict[str, Any]] = []
    for page in range(1, 6):
        data = _get_json(f"/repos/{owner}/{repo}/actions/workflows/{run['workflow_id']}/runs",
                         {**params, "page": page})
        batch = data.get("workflow_runs", [])
        found += [r for r in batch if _when(r["created_at"]) > start and r["head_sha"] != run["head_sha"]]
        if len(batch) < 100:
            break
    return min(found, key=lambda r: r["created_at"]) if found else None


def fix_diff(owner: str, repo: str, run: dict[str, Any]) -> tuple[str | None, str, str, str]:
    """R3: label, confidence, evidence and compare URL from the fix between failing and passing commit."""
    fix = next_passing_run(owner, repo, run)
    if not fix:
        return None, "", "no later passing run of this workflow on this branch within 30 days", ""
    compare_url = f"https://github.com/{owner}/{repo}/compare/{run['head_sha'][:12]}...{fix['head_sha'][:12]}"
    cmp = _get_json(f"/repos/{owner}/{repo}/compare/{run['head_sha']}...{fix['head_sha']}")
    commits = cmp.get("total_commits", 0)
    files = [f["filename"] for f in cmp.get("files", [])]
    if cmp.get("status") not in {"ahead"}:
        return None, "", f"next pass is not a descendant (compare status {cmp.get('status')})", compare_url
    if commits > MAX_FIX_COMMITS:
        return None, "", f"next pass is {commits} commits later; fix not isolated", compare_url
    if not files:
        return None, "", "next pass changed no files", compare_url
    shown = ", ".join(files[:6]) + (f" (+{len(files) - 6} more)" if len(files) > 6 else "")
    note = f"next pass {commits} commit(s) later changed: {shown}"
    if all(MANIFEST_RE.search(f) for f in files):
        return "dependency", "high", note, compare_url
    if all(DOCS_RE.search(f) for f in files):
        return "bug", "low", note + " (docs/changelog only: likely a policy fix)", compare_url
    if all(WORKFLOW_RE.search(f) for f in files):
        return "infra", "low", note + " (CI config only)", compare_url
    return "bug", "medium", note, compare_url


def suggest(row: dict[str, str], case: dict[str, Any]) -> dict[str, Any]:
    owner, repo = case["repo"].split("/")
    run = _get_json(f"/repos/{owner}/{repo}/actions/runs/{case['run_id']}")
    steps, errors = row.get("failed_steps", ""), row.get("last_error_lines", "")
    evidence: list[str] = []
    votes: list[tuple[str, str, str]] = []  # (label, confidence, rule)

    flaky = same_sha_passed(owner, repo, run, case)
    if flaky:
        votes.append(("flaky", "high", "R1 flaky"))
        evidence.append(flaky)
    if INFRA_RE.search(steps + " " + errors):
        votes.append(("infra", "medium", "R2 infra"))
        evidence.append("log shows runner/network/quota trouble")
    if DEPENDABOT_RE.search(steps):
        votes.append(("dependency", "low", "R6 dependabot"))
        evidence.append("Dependabot's own updater failed")
    elif POLICY_RE.search(steps):
        votes.append(("bug", "low", "R5 policy (owner decision pending)"))
        evidence.append("failed step is a PR-policy check")
    elif LINT_RE.search(steps):
        votes.append(("bug", "medium", "R4 lint (owner decision pending)"))
        evidence.append("failed step is lint/format/type check")

    label, conf, note, compare_url = fix_diff(owner, repo, run)
    evidence.append(note)
    if label:
        votes.append((label, conf, "R3 diff"))
    if not votes:
        return {"suggested_label": "", "suggestion_confidence": "none", "suggested_rule": "no rule fired",
                "evidence": "; ".join(evidence), "fix_compare_url": compare_url, "run": run}
    label, conf, rule = votes[0]
    others = {v[0] for v in votes[1:]}
    if others - {label}:
        conf = "low"
        rule += f" (conflicts with {', '.join(f'{v[2]}={v[0]}' for v in votes[1:] if v[0] != label)})"
    elif others and conf == "medium":
        conf = "high"
        rule += " (agrees with " + ", ".join(v[2] for v in votes[1:]) + ")"
    return {"suggested_label": label, "suggestion_confidence": conf, "suggested_rule": rule,
            "evidence": "; ".join(evidence), "fix_compare_url": compare_url, "run": run}


def read_sheet() -> list[dict[str, str]]:
    with SHEET.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_sheet(rows: list[dict[str, str]]) -> None:
    base = [c for c in rows[0] if c not in SUGGESTION_COLUMNS + HUMAN_COLUMNS]
    fields = base + SUGGESTION_COLUMNS + HUMAN_COLUMNS
    with SHEET.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({k: r.get(k, "") or "" for k in fields} for r in rows)


def prefill() -> int:
    rows = read_sheet()
    raw: dict[str, Any] = {}
    for row in rows:
        case = yaml.safe_load((CORPUS / row["case"] / "case.yaml").read_text(encoding="utf-8"))
        try:
            result = suggest(row, case)
        except GitHubError as exc:
            result = {"suggested_label": "", "suggestion_confidence": "none",
                      "suggested_rule": "GitHub error", "evidence": str(exc), "fix_compare_url": ""}
        run = result.pop("run", None)
        raw[row["case"]] = {**result, "event": run and run.get("event"), "branch": run and run.get("head_branch")}
        row.update(result)  # human columns are never touched
        print(f"{row['case']:<45} {result['suggested_label'] or '-':<11} {result['suggestion_confidence']:<7} "
              f"{result['suggested_rule']}", flush=True)
    write_sheet(rows)
    EVIDENCE.write_text(json.dumps(raw, indent=1, sort_keys=True), encoding="utf-8")
    counts: dict[str, int] = {}
    for row in rows:
        key = f"{row['suggested_label'] or 'none'}/{row['suggestion_confidence']}"
        counts[key] = counts.get(key, 0) + 1
    print(f"\n{len(rows)} rows -> {SHEET}\n{dict(sorted(counts.items()))}")
    return 0


def apply() -> int:
    rows, applied, problems = read_sheet(), 0, []
    for row in rows:
        new = (row.get("new_label") or "").strip().lower()
        if not new:
            continue
        source, reviewer = (row.get("new_label_source") or "").strip(), (row.get("reviewer") or "").strip()
        if new not in LABELS or not source or not reviewer:
            problems.append(f"{row['case']}: needs new_label in {sorted(LABELS)}, new_label_source and reviewer")
            continue
        path = CORPUS / row["case"] / "case.yaml"
        case = yaml.safe_load(path.read_text(encoding="utf-8"))
        case.update({"label": new, "label_source": source, "label_reviewed_after_refetch": True,
                     "label_reviewed_by": reviewer})
        path.write_text(yaml.safe_dump(case, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        applied += 1
    print(f"applied {applied} human labels; {sum(not (r.get('new_label') or '').strip() for r in rows)} rows still blank")
    for problem in problems:
        print("  skipped " + problem)
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="prefill", choices=["prefill", "apply"])
    return prefill() if parser.parse_args().command == "prefill" else apply()


if __name__ == "__main__":
    sys.exit(main())
