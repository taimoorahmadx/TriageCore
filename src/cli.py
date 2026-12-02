"""TriageCore command line.

    triagecore qa FLOW.yaml --url https://your-app.example     run a flow, decide every broken step
    triagecore ci https://github.com/OWNER/REPO/actions/runs/ID   triage one failed GitHub Actions run
    triagecore verify --spec OLD.spec.ts --patched NEW.spec.ts --url URL [--baseline-url URL]
                                                                  judge a proposed test fix (ADR 008)

Exit codes (usable as a CI gate): 0 passed (qa), an automatic next step (ci) or fix accepted
(verify), 1 passed but a selector fix is suggested (qa) or fix rejected (verify), 2 a human must
look (escalated), 3 could not run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT = {"passed": 0, "passed_with_suggestions": 1, "needs_human": 2}
ICONS = {"pass": "PASS", "heal": "HEAL", "flag": "FLAKY", "escalate": "HUMAN", None: "SKIP"}


def _print_qa(result: dict) -> None:
    print(f"\n{result['title']}  ->  {result['url']}  ({result['duration_ms'] / 1000:.1f} s)\n")
    for step in result["steps"]:
        action = step.get("action")
        print(f"  [{ICONS.get(action, action or 'SKIP'):>5}] {step['name']}")
        if step.get("status") == "not_run":
            continue
        if action != "pass":
            print(f"          {step.get('summary', '')}")
        engine = step.get("engine")
        if engine:
            print(f"          cause: {engine['classification']} ({engine['confidence_score']}%)"
                  f"   risk tier: {step.get('risk_tier')}")
        if step.get("suggested_patch"):
            print("          suggested patch (not applied):")
            for line in step["suggested_patch"].splitlines():
                print(f"            {line}")
    print(f"\nOutcome: {result['outcome'].replace('_', ' ')}")
    if result.get("stopped_reason"):
        print(f"Stopped: {result['stopped_reason']}")


def cmd_qa(args: argparse.Namespace) -> int:
    from src.agents.flow_runner import run_flow
    from src.agents.flows import load_flow
    from src.db.store import default_store

    path = Path(args.flow)
    try:
        flow = load_flow(path)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read flow {path}: {exc}", file=sys.stderr)
        return 3
    result = run_flow(flow, args.url, headless=not args.headed, flow_path=path,
                      store=None if args.no_store else default_store())
    if args.json:
        print(json.dumps(result, indent=1, default=str))
    else:
        _print_qa(result)
        if args.trace:
            for step in result["steps"]:
                if step.get("engine"):
                    print(f"\n[{step['step_id']}] {step['engine']['reasoning_trace']}")
    return EXIT.get(result["outcome"], 3)


CI_NEXT_STEP = {
    "rerun": "rerun the job (likely flaky or a transient infrastructure failure)",
    "auto-fix": "fix the dependency change in the attributed commit (suggested, not applied)",
    "escalate": "a developer should look at it",
}


def cmd_ci(args: argparse.Namespace) -> int:
    from src.agents.ci_pipeline import run_case
    from src.ci.facts import GroqFactExtractor
    from src.ci.github import GitHubError, fetch_failed_run
    from src.core.engine import ConfidenceEngine
    from src.db.store import default_store

    try:
        case = fetch_failed_run(args.run_url)
    except (ValueError, GitHubError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    result = run_case(case, ConfidenceEngine(), GroqFactExtractor(), None if args.no_store else default_store())
    if args.json:
        print(json.dumps(result, indent=1, default=str))
        return 2 if result["recommended_action"] == "escalate" else 0
    print(f"\n{case['repo']}  run {case['run_id']}  ({case.get('workflow')}, branch {case.get('branch')})")
    if result["status"] != "ok":
        print(f"  could not read the log reliably: {result.get('extraction_error') or result.get('error')}")
        print("  decision: escalate (a developer should look at it)")
        return 2
    facts, trace = result["facts"], result["trace"]
    print(f"  failure kind : {facts.get('failure_kind')}")
    if facts.get("error_excerpt"):
        print(f"  error        : {facts['error_excerpt']}")
    if facts.get("failing_files"):
        print(f"  failing files: {', '.join(facts['failing_files'][:5])}")
    commit = trace.get("attributed_commit")
    if commit:
        print(f"  suspect commit: {commit[:12]}")
    elif trace.get("status") == "ambiguous":
        print(f"  suspect commits (ambiguous): {', '.join(c[:12] for c in trace['candidates'])}")
    print(f"  diagnosis    : {result['classification']} ({result['confidence_score']}%)"
          + ("" if result.get("diagnosis_reliable") else "  [unreliable]"))
    print(f"  next step    : {result['recommended_action']} -> {CI_NEXT_STEP[result['recommended_action']]}")
    if args.trace:
        print(f"\n{result['reasoning_trace']}")
    return 2 if result["recommended_action"] == "escalate" else 0


VERIFY_EXIT = {"accept": 0, "reject": 1, "escalate": 2}


def cmd_verify(args: argparse.Namespace) -> int:
    from src.agents.fix_gate import run_and_verify
    from src.db.store import default_store

    try:
        before, after = Path(args.spec).read_text(encoding="utf-8"), Path(args.patched).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    result = run_and_verify(before, after, args.url, spec_name=f"tests/{Path(args.spec).name}",
                            baseline_url=args.baseline_url, patched_trace=args.patched_trace,
                            baseline_trace=args.baseline_trace, risk_tier=args.tier,
                            store=None if args.no_store else default_store())
    if args.json:
        print(json.dumps(result, indent=1, default=str))
        return VERIFY_EXIT.get(result.get("recommended_action"), 3) if result["status"] == "ok" else 3
    if result["status"] != "ok":
        print(f"could not verify the fix: {result['error']}\n  decision: escalate (review the fix by hand)")
        return 3
    ev = result["evidence"]
    raw = ev["raw_signals"]
    print(f"\nproposed fix to {args.spec}")
    print(f"  change       : {raw.get('patch_category')} ({', '.join(ev.get('patch_flags') or []) or '-'})")
    print(f"  changed steps: {', '.join(str(s) for s in ev.get('changed_steps') or []) or '-'}")
    print(f"  patched test : {result['patched_test_status']} on {args.url}")
    if "target_same_kind" in raw:
        print(f"  same element : {'yes' if raw['target_same_kind'] else 'NO'} (vs the last passing run)")
    print(f"  after the fix: {raw.get('uncaught_page_errors', '?')} page errors, "
          f"{raw.get('failed_requests', '?')} failed app requests")
    print(f"  diagnosis    : {result['classification']} ({result['confidence_score']}%)")
    print(f"  decision     : {result['recommended_action']} -> {result['next_step']}")
    if args.trace:
        print(f"\n{result['reasoning_trace']}")
    return VERIFY_EXIT[result["recommended_action"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triagecore", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    qa = sub.add_parser("qa", help="run a browser flow and triage broken steps")
    qa.add_argument("flow", help="flow file (YAML), see tests/flows/todomvc.yaml")
    qa.add_argument("--url", required=True, help="page the flow starts on")
    qa.add_argument("--headed", action="store_true", help="show the browser")
    qa.add_argument("--json", action="store_true", help="print the full result as JSON")
    qa.add_argument("--trace", action="store_true", help="print the engine's reasoning for each decision")
    qa.add_argument("--no-store", action="store_true", help="do not save decisions to the local database")
    qa.set_defaults(func=cmd_qa)
    ci = sub.add_parser("ci", help="triage one failed GitHub Actions run")
    ci.add_argument("run_url", help="https://github.com/OWNER/REPO/actions/runs/ID")
    ci.add_argument("--json", action="store_true")
    ci.add_argument("--trace", action="store_true", help="print the engine's reasoning")
    ci.add_argument("--no-store", action="store_true")
    ci.set_defaults(func=cmd_ci)
    verify = sub.add_parser("verify", help="judge a proposed fix to a failing Playwright test (ADR 008)")
    verify.add_argument("--spec", required=True, help="the test before the fix (Playwright spec file)")
    verify.add_argument("--patched", required=True, help="the test after the fix")
    verify.add_argument("--url", required=True, help="base URL of the app as it is now")
    verify.add_argument("--baseline-url", help="base URL of a version where the original test passed")
    verify.add_argument("--patched-trace", help="trace.zip of the patched test's run (skips running it)")
    verify.add_argument("--baseline-trace", help="trace.zip of the original test's last passing run")
    verify.add_argument("--tier", choices=("low", "medium", "high"), default="medium",
                        help="risk of the changed step (how costly a wrongly accepted fix is)")
    verify.add_argument("--json", action="store_true")
    verify.add_argument("--trace", action="store_true", help="print the engine's reasoning")
    verify.add_argument("--no-store", action="store_true")
    verify.set_defaults(func=cmd_verify)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
