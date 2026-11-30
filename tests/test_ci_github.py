"""Reading failed-job logs from GitHub's run log archive."""

import io
import zipfile

import pytest

from src.ci.github import GitHubError, _failed_job_logs, parse_run_url


def _archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, text in files.items():
            bundle.writestr(name, text)
    return buffer.getvalue()


def test_full_job_log_is_preferred_over_the_runner_header():
    archive = _archive({"0_lint.txt": "flake8 failed", "lint/system.txt": "runner header", "1_tests.txt": "ok"})
    jobs = [{"name": "lint", "id": 1, "conclusion": "failure"}, {"name": "tests", "id": 2, "conclusion": "success"}]
    text = _failed_job_logs(archive, jobs)
    assert "flake8 failed" in text
    assert "runner header" not in text and "ok" not in text


def test_step_files_are_used_when_there_is_no_full_log():
    archive = _archive({"Build (3.12)/2_Run tests.txt": "FAILED", "Build (3.12)/system.txt": "header"})
    text = _failed_job_logs(archive, [{"name": "Build (3.12)", "id": 3, "conclusion": "failure"}])
    assert "FAILED" in text and "header" not in text


def test_unmatched_jobs_raise():
    with pytest.raises(GitHubError):
        _failed_job_logs(_archive({"0_other.txt": "x"}), [{"name": "lint", "id": 1, "conclusion": "failure"}])


def test_run_url_parsing():
    assert parse_run_url("https://github.com/o/r/actions/runs/42") == ("o", "r", 42, None)
    assert parse_run_url("https://github.com/o/r/actions/runs/42/attempts/2") == ("o", "r", 42, 2)
    with pytest.raises(ValueError):
        parse_run_url("https://github.com/o/r/pull/1")
