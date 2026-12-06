#!/usr/bin/env python3
"""Generate contract-validated frontend/src/mocks/*.json from real API runs (S5).

Uses TRIAGECORE_LLM_MODE=replay and a temporary SQLite store so every mock comes from real
execution of the FastAPI endpoints with zero invented numbers (AGENTS rule 8).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

MOCKS_DIR = REPO_ROOT / "frontend" / "src" / "mocks"


def _write(name: str, data: Any) -> None:
    MOCKS_DIR.mkdir(parents=True, exist_ok=True)
    path = MOCKS_DIR / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(REPO_ROOT)} ({path.stat().st_size / 1024:.1f} KB)", flush=True)


def _pick_ci_cases(report_path: Path) -> tuple[str, str]:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    action_id = escalate_id = None
    for row in report.get("rows") or []:
        if row.get("status") != "ok":
            continue
        fitted = (row.get("decisions") or {}).get("fitted")
        if not fitted:
            continue
        act = fitted[0]
        if act in {"rerun", "auto-fix"} and action_id is None:
            action_id = row["id"]
        elif act == "escalate" and escalate_id is None:
            escalate_id = row["id"]
        if action_id and escalate_id:
            break
    if not action_id or not escalate_id:
        raise RuntimeError("could not find both an action and an escalate CI corpus case")
    return action_id, escalate_id


def _pick_healer_runs(runs_path: Path) -> tuple[str, str]:
    masked_id = heal_id = None
    for line in runs_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rid = str(row["id"]).replace("/", "__")
        gate_action = (row.get("gate") or {}).get("action")
        if row.get("outcome") == "masked" and gate_action == "reject" and masked_id is None:
            masked_id = rid
        if row.get("outcome") == "correct_heal" and gate_action == "accept" and heal_id is None:
            heal_id = rid
        if masked_id and heal_id:
            break
    if not masked_id or not heal_id:
        raise RuntimeError("could not find both a masked->reject and correct_heal->accept healer run")
    return masked_id, heal_id


def main() -> int:
    os.environ["TRIAGECORE_LLM_MODE"] = "replay"
    with tempfile.TemporaryDirectory(prefix="triagecore-mocks-") as tmp:
        os.environ["TRIAGECORE_DB_PATH"] = str(Path(tmp) / "mocks.sqlite3")
        from src.api import app as app_mod
        from src.api import ci_routes, healer_routes, qa_routes, runs_routes, verify_routes
        from src.api.adapters import build_alert
        from src.api.schemas import (
            Alert,
            CIRunRequest,
            HealerRun,
            Health,
            Mutant,
            MutantSelection,
            QARunRequest,
            Run,
            VerifyRunRequest,
        )

        health = Health.model_validate(app_mod.health_check())
        _write("health.json", health.model_dump())

        mutants = [Mutant.model_validate(m).model_dump() for m in qa_routes.list_mutants(app="react")]
        _write("mutants_react.json", mutants)

        hruns = [
            HealerRun.model_validate(h).model_dump()
            for h in healer_routes.list_healer_runs(app="react", outcome=None)
        ]
        _write("healer_runs_react.json", hruns)

        ci_cases = ci_routes.cases()
        _write("ci_cases.json", ci_cases[:25])

        # QA heal + QA regression escalate
        qa_heal = Run.model_validate(
            qa_routes.run(
                QARunRequest(
                    app="react",
                    flow_id="todomvc",
                    mutant=MutantSelection(step="add_first", operator="rename"),
                )
            )
        )
        _write("run_qa_heal.json", qa_heal.model_dump())

        qa_esc = Run.model_validate(
            qa_routes.run(
                QARunRequest(
                    app="react",
                    flow_id="todomvc",
                    mutant=MutantSelection(step="add_first", operator="rename_throw"),
                )
            )
        )
        _write("run_qa_escalate.json", qa_esc.model_dump())

        # CI action + CI escalate
        ci_action_id, ci_esc_id = _pick_ci_cases(REPO_ROOT / "results" / "ci_benchmark" / "report.json")
        ci_act = Run.model_validate(ci_routes.run(CIRunRequest(case_id=ci_action_id)))
        _write("run_ci_action.json", ci_act.model_dump())

        ci_esc = Run.model_validate(ci_routes.run(CIRunRequest(case_id=ci_esc_id)))
        _write("run_ci_escalate.json", ci_esc.model_dump())

        # Verify masked -> reject + Verify correct_heal -> accept
        runs_jsonl = (
            REPO_ROOT
            / "results"
            / "healer_bench"
            / "opencode__openrouter_nvidia_nemotron-3-ultra-550b-a55b_free"
            / "runs.jsonl"
        )
        masked_id, heal_id = _pick_healer_runs(runs_jsonl)
        print(f"running live verify on masked={masked_id} and correct_heal={heal_id} ...", flush=True)
        v_rej = Run.model_validate(
            verify_routes.verify_healer_run(VerifyRunRequest(healer_run_id=masked_id, risk_tier="medium"))
        )
        _write("run_verify_reject.json", v_rej.model_dump())

        v_acc = Run.model_validate(
            verify_routes.verify_healer_run(VerifyRunRequest(healer_run_id=heal_id, risk_tier="medium"))
        )
        _write("run_verify_accept.json", v_acc.model_dump())

        inbox = [Run.model_validate(r).model_dump() for r in runs_routes.list_runs(source=None, limit=20)]
        _write("runs_inbox.json", inbox)

        mock_alerts = [
            Alert.model_validate(a).model_dump()
            for r in (qa_heal, qa_esc, ci_act, ci_esc, v_rej, v_acc)
            for a in [build_alert(r)]
            if a is not None
        ]
        _write("alerts.json", mock_alerts)

    print("all real API mocks generated and contract-validated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
