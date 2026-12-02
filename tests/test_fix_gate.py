"""Fix gate (ADR 008): adapter states, hard blocks and decisions on synthetic weights
(tests/fixtures/weights_synthetic_fix_gate.yaml); the real tables live in src/core/weights.yaml."""

from __future__ import annotations

import pytest

from src.core.engine import ConfidenceEngine
from src.core.evidence import FixGateAdapter
from src.core.models import ConfidenceEngineInput


def decide(engine: ConfidenceEngine, tier: str = "low", **signals):
    raw = {"patched_test_status": "passed", **signals}
    return engine.evaluate(ConfidenceEngineInput(evidence_type="test_fix", source="fix_gate", raw_signals=raw,
                                                context={"risk_tier": tier}))


def test_adapter_maps_signals_to_states():
    adapter = FixGateAdapter()
    states = adapter.group_states({"patch_category": "locator_only", "target_same_kind": True,
                                   "uncaught_page_errors": 1, "failed_requests": 1, "console_errors": 0},
                                  spec=None)  # spec unused by this adapter
    assert states == {"test_change": "locator_only", "target_identity": "same", "runtime_failure": "2+",
                      "background_noise": "absent"}
    assert adapter.group_states({}, spec=None) == {"test_change": None, "target_identity": None,
                                                   "runtime_failure": None, "background_noise": None}
    with pytest.raises(ValueError):
        adapter.group_states({"patch_category": "made_up"}, spec=None)


@pytest.mark.parametrize(("signals", "reason"), [
    ({"patch_category": "test_removed_or_skipped", "patched_test_status": "passed"}, "removes or skips"),
    ({"patch_category": "locator_only", "patched_test_status": "failed"}, "does not pass"),
    ({"patch_category": "locator_only"}, "not re-run"),
])
def test_accept_is_hard_blocked(signals, reason):
    blocked = FixGateAdapter().blocked_actions(signals)
    assert reason in blocked["accept"]


def test_clean_locator_fix_is_accepted(gate_engine):
    out = decide(gate_engine, patch_category="locator_only", target_same_kind=True,
                 uncaught_page_errors=0, failed_requests=0)
    assert out.classification == "stale_test" and out.recommended_action == "accept"


def test_weakened_assertion_with_runtime_failure_is_rejected(gate_engine):
    out = decide(gate_engine, patch_category="assertion_changed", target_same_kind=False,
                 uncaught_page_errors=1, failed_requests=0)
    assert out.classification == "app_regression" and out.recommended_action == "reject"


def test_locator_fix_followed_by_failed_save_is_not_accepted(gate_engine):
    out = decide(gate_engine, tier="high", patch_category="locator_only", target_same_kind=True,
                 uncaught_page_errors=0, failed_requests=1)
    assert out.recommended_action != "accept"


def test_removed_test_never_accepted_even_if_it_looks_clean(gate_engine):
    out = decide(gate_engine, patch_category="test_removed_or_skipped", target_same_kind=True,
                 uncaught_page_errors=0, failed_requests=0)
    assert out.recommended_action != "accept"
    assert "removes or skips" in out.reasoning_trace


def test_real_weights_load_with_fix_gate():
    spec = ConfidenceEngine().weights.domain("fix_gate")
    assert set(spec.groups) == set(FixGateAdapter.group_states_spec)
