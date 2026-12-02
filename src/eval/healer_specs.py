"""Generate standard Playwright Test specs from a flow file, for the healer masking benchmark.

Third-party healers (e.g. Playwright's healer agent) work on ordinary `@playwright/test` files, not
on TriageCore flows. This writes one spec per app that performs the flow's steps exactly as the
flow runner does (`src/browser/runner.py`): optional hover, then fill + press or click, then the
expected state on the first matching element.

Steps whose unmutated control run was invalid for an app in the QA benchmark's oracle validation
(`results/qa_benchmark/validation*.jsonl`) are left out of that app's spec, as the QA benchmark
leaves them out (e.g. "mark all done" on five apps whose toggle-all differs from the spec).

    python -m src.eval.healer_specs                 # all apps -> bench/healer/tests/
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.agents.flows import Flow, FlowApp, load_flow

REPO_ROOT = Path(__file__).resolve().parents[2]
FLOW_FILE = REPO_ROOT / "tests" / "flows" / "todomvc.yaml"
SPEC_DIR = REPO_ROOT / "bench" / "healer" / "tests"
VALIDATION_FILES = tuple(REPO_ROOT / "results" / "qa_benchmark" / name
                         for name in ("validation.jsonl", "validation_test.jsonl"))


def invalid_control_steps(files=VALIDATION_FILES) -> dict[str, set[str]]:
    """{app id: step ids whose unmutated control run failed oracle validation}."""
    out: dict[str, set[str]] = {}
    for path in files:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("operator") == "control" and not row.get("valid"):
                out.setdefault(row["app"], set()).add(row["step"])
    return out


def js_str(value: str) -> str:
    """A single-quoted JavaScript string literal."""
    escaped = value.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{escaped}'"


def step_lines(step) -> list[str]:
    spec = step.spec
    target = f"page.locator({js_str(spec.original_selector)})"
    lines: list[str] = []
    if spec.hover_selector:
        lines.append(f"await page.locator({js_str(spec.hover_selector)}).first().hover();")
    if spec.action == "fill":
        lines.append(f"await {target}.fill({js_str(spec.value or '')});")
        if spec.press:
            lines.append(f"await {target}.press({js_str(spec.press)});")
    else:
        lines.append(f"await {target}.click();")
    if spec.expected_state_selector:
        matcher = "toBeVisible" if spec.expected_state == "visible" else "toBeHidden"
        lines.append(f"await expect(page.locator({js_str(spec.expected_state_selector)}).first()).{matcher}();")
    return lines


def spec_source(flow: Flow, app: FlowApp, skip: set[str] | frozenset[str] = frozenset()) -> str:
    out = [
        f"// {flow.title} ({app.framework})",
        "import { test, expect } from '@playwright/test';",
        "",
        f"test({js_str(flow.title)}, async ({{ page }}) => {{",
        f"  await page.goto({js_str('/' + app.page)});",
    ]
    for step in flow.steps:
        if step.spec.id in skip:
            continue
        out += ["", f"  await test.step({js_str(step.spec.name)}, async () => {{"]
        out += [f"    {line}" for line in step_lines(step)]
        out.append("  });")
    out += ["});", ""]
    return "\n".join(out)


def spec_filename(flow: Flow, app: FlowApp) -> str:
    return f"{flow.id}-{app.id}.spec.ts"


def write_specs(flow: Flow, out_dir: Path, apps: list[str] | None = None,
                skips: dict[str, set[str]] | None = None) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    skips = invalid_control_steps() if skips is None else skips
    written = []
    for app in flow.apps:
        if apps and app.id not in apps:
            continue
        path = out_dir / spec_filename(flow, app)
        path.write_text(spec_source(flow, app, skips.get(app.id, set())), encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--flow", type=Path, default=FLOW_FILE)
    parser.add_argument("--app", action="append", help="limit to these app ids")
    parser.add_argument("--out", type=Path, default=SPEC_DIR)
    args = parser.parse_args(argv)
    for path in write_specs(load_flow(args.flow), args.out, args.app):
        print(path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
