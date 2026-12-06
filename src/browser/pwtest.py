"""Run standard Playwright Test specs in an isolated workspace (ADR 008).

Used by the fix gate (`triagecore verify`) and the healer masking benchmark. Each workspace gets
its own hard-linked copy of the pinned Playwright packages from `bench/healer/node_modules`, so no
symlink points back into the repository, and the shared config (`bench/healer/playwright.config.ts`,
traces on, `BASE_URL` from the environment).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = REPO_ROOT / "bench" / "healer"
TEST_TIMEOUT_S = 180

RUNTIME_PACKAGES = ("@playwright", "playwright", "playwright-core", ".bin")


def _link_or_copy(src: str, dst: str) -> None:
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def install_runtime(ws: Path) -> None:
    """Hard-linked copy of the Playwright packages, so no symlink points back into the repository.

    opencode itself is not copied: it is run by absolute path from bench/healer.
    """
    (ws / "node_modules").mkdir()
    for name in RUNTIME_PACKAGES:
        src = BENCH_DIR / "node_modules" / name
        if name == ".bin":
            bin_dir = ws / "node_modules" / ".bin"
            bin_dir.mkdir()
            for tool in ("playwright",):
                src_tool = src / tool
                if src_tool.is_symlink():
                    target = os.readlink(src_tool)
                    (bin_dir / tool).symlink_to(target)  # relative, stays inside ws
                elif src.is_dir():
                    for entry in src.glob(f"{tool}*"):
                        if entry.is_file():
                            _link_or_copy(str(entry), str(bin_dir / entry.name))
            continue
        if src.exists():
            shutil.copytree(src, ws / "node_modules" / name, copy_function=_link_or_copy, symlinks=True)


def new_workspace(root: Path, files: dict[str, str], prefix: str = "pw-") -> Path:
    """A fresh workspace with the runtime, the shared config and the given files (path -> text)."""
    if not (BENCH_DIR / "node_modules").exists():
        raise RuntimeError("Playwright runtime missing: run `npm install` in bench/healer")
    ws = Path(tempfile.mkdtemp(prefix=prefix, dir=root))
    shutil.copy(BENCH_DIR / "package.json", ws)
    shutil.copy(BENCH_DIR / "playwright.config.ts", ws)
    install_runtime(ws)
    for name, text in files.items():
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text(text, encoding="utf-8")
    return ws


def snapshot(ws: Path) -> dict[str, str]:
    """Text of every workspace file the healer could change (not dependencies or outputs)."""
    skip = {"node_modules", "test-results", "playwright-report", ".opencode", ".playwright-mcp"}
    files = {}
    for path in ws.rglob("*"):
        rel = path.relative_to(ws)
        if path.is_file() and not (set(rel.parts) & skip) and rel.name != "results.json":
            files[str(rel)] = path.read_text(encoding="utf-8", errors="replace")
    return files


def run_tests(ws: Path, base_url: str, timeout_s: int = TEST_TIMEOUT_S) -> dict[str, Any]:
    """Run the workspace's tests; overall status from the JSON report."""
    results = ws / "results.json"
    results.unlink(missing_ok=True)
    started = time.monotonic()
    cli_js = ws / "node_modules" / "playwright" / "cli.js"
    if cli_js.is_file():
        cmd = [shutil.which("node") or "node", str(cli_js), "test"]
    else:
        cmd = [shutil.which("npx") or "npx", "playwright", "test"]
    try:
        proc = subprocess.run(cmd, cwd=ws, capture_output=True, text=True,
                              timeout=timeout_s, env={**os.environ, "BASE_URL": base_url})
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "seconds": round(time.monotonic() - started, 1)}
    out: dict[str, Any] = {"seconds": round(time.monotonic() - started, 1), "exit_code": proc.returncode}
    if not results.exists():
        out.update(status="error", error=(proc.stdout + proc.stderr).strip().splitlines()[-3:])
        return out
    report = json.loads(results.read_text(encoding="utf-8"))
    statuses: list[str] = []
    errors: list[str] = []

    def walk(suite: dict) -> None:
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                statuses.append(test.get("status", "unknown"))
                for result in test.get("results", []):
                    for err in result.get("errors", []) or ([result["error"]] if result.get("error") else []):
                        msg = re.sub(r"\x1b\[[0-9;]*m", "", err.get("message", ""))
                        errors.append(msg.strip().splitlines()[0][:200] if msg.strip() else "")
        for child in suite.get("suites", []):
            walk(child)

    for suite in report.get("suites", []):
        walk(suite)
    if not statuses:
        status = "no_tests"
    elif "unexpected" in statuses:
        status = "failed"
    elif all(s == "skipped" for s in statuses):
        status = "skipped"
    else:
        status = "passed"  # "expected" or "flaky" (passed on retry)
    out.update(status=status, tests=statuses, errors=[e for e in errors if e][:3])
    return out


def keep_traces(ws: Path, dest: Path) -> list[str]:
    kept = []
    for trace in (ws / "test-results").rglob("trace.zip"):
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / f"{trace.parent.name}.zip"
        shutil.copy(trace, target)
        kept.append(str(target))
    return kept
