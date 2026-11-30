"""QA mutation benchmark: collect browser evidence for every (app, step, operator) mutant.

    validate:  python -m src.eval.qa_benchmark validate   # oracle relocator, no LLM
    collect:   python -m src.eval.qa_benchmark collect    # real Groq relocator, cached

`validate` runs each mutant with a relocator that knows the true renamed element and keeps only
mutants whose behaviour matches their label (src/eval/mutants.py). `collect` then runs the valid
mutants with the real relocator and stores the raw evidence. Decisions are NOT made here: fitting
and scoring read the stored evidence (src/eval/qa_fit.py), so policies can be compared on exactly
the same observations without rerunning the browser or the LLM.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from src.agents.flows import Flow, FlowApp, FlowStep, load_flow
from src.browser.relocator import GroqRelocator, RelocationRequest, Relocator, build_prompt
from src.browser.runner import DEFAULT_TIMING, collect_step_evidence, perform, serve_directory
from src.eval.mutants import (
    OPERATORS,
    OPERATORS_BY_ID,
    Operator,
    OracleRelocator,
    apply_mutation,
    install_routes,
    mutant_behaves_as_labelled,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
APPS_DIR = REPO_ROOT / "tests" / "apps"
FLOW_FILE = REPO_ROOT / "tests" / "flows" / "todomvc.yaml"
OUT_DIR = REPO_ROOT / "results" / "qa_benchmark"
SETUP_TIMEOUT_MS = 3000


class CachingRelocator:
    """Wraps a relocator; identical prompts reuse the stored answer (Groq runs at temperature 0).

    Failures are not cached, so a rate-limited call is retried on the next run.
    """

    def __init__(self, inner: Relocator, path: Path) -> None:
        self.inner, self.path = inner, path
        self.cache: dict[str, str] = json.loads(path.read_text()) if path.exists() else {}
        self.hits = self.misses = 0

    def relocate(self, request: RelocationRequest) -> str:
        key = hashlib.sha256(build_prompt(request).encode()).hexdigest()
        if key in self.cache:
            self.hits += 1
            return self.cache[key]
        self.misses += 1
        selector = self.inner.relocate(request)
        self.cache[key] = selector
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache, indent=1, sort_keys=True))
        return selector


def mutant_id(app: FlowApp, step: FlowStep, op: Operator) -> str:
    return f"{app.id}/{step.spec.id}/{op.id}"


def _run_setup(page: Any, flow: Flow, upto: int) -> str | None:
    """Run steps before `upto` with their original selectors; return an error or None."""
    for prior in flow.steps[:upto]:
        spec = prior.spec
        try:
            perform(page, page.locator(spec.original_selector), spec, SETUP_TIMEOUT_MS)
            if spec.expected_state_selector:
                page.locator(spec.expected_state_selector).first.wait_for(
                    state=spec.expected_state, timeout=SETUP_TIMEOUT_MS
                )
        except PlaywrightError as exc:
            return f"setup step {spec.id} failed: {exc.message.splitlines()[0]}"
    return None


def run_mutant(
    browser: Browser, base_url: str, flow: Flow, app: FlowApp, index: int, op: Operator | None,
    relocator: Relocator,
) -> dict[str, Any]:
    step = flow.steps[index]
    row: dict[str, Any] = {
        "id": mutant_id(app, step, op) if op else f"{app.id}/{step.spec.id}/control",
        "app": app.id,
        "framework": app.framework,
        "step": step.spec.id,
        "operator": op.id if op else "control",
        "risk_tier": step.spec.risk_tier,
        "truth_cause": op.cause if op else None,
        "acceptable": list(op.acceptable) if op else None,
    }
    context = browser.new_context()
    page = context.new_page()
    started = time.perf_counter()
    try:
        install_routes(page)
        page.goto(f"{base_url}/{app.page}")
        page.locator(flow.steps[0].spec.original_selector).first.wait_for(timeout=SETUP_TIMEOUT_MS)
        error = _run_setup(page, flow, index)
        if error:
            row.update(status="setup_failed", error=error)
            return row
        if op:
            apply_mutation(page, step, op)
        ev = collect_step_evidence(page, step.spec, relocator, DEFAULT_TIMING)
        row.update(
            status=ev.status,
            raw_signals=ev.raw_signals,
            context=ev.context,
            observations=ev.observations,
            relocation_error=ev.relocation_error,
            timings_ms=ev.timings_ms,
        )
        if ev.status == "passed":  # original selector worked: did the step really do its job?
            reached = None
            if step.spec.expected_state_selector:
                try:
                    page.locator(step.spec.expected_state_selector).first.wait_for(
                        state=step.spec.expected_state, timeout=SETUP_TIMEOUT_MS
                    )
                    reached = True
                except PlaywrightError:
                    reached = False
            row["control_reached"] = reached
    except Exception as exc:  # one broken mutant must not stop the benchmark
        row.update(status="error", error=f"{type(exc).__name__}: {str(exc).splitlines()[0]}")
    finally:
        row["wall_ms"] = int((time.perf_counter() - started) * 1000)
        context.close()
    return row


def operators_for(split: str) -> list[Operator]:
    """Dev mutants use the dev operators; the held-out test adds the held-out combinations."""
    return [op for op in OPERATORS if op.split == "dev" or split == "test"]


def _targets(flow: Flow, apps: list[str] | None, steps: list[str] | None, split: str = "dev"):
    for app in flow.apps:
        if app.split != split or (apps and app.id not in apps):
            continue
        for index, step in enumerate(flow.steps):
            if step.mutation is None or (steps and step.spec.id not in steps):
                continue
            yield app, index, step


def validate_app(flow: Flow, app: FlowApp, steps=None, ops=None, headless=True) -> list[dict[str, Any]]:
    operators = [OPERATORS_BY_ID[o] for o in ops] if ops else operators_for(app.split)
    rows = []
    with serve_directory(APPS_DIR) as url, sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            for _, index, step in _targets(flow, [app.id], steps, app.split):
                control = run_mutant(browser, url, flow, app, index, None, OracleRelocator(step))
                control_ok = control.get("status") == "passed" and control.get("control_reached") is True
                control["valid"] = control_ok
                control["validation"] = "ok" if control_ok else (
                    control.get("error")
                    or f"control status {control.get('status')}, reached {control.get('control_reached')}"
                )
                rows.append(control)
                _progress(control)
                for op in operators:
                    if not control_ok:
                        row = {"id": mutant_id(app, step, op), "app": app.id, "step": step.spec.id,
                               "operator": op.id, "valid": False,
                               "validation": "the unmutated step does not work on this app"}
                    else:
                        row = run_mutant(browser, url, flow, app, index, op, OracleRelocator(step))
                        if row.get("status") != "triage":
                            row["valid"] = False
                            row["validation"] = row.get("error") or f"status {row.get('status')}"
                        else:
                            row["valid"], row["validation"] = mutant_behaves_as_labelled(op, row["raw_signals"])
                    rows.append(row)
                    _progress(row)
        finally:
            browser.close()
    return rows


def collect_app(flow: Flow, app: FlowApp, valid_ids: set[str], relocator: Relocator, headless=True) -> list[dict[str, Any]]:
    rows = []
    with serve_directory(APPS_DIR) as url, sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            for _, index, step in _targets(flow, [app.id], None, app.split):
                for op in operators_for(app.split):
                    if mutant_id(app, step, op) not in valid_ids:
                        continue
                    row = run_mutant(browser, url, flow, app, index, op, relocator)
                    rows.append(row)
                    _progress(row)
        finally:
            browser.close()
    return rows


def _worker(job: dict[str, Any]) -> list[dict[str, Any]]:
    """One app in its own process: own browser, own HTTP server, own relocation-cache file."""
    flow = load_flow(FLOW_FILE)
    app = next(a for a in flow.apps if a.id == job["app"])
    if job["command"] == "validate":
        return validate_app(flow, app, job["steps"], job["ops"], job["headless"])
    relocator = CachingRelocator(GroqRelocator(), job["out"] / "relocation_cache" / f"{app.id}.json")
    rows = collect_app(flow, app, job["valid_ids"], relocator, job["headless"])
    print(f"   {app.id}: relocation cache hits {relocator.hits}, misses {relocator.misses}", flush=True)
    return rows


def _progress(row: dict[str, Any]) -> None:
    mark = {True: "ok ", False: "BAD"}.get(row.get("valid"), "   ")
    sig = row.get("raw_signals") or {}
    print(
        f"{mark} {row['id']:<48} {row.get('status', ''):<12} reached={sig.get('expected_state_reached')} "
        f"match={sig.get('relocated_match_count')} {row.get('validation', '') if row.get('valid') is False else ''}",
        flush=True,
    )


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("validate", "collect"))
    parser.add_argument("--app", action="append", help="limit to these app ids")
    parser.add_argument("--step", action="append", help="limit to these step ids (validate only)")
    parser.add_argument("--op", action="append", help="limit to these operator ids (validate only)")
    parser.add_argument("--workers", type=int, default=4, help="apps run in parallel, one process each")
    parser.add_argument("--split", choices=("dev", "test"), default="dev",
                        help="dev: apps used to fit the model; test: held-out apps and combinations")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    flow = load_flow(FLOW_FILE)
    apps = [a.id for a in flow.apps if a.split == args.split and (not args.app or a.id in args.app)]
    suffix = "" if args.split == "dev" else "_test"
    valid_ids: set[str] = set()
    if args.command == "collect":
        validation = read_jsonl(args.out / f"validation{suffix}.jsonl")
        valid_ids = {r["id"] for r in validation if r["operator"] != "control" and r["valid"]}
    jobs = [
        {"command": args.command, "app": app, "steps": args.step, "ops": args.op, "headless": not args.headed,
         "out": args.out, "valid_ids": valid_ids}
        for app in apps
    ]
    with multiprocessing.get_context("spawn").Pool(max(1, min(args.workers, len(jobs)))) as pool:
        per_app = pool.map(_worker, jobs)
    rows = [row for app_rows in per_app for row in app_rows]
    name = f"validation{suffix}.jsonl" if args.command == "validate" else f"evidence{suffix}.jsonl"
    _write_jsonl(args.out / name, rows)
    if args.command == "validate":
        mutants = [r for r in rows if r["operator"] != "control"]
        print(f"\n{sum(r['valid'] for r in mutants)} of {len(mutants)} mutants valid -> {args.out / name}")
    else:
        print(f"\n{len(rows)} mutants collected -> {args.out / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
