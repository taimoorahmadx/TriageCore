"""Re-download corpus logs that were saved as a runner header only, and write a review sheet.

Before 2026-11-17 the collector matched only per-job folders in GitHub's log archive and so saved
just `<job>/system.txt`, a runner-assignment header that every job has, instead of the job's full
log. This script re-downloads the full failed-job log for those cases.

Labels are NOT changed. The script writes results/ci_relabel_review.csv with the failed steps and
error lines of each re-downloaded case, for a human to confirm or correct the label.

    python scripts/refetch_ci_logs.py            # all header-only cases
    python scripts/refetch_ci_logs.py --dry-run  # list them only
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from src.ci.github import GitHubError, _get_json, _mask_secrets, _run_log  # noqa: E402
from src.ci.truncate import ERROR_MARKERS, truncate_log  # noqa: E402

CORPUS = REPO_ROOT / "tests" / "ci_corpus"
REVIEW_FILE = REPO_ROOT / "results" / "ci_relabel_review.csv"


def header_only(log: str) -> bool:
    files = re.findall(r"^===== (.+?) =====$", log, re.M)
    return bool(files) and all(name.endswith("system.txt") for name in files)


def failed_attempt(case: dict) -> int:
    failed = [a["attempt"] for a in case.get("run_attempts") or [] if a.get("conclusion") != "success"]
    return failed[-1] if failed else 1


def failed_steps(owner: str, repo: str, run_id: int, attempt: int) -> list[str]:
    jobs = _get_json(f"/repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs", {"per_page": 100})
    out = []
    for job in jobs.get("jobs", []):
        if job.get("conclusion") in {"failure", "timed_out", "cancelled"}:
            bad = [s["name"] for s in job.get("steps", []) if s.get("conclusion") == "failure"]
            out.append(f"{job['name']} [{job['conclusion']}]: {', '.join(bad) or 'no failed step'}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    rows = []
    for case_file in sorted(CORPUS.glob("*/case.yaml")):
        log_file = case_file.parent / "log.txt"
        if not header_only(log_file.read_text(encoding="utf-8", errors="replace")):
            continue
        case = yaml.safe_load(case_file.read_text(encoding="utf-8"))
        owner, repo = case["repo"].split("/")
        print(f"{case_file.parent.name}: label {case.get('label')}", flush=True)
        if args.dry_run:
            continue
        attempt = failed_attempt(case)
        try:
            log = _mask_secrets(_run_log(owner, repo, int(case["run_id"]), attempt))
            steps = failed_steps(owner, repo, int(case["run_id"]), attempt)
        except GitHubError as exc:
            print(f"   could not re-download: {exc}")
            rows.append({"case": case_file.parent.name, "current_label": case.get("label"), "status": f"error: {exc}"})
            continue
        log_file.write_text(truncate_log(log).text, encoding="utf-8")
        # Record the re-download next to the human fields without touching them.
        text = case_file.read_text(encoding="utf-8").rstrip("\n")
        if "log_refetched:" not in text:
            text += f"\nlog_refetched: '{date.today().isoformat()}'  # full job log replaced a runner-header-only capture\n"
            case_file.write_text(text, encoding="utf-8")
        errors = [line.strip()[:200] for line in log.splitlines() if ERROR_MARKERS.search(line)][-5:]
        rows.append({
            "case": case_file.parent.name,
            "url": f"https://github.com/{case['repo']}/actions/runs/{case['run_id']}",
            "current_label": case.get("label"),
            "current_label_source": case.get("label_source"),
            "failed_steps": " | ".join(steps),
            "last_error_lines": " | ".join(errors),
            "status": "refetched",
            "new_label": "",
            "new_label_source": "",
        })
    if rows:
        REVIEW_FILE.parent.mkdir(exist_ok=True)
        with REVIEW_FILE.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"\n{len(rows)} cases -> {REVIEW_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
