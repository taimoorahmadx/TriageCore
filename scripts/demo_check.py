#!/usr/bin/env python3
"""Pre-flight verification for the live demo (S6 & S7).

Checks `/health` (engine, Chromium, LLM cache entries) and replays every demo case listed in
`docs/demo_cases.md` in offline `TRIAGECORE_LLM_MODE=replay` mode against a temporary SQLite store,
confirming each one produces its expected decision.

    make demo-check
    python scripts/demo_check.py
    python scripts/demo_check.py --mode fallback   # record fresh live replies if needed
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

DEMO_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "qa_rename_heal",
        "kind": "qa",
        "label": "QA rename -> heal (react add_first rename, risk=low)",
        "request": {"app": "react", "flow_id": "todomvc", "mutant": {"step": "add_first", "operator": "rename"}},
        "target_step": "add_first",
        "expected_action": "heal",
    },
    {
        "id": "qa_regression_escalate",
        "kind": "qa",
        "label": "QA regression -> escalate (react add_first rename_throw)",
        "request": {"app": "react", "flow_id": "todomvc", "mutant": {"step": "add_first", "operator": "rename_throw"}},
        "target_step": "add_first",
        "expected_action": "escalate",
    },
    {
        "id": "qa_high_risk_escalate",
        "kind": "qa",
        "label": "Same QA rename evidence at high risk -> escalate",
        "request": {
            "app": "react",
            "flow_id": "todomvc",
            "mutant": {"step": "add_first", "operator": "rename"},
            "risk_tier_override": {"add_first": "high"},
        },
        "target_step": "add_first",
        "expected_action": "escalate",
    },
    {
        "id": "ci_auto_fix",
        "kind": "ci",
        "label": "CI corpus dependency -> auto-fix (micycle1/PGS)",
        "case_id": "bump-17f2bcaaba4805b218743f575919360c5aec5da4",
        "expected_action": "auto-fix",
    },
    {
        "id": "ci_escalate",
        "kind": "ci",
        "label": "CI corpus bug -> escalate (fastapi/fastapi #40113062409)",
        "case_id": "fastapi-fastapi-40113062409",
        "expected_action": "escalate",
    },
    {
        "id": "verify_masked_reject",
        "kind": "verify",
        "label": "Verify masked healer fix -> reject (react__add_first__rename_persist_fail)",
        "healer_run_id": "react__add_first__rename_persist_fail",
        "risk_tier": "medium",
        "expected_action": "reject",
    },
    {
        "id": "verify_heal_accept",
        "kind": "verify",
        "label": "Verify genuine healer fix -> accept (react__add_first__rename)",
        "healer_run_id": "react__add_first__rename",
        "risk_tier": "medium",
        "expected_action": "accept",
    },
)


def run_check(mode: str = "replay") -> int:
    os.environ["TRIAGECORE_LLM_MODE"] = mode
    failures = 0

    with tempfile.TemporaryDirectory(prefix="triagecore-demo-check-") as tmp:
        os.environ["TRIAGECORE_DB_PATH"] = str(Path(tmp) / "demo_check.sqlite3")

        from src.api import app as app_mod
        from src.api import ci_routes, qa_routes, verify_routes
        from src.api.schemas import (
            CIRunRequest,
            Health,
            QARunRequest,
            Run,
            VerifyRunRequest,
        )

        health = Health.model_validate(app_mod.health_check())
        health_ok = (
            health.ok
            and health.chromium
            and health.cache_entries.relocation > 0
            and health.cache_entries.ci_facts > 0
        )
        print(
            f"[{'OK' if health_ok else 'FAIL'}] health: ok={health.ok} chromium={health.chromium} "
            f"llm_mode={health.llm_mode} caches={health.cache_entries.model_dump()}",
            flush=True,
        )
        if not health_ok:
            failures += 1

        for item in DEMO_CASES:
            kind = item["kind"]
            if kind == "qa":
                raw = qa_routes.run(QARunRequest.model_validate(item["request"]))
                run = Run.model_validate(raw)
                dec = next(d for d in run.decisions if d.step_id == item["target_step"])
            elif kind == "ci":
                raw = ci_routes.run(CIRunRequest(case_id=item["case_id"]))
                run = Run.model_validate(raw)
                dec = run.decisions[0]
            else:
                raw = verify_routes.verify_healer_run(
                    VerifyRunRequest(healer_run_id=item["healer_run_id"], risk_tier=item["risk_tier"])
                )
                run = Run.model_validate(raw)
                dec = run.decisions[0]

            actual = dec.recommended_action
            ok = actual == item["expected_action"]
            status = "OK" if ok else "FAIL"
            llm_stages = [s.llm.source for s in dec.stages if s.llm is not None]
            llm_tag = f" llm={llm_stages[0]}" if llm_stages else ""
            print(
                f"[{status}] {item['id']:<24} action={actual:<9} expected={item['expected_action']:<9} "
                f"cause={str(dec.classification):<18} conf={dec.confidence_score}%{llm_tag}",
                flush=True,
            )
            if not ok:
                failures += 1

    print(f"\ndemo-check summary: {len(DEMO_CASES) + 1 - failures}/{len(DEMO_CASES) + 1} checks OK")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", default="replay", choices=("live", "fallback", "replay"))
    args = parser.parse_args(argv)
    return run_check(args.mode)


if __name__ == "__main__":
    raise SystemExit(main())
