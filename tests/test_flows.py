"""Flow files, the flow patch, healed selectors, background noise and the fitting step."""

from pathlib import Path

import pytest

from src.agents.flow_runner import flow_patch, healed_selector
from src.agents.flows import load_flow, parse_flow
from src.core.engine import ConfidenceEngine
from src.core.evidence import QAAdapter
from src.eval.mutants import OPERATORS, mutant_behaves_as_labelled
from src.eval.qa_fit import fit_tables

REPO = Path(__file__).resolve().parents[1]
FLOW = REPO / "tests" / "flows" / "todomvc.yaml"
SYNTHETIC = REPO / "tests" / "fixtures" / "weights_synthetic.yaml"


def test_todomvc_flow_loads():
    flow = load_flow(FLOW)
    assert [a.id for a in flow.apps][:2] == ["vanilla", "react"]
    first = flow.steps[0].spec
    assert first.action == "fill" and first.press == "Enter" and first.value == "Buy milk"
    assert sum(s.mutation is not None for s in flow.steps) == 5


@pytest.mark.parametrize(
    "step, message",
    [
        ({"id": "a", "intent": "x", "selector": "#a", "action": "drag"}, "action must be one of"),
        ({"id": "a", "intent": "x", "selector": "#a", "action": "fill"}, "needs 'value'"),
        ({"id": "a", "intent": "x", "selector": "#a", "risk_tier": "extreme"}, "risk_tier"),
        ({"id": "a", "intent": "x", "selector": "#a", "expect": {"selector": "#b", "state": "gone"}}, "expect.state"),
        ({"id": "a", "selector": "#a"}, "'intent' is required"),
    ],
)
def test_invalid_steps_are_rejected(step, message):
    with pytest.raises(ValueError, match=message):
        parse_flow({"steps": [step]})


def test_duplicate_step_ids_are_rejected():
    step = {"id": "a", "intent": "x", "selector": "#a"}
    with pytest.raises(ValueError, match="unique"):
        parse_flow({"steps": [step, step]})


def test_healed_selector_keeps_the_container_scope():
    assert healed_selector({"proposed_selector": ".x", "relocation_scope": "li.row"}) == "li.row >> .x"
    assert healed_selector({"proposed_selector": ".x", "relocation_scope": None}) == ".x"
    assert healed_selector({"proposed_selector": None}) is None


def test_flow_patch_changes_only_that_steps_selector(tmp_path):
    path = tmp_path / "flow.yaml"
    path.write_text(
        "steps:\n"
        "  - id: one\n    intent: x\n    selector: .same\n"
        "  - id: two\n    intent: y\n    selector: .same\n"
    )
    patch = flow_patch(path, "two", ".same", "li >> .new")
    assert patch is not None
    assert "-    selector: .same" in patch and "+    selector: 'li >> .new'" in patch
    assert patch.count("\n-") == 1  # one line removed (excluding the --- header)
    assert path.read_text().count(".same") == 2  # file untouched
    assert flow_patch(path, "two", ".other", ".new") is None  # original does not match: no patch


def test_third_party_failures_are_background_noise_not_runtime_failures():
    states = QAAdapter().group_states(
        {"uncaught_page_errors": 0, "failed_requests": 0, "error_state_shown": None,
         "third_party_failed_requests": 2, "console_errors": 0},
        None,  # type: ignore[arg-type]
    )
    assert states["runtime_failure"] == "0"
    assert states["background_noise"] == "present"


def _row(operator, **signals):
    return {"operator": operator, "raw_signals": signals}


def test_fit_counts_observed_states_per_mechanism_with_add_one_smoothing():
    base = ConfidenceEngine(SYNTHETIC).weights.domain("qa")
    rows = [
        _row("rename", expected_state_reached=True),
        _row("rename", expected_state_reached=True),
        _row("rename"),  # unobserved: does not count
        _row("rename_noop", expected_state_reached=False),
    ]
    spec = fit_tables(rows, base)
    table = spec.groups["state_progression"].likelihoods
    assert table["stale_selector"] == pytest.approx({"reached": 3 / 4, "not_reached": 1 / 4})
    assert table["regression_silent"] == pytest.approx({"reached": 1 / 3, "not_reached": 2 / 3})
    assert table["regression_crash"] == pytest.approx({"reached": 1 / 2, "not_reached": 1 / 2})  # no data
    assert spec.cause("regression_silent") == "likely_regression"
    # Causes are equally likely a priori; a cause's mechanisms share its prior.
    assert spec.by_cause(spec.priors) == pytest.approx({c: 1 / 3 for c in spec.causes})
    assert spec.priors["regression_crash"] == pytest.approx(1 / 12)
    # Background noise is never fitted: identical rows for every hidden state.
    noise = spec.groups["background_noise"].likelihoods
    assert all(row == noise["stale_selector"] for row in noise.values())
    # Costs are policy, never fitted; a mechanism costs what its cause costs.
    assert spec.loss["low"]["heal"]["regression_save"] == base.loss["low"]["heal"]["likely_regression"]


def test_every_operator_label_is_a_known_cause_and_action():
    for op in OPERATORS:
        assert op.cause in {"stale_selector", "likely_regression", "flaky"}
        assert set(op.acceptable) <= {"heal", "flag", "escalate"}
        assert (op.cause == "likely_regression") == (op.acceptable == ("escalate",))


def test_validation_rejects_a_regression_mutant_that_still_works():
    throw = next(op for op in OPERATORS if op.id == "rename_throw")
    ok, why = mutant_behaves_as_labelled(throw, {"action_succeeded": True, "expected_state_reached": True})
    assert not ok and "still reached" in why
