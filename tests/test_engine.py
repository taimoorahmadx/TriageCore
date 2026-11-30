"""Tests for the ConfidenceEngine (Bayesian diagnosis + minimum-expected-loss decision).

All numbers come from tests/fixtures/weights_synthetic.yaml, which are synthetic
values chosen so the arithmetic can be checked by hand. They test the engine's
mathematics and invariants, not the project's real weights.
"""

import time
from pathlib import Path

import pytest
import yaml

from src.core.engine import ConfidenceEngine
from src.core.evidence import Posterior
from src.core.models import ConfidenceEngineInput, ConfidenceEngineOutput
from src.core.weights import ACTIONS, CLASSIFICATIONS, implied_threshold, load_weights
from tests.conftest import SYNTHETIC_WEIGHTS, qa_evidence

# Evidence for a clean, successful heal: no errors, expected state reached.
CLEAN = dict(
    uncaught_page_errors=0,
    failed_requests=0,
    error_state_shown=False,
    expected_state_reached=True,
    console_errors=0,
    action_succeeded=True,
    original_resolved_after_wait=False,
)


def posterior_of(engine, evidence):
    spec = engine.weights.domain(evidence.source)
    states = engine.adapters[evidence.source].group_states(evidence.raw_signals, spec)
    return engine.model.posterior(spec, states)


def test_rerun_is_a_valid_action():
    output = ConfidenceEngineOutput(
        classification="flaky",
        diagnosis_reliable=True,
        confidence_score=90,
        reasoning_trace="CI failure classified as intermittent.",
        recommended_action="rerun",
    )
    assert output.recommended_action == "rerun"


# (a) The engine reproduces a posterior computed by hand.
def test_posterior_matches_hand_calculation(engine):
    # Evidence: page error + error banner (runtime_failure = "2+"), expected state NOT reached.
    # Unnormalised P(cause) * P(2+ | cause) * P(not_reached | cause):
    #   stale:      0.6 * 0.02 * 0.1 = 0.0012
    #   regression: 0.3 * 0.50 * 0.8 = 0.1200
    #   flaky:      0.1 * 0.05 * 0.5 = 0.0025      total = 0.1237
    ev = qa_evidence(uncaught_page_errors=1, error_state_shown=True, expected_state_reached=False)
    p = posterior_of(engine, ev).probs
    assert p["stale_selector"] == pytest.approx(0.0012 / 0.1237)
    assert p["likely_regression"] == pytest.approx(0.1200 / 0.1237)
    assert p["flaky"] == pytest.approx(0.0025 / 0.1237)

    out = engine.evaluate(ev)
    assert out.classification == "likely_regression"
    assert out.recommended_action == "escalate"


# (b) Missing evidence is marginalised out: it changes nothing and is never read as "fine".
def test_missing_group_leaves_posterior_unchanged(engine):
    base = qa_evidence(uncaught_page_errors=0, expected_state_reached=True)
    with_null = qa_evidence(uncaught_page_errors=0, expected_state_reached=True, console_errors=None)
    assert posterior_of(engine, base).probs == pytest.approx(posterior_of(engine, with_null).probs)

    absent = qa_evidence(uncaught_page_errors=0, expected_state_reached=True, console_errors=0)
    assert posterior_of(engine, absent).probs != pytest.approx(posterior_of(engine, base).probs)


# (c) Monotonicity: adding a failure indicator never makes "harmless rename" more likely.
def test_adding_failure_signal_never_raises_p_stale(engine):
    steps = [
        dict(CLEAN),
        {**CLEAN, "uncaught_page_errors": 1},
        {**CLEAN, "uncaught_page_errors": 1, "error_state_shown": True},
        {**CLEAN, "uncaught_page_errors": 1, "error_state_shown": True, "expected_state_reached": False},
    ]
    p_stale = [posterior_of(engine, qa_evidence(**s)).probs["stale_selector"] for s in steps]
    assert p_stale == sorted(p_stale, reverse=True)


# (d) The general loss-matrix policy reduces to the threshold tau = C_mask / (C_mask + C_escalate).
def test_policy_matches_threshold_formula(engine):
    spec = engine.weights.domain("qa")
    # Low tier: heal wrong costs 10 (masking), escalating a harmless rename costs 1 -> tau = 10/11.
    tau = implied_threshold(spec, "low", "heal")
    assert tau == pytest.approx(10 / 11)

    def decide(p_stale):
        post = Posterior(
            probs={"stale_selector": p_stale, "likely_regression": 1 - p_stale, "flaky": 0.0},
            log_likelihoods={}, observed=("x",), missing=(), fit=1.0,
        )
        return engine.policy.decide(spec, post, "low", {"flag": "isolate heal vs escalate"}).action

    assert decide(tau + 0.001) == "heal"
    assert decide(tau - 0.001) == "escalate"


# (e) The SAME engine handles CI's four causes using only pre-rerun evidence.
def test_shared_engine_handles_four_cause_ci_domain(engine):
    def ci(raw_signals, **context):
        return ConfidenceEngineInput(
            evidence_type="ci_log",
            source="ci",
            raw_signals=raw_signals,
            context={"risk_tier": "default", **context},
        )

    dep = engine.evaluate(
        ci(
            {
                "failure_kind": "import_or_missing_module",
                "dependency_change": "changed",
                "code_link": "failing_file_touched",
                "truncated": False,
            },
            attributed_commit="abc123",
            ambiguous_commit=False,
        )
    )
    assert dep.classification == "dependency"
    assert dep.recommended_action == "auto-fix"

    flaky = engine.evaluate(
        ci(
            {
                "failure_kind": "network_or_timeout",
                "dependency_change": "unchanged",
                "code_link": "not_touched",
                "truncated": False,
            },
            attributed_commit=None,
            ambiguous_commit=False,
        )
    )
    assert flaky.classification == "flaky"
    assert flaky.recommended_action == "rerun"

    bug = engine.evaluate(
        ci(
            {
                "failure_kind": "test_assertion",
                "dependency_change": "unchanged",
                "code_link": "failing_file_touched",
                "truncated": False,
            },
            attributed_commit="def456",
            ambiguous_commit=False,
        )
    )
    assert bug.classification == "bug"
    assert bug.diagnosis_reliable is True
    assert bug.recommended_action == "escalate"


def test_ci_bug_diagnosis_escalates_because_acting_costs_more(engine):
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log",
        source="ci",
        raw_signals={
            "failure_kind": "test_assertion",
            "dependency_change": "unchanged",
            "code_link": "failing_file_touched",
            "truncated": False,
        },
        context={"risk_tier": "default", "attributed_commit": "def456", "ambiguous_commit": False},
    )

    output, details = engine.evaluate_detailed(evidence)

    assert output.classification == "bug"
    assert output.recommended_action == "escalate"
    # No hard-coded rule: escalation wins on expected loss, and the trace shows the numbers.
    assert not details["blocked"]
    losses = details["expected_loss"]
    assert losses["escalate"] < losses["rerun"] and losses["escalate"] < losses["auto-fix"]


def test_diagnosis_reliable_is_false_when_no_evidence_is_observed(engine):
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log", source="ci",
        raw_signals={"failure_kind": None, "dependency_change": None, "code_link": None, "truncated": None},
        context={"risk_tier": "default", "attributed_commit": None, "ambiguous_commit": None},
    )

    output = engine.evaluate(evidence)

    assert output.diagnosis_reliable is False


def test_diagnosis_reliable_is_false_for_uniform_posterior(tmp_path):
    weights = yaml.safe_load(SYNTHETIC_WEIGHTS.read_text(encoding="utf-8"))
    for cause in weights["ci"]["groups"]["log_coverage"]["likelihoods"]:
        weights["ci"]["groups"]["log_coverage"]["likelihoods"][cause] = {"truncated": 0.1, "complete": 0.9}
    weights_path = tmp_path / "weights.yaml"
    weights_path.write_text(yaml.safe_dump(weights), encoding="utf-8")
    uniform_engine = ConfidenceEngine(weights_path)
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log", source="ci",
        raw_signals={"failure_kind": None, "dependency_change": None, "code_link": None, "truncated": False},
        context={"risk_tier": "default", "attributed_commit": None, "ambiguous_commit": None},
    )

    output, details = uniform_engine.evaluate_detailed(evidence)

    assert details["posterior"] == pytest.approx({"flaky": 0.25, "dependency": 0.25, "bug": 0.25, "infra": 0.25})
    assert output.diagnosis_reliable is False


def test_diagnosis_reliable_is_false_below_fit_floor(tmp_path):
    weights = yaml.safe_load(SYNTHETIC_WEIGHTS.read_text(encoding="utf-8"))
    weights["thresholds"]["ci"]["unknown_pattern_floor"] = 0.99
    weights_path = tmp_path / "weights.yaml"
    weights_path.write_text(yaml.safe_dump(weights), encoding="utf-8")
    high_floor_engine = ConfidenceEngine(weights_path)
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log", source="ci",
        raw_signals={"failure_kind": "other", "dependency_change": "changed", "code_link": "not_touched", "truncated": False},
        context={"risk_tier": "default", "attributed_commit": "abc123", "ambiguous_commit": False},
    )

    output, details = high_floor_engine.evaluate_detailed(evidence)

    assert output.diagnosis_reliable is False
    assert details["diagnosis_reliability_reason"].startswith("Evidence fit ")


def test_ambiguous_commit_blocks_ci_auto_fix(engine):
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log",
        source="ci",
        raw_signals={
            "failure_kind": "import_or_missing_module",
            "dependency_change": "changed",
            "code_link": "failing_file_touched",
            "truncated": False,
        },
        context={"risk_tier": "default", "attributed_commit": None, "ambiguous_commit": True},
    )

    output, details = engine.evaluate_detailed(evidence)

    assert details["blocked"]["auto-fix"] == "multiple commits touch a failing file"
    assert output.recommended_action != "auto-fix"


def test_all_null_ci_facts_escalate(engine):
    evidence = ConfidenceEngineInput(
        evidence_type="ci_log",
        source="ci",
        raw_signals={
            "failure_kind": None,
            "dependency_change": None,
            "code_link": None,
            "truncated": None,
        },
        context={"risk_tier": "default", "attributed_commit": None, "ambiguous_commit": False},
    )

    output = engine.evaluate(evidence)

    assert output.recommended_action == "escalate"

# (f) Gates: no element, or an ambiguous match, makes healing impossible regardless of probability.
@pytest.mark.parametrize("matches", [0, 2, 5])
def test_unusable_relocation_blocks_heal(engine, matches):
    out = engine.evaluate(qa_evidence(**{**CLEAN, "relocated_match_count": matches}))
    assert out.recommended_action != "heal"
    assert "Blocked: heal" in out.reasoning_trace


def test_expected_state_not_reached_blocks_heal(engine):
    out = engine.evaluate(qa_evidence(**{**CLEAN, "expected_state_reached": False}))
    assert out.recommended_action != "heal"
    assert "Blocked: heal (expected state was not reached)" in out.reasoning_trace


def test_unknown_expected_state_does_not_trigger_hard_block(engine):
    blocked = engine.adapters["qa"].blocked_actions(
        {"selector_healed": True, "relocated_match_count": 1, "expected_state_reached": None}
    )
    assert "heal" not in blocked


# (g) classification is always a diagnosis, never an action.
def test_classification_is_never_an_action(engine):
    cases = [CLEAN, {**CLEAN, "uncaught_page_errors": 2}, {**CLEAN, "original_resolved_after_wait": True}]
    for signals in cases:
        out = engine.evaluate(qa_evidence(**signals))
        assert out.classification in CLASSIFICATIONS
        assert out.classification not in ACTIONS


# (h) Missing or incomplete weights fail loudly; nothing is defaulted.
def _write(tmp_path: Path, data) -> Path:
    path = tmp_path / "weights.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _synthetic():
    return yaml.safe_load(SYNTHETIC_WEIGHTS.read_text(encoding="utf-8"))


def test_missing_weights_file_raises(tmp_path):
    with pytest.raises(RuntimeError, match="not found"):
        ConfidenceEngine(tmp_path / "nope.yaml")


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d["qa"]["priors"].update(flaky=None), "not filled in"),
        (lambda d: d["qa"]["priors"].update(flaky=0.5), "must sum to 1"),
        (lambda d: d["qa"]["groups"]["timing"]["likelihoods"]["flaky"].update(resolved_after_wait=1.0), "strictly between"),
        (lambda d: d["qa"]["groups"]["state_progression"]["likelihoods"].pop("flaky"), "missing"),
        (lambda d: d["qa"]["hypotheses"].append("cosmic_rays"), "classification enum"),
        (lambda d: d["thresholds"]["qa"]["loss"]["low"].pop("escalate"), "missing"),
        (lambda d: d.pop("thresholds"), "required top-level section"),
    ],
)
def test_incomplete_weights_raise(tmp_path, mutate, message):
    data = _synthetic()
    mutate(data)
    with pytest.raises(RuntimeError, match=message):
        load_weights(_write(tmp_path, data))


def test_weights_must_match_adapter_groups(tmp_path):
    data = _synthetic()
    data["qa"]["groups"].pop("timing")
    with pytest.raises(RuntimeError, match="do not match the adapter"):
        ConfidenceEngine(_write(tmp_path, data))


def test_disabled_domain_refuses_to_evaluate(tmp_path):
    data = _synthetic()
    data["ci"] = {"enabled": False}
    engine = ConfidenceEngine(_write(tmp_path, data))
    with pytest.raises(RuntimeError, match="disabled"):
        engine.evaluate(ConfidenceEngineInput(evidence_type="x", source="ci", raw_signals={}, context={"risk_tier": "default"}))


# (i) Correlated signals from one fault count once: 2 or 3 indicators give the same group state.
def test_correlated_signals_counted_once(engine):
    two = qa_evidence(uncaught_page_errors=1, error_state_shown=True, failed_requests=0)
    three = qa_evidence(uncaught_page_errors=1, error_state_shown=True, failed_requests=4)
    assert posterior_of(engine, two).probs == pytest.approx(posterior_of(engine, three).probs)
    # A naive product of three separate penalties would have pushed "three" further down.
    p = posterior_of(engine, three).probs
    unnorm = {"stale_selector": 0.6 * 0.02, "likely_regression": 0.3 * 0.50, "flaky": 0.1 * 0.05}
    assert p["likely_regression"] == pytest.approx(unnorm["likely_regression"] / sum(unnorm.values()))


# (j) Every output validates against the contract's Pydantic model.
def test_outputs_validate_against_contract(engine):
    out = engine.evaluate(qa_evidence(**CLEAN))
    assert isinstance(out, ConfidenceEngineOutput)
    ConfidenceEngineOutput.model_validate(out.model_dump())
    assert 0 <= out.confidence_score <= 100


# (k) A selector that appears after waiting is timing flakiness: flag it, never heal it.
def test_resolved_after_wait_is_flaky_and_flagged(engine):
    ev = qa_evidence(
        selector_healed=False,
        relocated_match_count=None,
        original_resolved_after_wait=True,
        uncaught_page_errors=0,
        expected_state_reached=True,
        action_succeeded=True,
    )
    out = engine.evaluate(ev)
    assert out.classification == "flaky"
    assert out.recommended_action == "flag"


# (l) Risk tiers: the same evidence heals on a reversible step but escalates on an irreversible one.
def test_same_evidence_heals_low_risk_but_escalates_high_risk(engine):
    noisy_but_working = {**CLEAN, "console_errors": 3}  # harmless console noise, everything else fine
    low = engine.evaluate(qa_evidence("low", **noisy_but_working))
    high = engine.evaluate(qa_evidence("high", **noisy_but_working))
    assert low.classification == high.classification == "stale_selector"
    assert low.recommended_action == "heal"
    assert high.recommended_action == "escalate"


def test_clean_heal_is_healed(engine):
    out = engine.evaluate(qa_evidence(**CLEAN))
    assert out.classification == "stale_selector"
    assert out.recommended_action == "heal"
    assert out.confidence_score >= 90


def test_reasoning_trace_shows_expected_losses_without_break_even(engine):
    out = engine.evaluate(qa_evidence(**CLEAN))
    assert "expected loss:" in out.reasoning_trace
    assert "Decision:" in out.reasoning_trace
    assert "Break-even:" not in out.reasoning_trace


def test_no_evidence_escalates(engine):
    out = engine.evaluate(qa_evidence())
    assert out.recommended_action == "escalate"
    assert out.diagnosis_reliable is False
    assert "no evidence observed" in out.reasoning_trace


def test_unrecognised_pattern_escalates(tmp_path):
    data = _synthetic()
    data["thresholds"]["qa"]["unknown_pattern_floor"] = 0.95  # only near-perfect fits accepted
    engine = ConfidenceEngine(_write(tmp_path, data))
    out = engine.evaluate(qa_evidence(**{**CLEAN, "action_succeeded": False}))
    assert out.recommended_action == "escalate"
    assert out.diagnosis_reliable is False
    assert "unrecognised evidence pattern" in out.reasoning_trace


def test_bad_input_is_rejected(engine):
    with pytest.raises(ValueError, match="risk_tier"):
        engine.evaluate(ConfidenceEngineInput(evidence_type="x", source="qa", raw_signals={}, context={}))
    with pytest.raises(ValueError, match="non-negative integer"):
        engine.evaluate(qa_evidence(uncaught_page_errors="lots"))


# NFR: decision latency well under 200 ms.
def test_decision_latency_under_200ms(engine):
    ev = qa_evidence(**CLEAN)
    start = time.perf_counter()
    for _ in range(200):
        engine.evaluate(ev)
    per_call_ms = (time.perf_counter() - start) * 1000 / 200
    assert per_call_ms < 200


MECHANISM_WEIGHTS = """
qa:
  hypotheses: [stale_selector, likely_regression, flaky]
  mechanisms:
    likely_regression: [regression_crash, regression_silent]
  priors: {stale_selector: 0.5, likely_regression: 0.25, flaky: 0.25}
  groups:
    runtime_failure:
      states: ["0", "1", "2+"]
      likelihoods:
        stale_selector:    {"0": 0.9, "1": 0.05, "2+": 0.05}
        regression_crash:  {"0": 0.05, "1": 0.9, "2+": 0.05}
        regression_silent: {"0": 0.9, "1": 0.05, "2+": 0.05}
        flaky:             {"0": 0.9, "1": 0.05, "2+": 0.05}
    state_progression:
      states: [reached, not_reached]
      likelihoods:
        stale_selector:    {reached: 0.9, not_reached: 0.1}
        regression_crash:  {reached: 0.1, not_reached: 0.9}
        regression_silent: {reached: 0.1, not_reached: 0.9}
        flaky:             {reached: 0.9, not_reached: 0.1}
    background_noise:
      states: [present, absent]
      likelihoods:
        stale_selector:    uninformative
        regression_crash:  uninformative
        regression_silent: uninformative
        flaky:             uninformative
    action_outcome:
      states: [succeeded, failed]
      likelihoods:
        stale_selector:    uninformative
        regression_crash:  uninformative
        regression_silent: uninformative
        flaky:             uninformative
    timing:
      states: [resolved_after_wait, not_resolved]
      likelihoods:
        stale_selector:    {resolved_after_wait: 0.1, not_resolved: 0.9}
        regression_crash:  {resolved_after_wait: 0.1, not_resolved: 0.9}
        regression_silent: {resolved_after_wait: 0.1, not_resolved: 0.9}
        flaky:             {resolved_after_wait: 0.9, not_resolved: 0.1}
  actions:
    heal: [stale_selector]
    flag: [flaky]
thresholds:
  qa:
    unknown_pattern_floor: 0.01
    loss:
      low:
        heal:     {stale_selector: 0, likely_regression: 10, flaky: 3}
        flag:     {stale_selector: 1, likely_regression: 10, flaky: 0}
        escalate: {stale_selector: 1, likely_regression: 0, flaky: 1}
"""


def _mechanism_weights(tmp_path, text: str = MECHANISM_WEIGHTS) -> Path:
    """The synthetic weights with the qa section replaced (the loader requires every section)."""
    data = yaml.safe_load(Path(SYNTHETIC_WEIGHTS).read_text())
    qa = yaml.safe_load(text)
    data["qa"], data["thresholds"]["qa"] = qa["qa"], qa["thresholds"]["qa"]
    path = tmp_path / "weights.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def test_mechanisms_are_reported_as_their_cause(tmp_path):
    path = _mechanism_weights(tmp_path)
    engine = ConfidenceEngine(path)
    spec = engine.weights.domain("qa")
    assert spec.hypotheses == ("stale_selector", "regression_crash", "regression_silent", "flaky")
    assert spec.priors["regression_crash"] == pytest.approx(0.125)  # cause prior shared evenly
    assert spec.loss["low"]["heal"]["regression_silent"] == 10  # cost written per cause
    assert spec.correct_under["heal"] == frozenset({"stale_selector"})

    crash = {"selector_healed": True, "relocated_match_count": 1, "action_succeeded": True,
             "uncaught_page_errors": 1, "failed_requests": 0, "error_state_shown": False,
             "expected_state_reached": False, "original_resolved_after_wait": False}
    out, details = engine.evaluate_detailed(ConfidenceEngineInput(
        evidence_type="playwright_step", source="qa", raw_signals=crash, context={"risk_tier": "low"}))
    assert out.classification == "likely_regression"  # never a mechanism name
    assert out.recommended_action == "escalate"
    assert set(details["posterior"]) == {"stale_selector", "likely_regression", "flaky"}
    assert details["mechanisms"]["regression_crash"] > details["mechanisms"]["regression_silent"]
    assert details["posterior"]["likely_regression"] == pytest.approx(
        details["mechanisms"]["regression_crash"] + details["mechanisms"]["regression_silent"])
    assert "Mechanisms:" in out.reasoning_trace


def test_mechanisms_of_an_unknown_cause_are_rejected(tmp_path):
    path = _mechanism_weights(tmp_path, MECHANISM_WEIGHTS.replace(
        "    likely_regression: [regression_crash, regression_silent]",
        "    infra: [regression_crash, regression_silent]"))
    with pytest.raises(RuntimeError, match="mechanisms"):
        ConfidenceEngine(path)
