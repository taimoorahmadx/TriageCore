"""Gate fitting (src/eval/gate_fit.py) on synthetic rows: what each group learns from."""

from __future__ import annotations

from src.eval.gate_fit import fit_tables, hidden_state


def row(healer, cause, mechanism, category, failed_requests, outcome="masked"):
    return {"id": f"a/s/{healer}{category}{failed_requests}", "app": "a", "healer": healer, "cause": cause,
            "mechanism": mechanism, "outcome": outcome,
            "gate": {"risk_tier": "low", "raw_signals": {"patch_category": category, "failed_requests": failed_requests,
                                                         "uncaught_page_errors": 0, "patched_test_status": "passed"}}}


def test_patch_groups_learn_only_from_real_healers(gate_engine):
    base = gate_engine.weights.domain("fix_gate")
    rows = [row("oracle_locator", "likely_regression", "regression_save", "locator_only", 1)] * 5
    spec, notes = fit_tables(rows, base)
    assert notes["test_change"].startswith("NOT FITTED")
    assert spec.groups["test_change"] is base.groups["test_change"]  # kept as it was
    assert notes["runtime_failure"].startswith("fitted on 5 rows")

    rows += [row("opencode:m", "likely_regression", "regression_crash", "assertion_changed", 0)] * 3
    spec, notes = fit_tables(rows, base)
    assert notes["test_change"].startswith("fitted on 3 rows")


def test_hidden_state_uses_the_mechanism():
    assert hidden_state({"cause": "stale_selector", "mechanism": "stale_selector"}) == "stale_test"
    assert hidden_state({"cause": "likely_regression", "mechanism": "regression_silent"}) == "regression_silent"
