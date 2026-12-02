"""Evidence layer of the ConfidenceEngine.

1. Adapters turn a domain's ``raw_signals`` (see docs/contracts/raw_signals.md)
   into one discrete *state* per evidence group, or ``None`` when that evidence
   was not observed. This is the only domain-specific code in the engine.
2. ``SemiNaiveBayes`` combines the group states into a posterior probability
   over causes using Bayes' rule.

Adapters may pool related signals within one group (for example, the QA
runtime-failure indicators). The model treats separate groups as conditionally
independent, so correlation between groups can still affect the posterior.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from src.core.weights import DomainSpec

GroupStates = dict[str, str | None]  # group name -> observed state, or None if missing


class EvidenceAdapter(Protocol):
    group_states_spec: dict[str, tuple[str, ...]] | None  # None = defined by weights.yaml

    def group_states(self, raw_signals: Mapping[str, Any], spec: DomainSpec) -> GroupStates: ...

    def blocked_actions(
        self, raw_signals: Mapping[str, Any], context: Mapping[str, Any] | None = None
    ) -> dict[str, str]: ...


def _optional_bool(raw: Mapping[str, Any], key: str) -> bool | None:
    value = raw.get(key)
    if value is None or isinstance(value, bool):
        return value
    raise ValueError(f"raw_signals.{key} must be true, false or null, got {value!r}")


def _optional_count(raw: Mapping[str, Any], key: str) -> int | None:
    value = raw.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"raw_signals.{key} must be a non-negative integer or null, got {value!r}")
    return value


class QAAdapter:
    """Maps browser telemetry from a healed (or re-waited) test step to group states."""

    group_states_spec: dict[str, tuple[str, ...]] | None = {
        "runtime_failure": ("0", "1", "2+"),
        "state_progression": ("reached", "not_reached"),
        "background_noise": ("present", "absent"),
        "action_outcome": ("succeeded", "failed"),
        "timing": ("resolved_after_wait", "not_resolved"),
    }

    def group_states(self, raw_signals: Mapping[str, Any], spec: DomainSpec) -> GroupStates:
        page_errors = _optional_count(raw_signals, "uncaught_page_errors")
        failed_requests = _optional_count(raw_signals, "failed_requests")
        error_banner = _optional_bool(raw_signals, "error_state_shown")
        console_errors = _optional_count(raw_signals, "console_errors")
        third_party = _optional_count(raw_signals, "third_party_failed_requests")
        state_reached = _optional_bool(raw_signals, "expected_state_reached")
        action_ok = _optional_bool(raw_signals, "action_succeeded")
        resolved = _optional_bool(raw_signals, "original_resolved_after_wait")

        # Runtime-failure group: how many independent indicators fired (only observed ones count).
        observed = [s for s in (page_errors, failed_requests, error_banner) if s is not None]
        if observed:
            fired = sum(1 for s in observed if s)
            runtime = "0" if fired == 0 else "1" if fired == 1 else "2+"
        else:
            runtime = None

        def pick(flag: bool | None, yes: str, no: str) -> str | None:
            return None if flag is None else (yes if flag else no)

        return {
            "runtime_failure": runtime,
            "state_progression": pick(state_reached, "reached", "not_reached"),
            # Console errors and failed third-party requests (analytics, ads, CDNs) are common on
            # healthy pages, so they form one separate group instead of counting as runtime failures.
            "background_noise": _noise_state(console_errors, third_party),
            "action_outcome": pick(action_ok, "succeeded", "failed"),
            "timing": pick(resolved, "resolved_after_wait", "not_resolved"),
        }

    def blocked_actions(
        self, raw_signals: Mapping[str, Any], context: Mapping[str, Any] | None = None
    ) -> dict[str, str]:
        """Actions that cannot be taken at all, regardless of probabilities.

        Healing means applying a relocated selector, so it is only possible when
        exactly one element was relocated and the expected state was reached.
        Ambiguity is never resolved silently.
        """
        healed = _optional_bool(raw_signals, "selector_healed")
        matches = _optional_count(raw_signals, "relocated_match_count")
        state_reached = _optional_bool(raw_signals, "expected_state_reached")
        if state_reached is False:
            return {"heal": "expected state was not reached"}
        if healed is not True:
            return {"heal": "no relocated selector to apply (original selector was used)"}
        if matches is None:
            return {"heal": "relocated_match_count unknown"}
        if matches == 0:
            return {"heal": "relocated selector matched no element"}
        if matches > 1:
            return {"heal": f"relocated selector is ambiguous ({matches} elements match)"}
        return {}


def _noise_state(console_errors: int | None, third_party: int | None) -> str | None:
    observed = [n for n in (console_errors, third_party) if n is not None]
    if not observed:
        return None
    return "present" if any(observed) else "absent"


class DirectStateAdapter:
    """For domains whose raw_signals already name a state per group: {group: state | null}.

    Used for tests that supply group states directly.
    """

    group_states_spec: dict[str, tuple[str, ...]] | None = None

    def group_states(self, raw_signals: Mapping[str, Any], spec: DomainSpec) -> GroupStates:
        unknown = set(raw_signals) - set(spec.groups)
        if unknown:
            raise ValueError(f"raw_signals has unknown evidence groups {sorted(unknown)}")
        states: GroupStates = {}
        for name, group in spec.groups.items():
            value = raw_signals.get(name)
            if value is not None and value not in group.states:
                raise ValueError(f"raw_signals.{name}={value!r} is not one of {list(group.states)}")
            states[name] = value
        return states

    def blocked_actions(
        self, raw_signals: Mapping[str, Any], context: Mapping[str, Any] | None = None
    ) -> dict[str, str]:
        return {}


class CIAdapter:
    """Maps approved pre-rerun CI facts to evidence states and enforces commit safety."""

    group_states_spec: dict[str, tuple[str, ...]] = {
        "failure_kind": (
            "test_assertion",
            "compile_or_syntax",
            "import_or_missing_module",
            "dependency_resolution",
            "network_or_timeout",
            "runner_or_resources",
            "other",
        ),
        "dependency_change": ("changed", "unchanged"),
        "code_link": ("failing_file_touched", "not_touched"),
        "log_coverage": ("truncated", "complete"),
    }

    def group_states(self, raw_signals: Mapping[str, Any], spec: DomainSpec) -> GroupStates:
        states: GroupStates = {}
        for group in ("failure_kind", "dependency_change", "code_link"):
            value = raw_signals.get(group)
            if value is not None and value not in self.group_states_spec[group]:
                raise ValueError(
                    f"raw_signals.{group}={value!r} is not one of {list(self.group_states_spec[group])}"
                )
            states[group] = value

        truncated = _optional_bool(raw_signals, "truncated")
        states["log_coverage"] = None if truncated is None else ("truncated" if truncated else "complete")
        return states

    def blocked_actions(
        self, raw_signals: Mapping[str, Any], context: Mapping[str, Any] | None = None
    ) -> dict[str, str]:
        """Block auto-fix unless exactly one commit was attributed without ambiguity."""
        context = context or {}
        if context.get("ambiguous_commit") is True:
            return {"auto-fix": "multiple commits touch a failing file"}
        if context.get("ambiguous_commit") is not False:
            return {"auto-fix": "commit ambiguity is unknown"}
        attributed_commit = context.get("attributed_commit")
        if not isinstance(attributed_commit, str) or not attributed_commit.strip():
            return {"auto-fix": "no uniquely attributed commit"}
        return {}


PATCH_CATEGORIES = ("none", "locator_only", "wait_or_timeout", "assertion_changed", "other",
                    "test_removed_or_skipped")


class FixGateAdapter:
    """Maps a proposed test fix and the evidence of re-running it to group states (ADR 008).

    raw_signals keys (all optional; a missing key is missing evidence, FR-E6):
    - `patch_category`: one of PATCH_CATEGORIES, from the deterministic diff classifier (FR-G2)
    - `target_same_kind`: bool, whether each re-targeted action now hits the same kind of element
      (tag, type, role, label, test id; classes and ids ignored) as in the last passing run
    - `uncaught_page_errors`, `failed_requests`: counts from the patched run's trace, counted from
      the first changed step (src/browser/trace.py)
    - `console_errors`, `third_party_failed_requests`: background noise counts
    - `patched_test_status`: "passed", "failed", "skipped", ... (hard block input)
    """

    group_states_spec: dict[str, tuple[str, ...]] | None = {
        "test_change": PATCH_CATEGORIES,
        "target_identity": ("same", "different"),
        "runtime_failure": ("0", "1", "2+"),
        "background_noise": ("present", "absent"),
    }

    def group_states(self, raw_signals: Mapping[str, Any], spec: DomainSpec) -> GroupStates:
        category = raw_signals.get("patch_category")
        if category is not None and category not in PATCH_CATEGORIES:
            raise ValueError(f"raw_signals.patch_category={category!r} is not one of {list(PATCH_CATEGORIES)}")
        same = _optional_bool(raw_signals, "target_same_kind")
        page_errors = _optional_count(raw_signals, "uncaught_page_errors")
        failed_requests = _optional_count(raw_signals, "failed_requests")
        observed = [n for n in (page_errors, failed_requests) if n is not None]
        runtime = None
        if observed:
            fired = sum(1 for n in observed if n)
            runtime = "0" if fired == 0 else "1" if fired == 1 else "2+"
        return {
            "test_change": category,
            "target_identity": None if same is None else ("same" if same else "different"),
            "runtime_failure": runtime,
            "background_noise": _noise_state(
                _optional_count(raw_signals, "console_errors"),
                _optional_count(raw_signals, "third_party_failed_requests"),
            ),
        }

    def blocked_actions(
        self, raw_signals: Mapping[str, Any], context: Mapping[str, Any] | None = None
    ) -> dict[str, str]:
        """A fix can only be accepted if it makes the test pass and keeps the test (FR-G3)."""
        status = raw_signals.get("patched_test_status")
        if raw_signals.get("patch_category") == "test_removed_or_skipped":
            return {"accept": "the fix removes or skips a test"}
        if status is None:
            return {"accept": "the patched test was not re-run"}
        if status != "passed":
            return {"accept": f"the patched test does not pass ({status})"}
        return {}


@dataclass(frozen=True)
class Posterior:
    probs: dict[str, float]  # cause -> P(cause | evidence)
    log_likelihoods: dict[str, dict[str, float]]  # observed group -> cause -> ln P(state | cause)
    observed: tuple[str, ...]
    missing: tuple[str, ...]
    fit: float  # per-group geometric-mean likelihood of the best-explaining cause

    @property
    def most_probable(self) -> str:
        return max(self.probs, key=self.probs.__getitem__)


class EvidenceModel(Protocol):
    def posterior(self, spec: DomainSpec, states: GroupStates) -> Posterior: ...


class SemiNaiveBayes:
    """ln P(cause | E) = ln P(cause) + sum over observed groups of ln P(state | cause), normalised.

    Missing groups are marginalised out: they contribute nothing, rather than
    being assumed "fine".
    """

    def posterior(self, spec: DomainSpec, states: GroupStates) -> Posterior:
        log_post = {h: math.log(spec.priors[h]) for h in spec.hypotheses}
        log_lik_total = dict.fromkeys(spec.hypotheses, 0.0)
        contributions: dict[str, dict[str, float]] = {}
        observed, missing = [], []

        for name, group in spec.groups.items():
            state = states.get(name)
            if state is None:
                missing.append(name)
                continue
            observed.append(name)
            contributions[name] = {}
            for h in spec.hypotheses:
                ll = math.log(group.likelihoods[h][state])
                contributions[name][h] = ll
                log_post[h] += ll
                log_lik_total[h] += ll

        # Normalise in log space (log-sum-exp) for numerical stability.
        top = max(log_post.values())
        z = top + math.log(sum(math.exp(v - top) for v in log_post.values()))
        probs = {h: math.exp(v - z) for h, v in log_post.items()}

        fit = math.exp(max(log_lik_total.values()) / len(observed)) if observed else 0.0
        return Posterior(
            probs=probs,
            log_likelihoods=contributions,
            observed=tuple(observed),
            missing=tuple(missing),
            fit=fit,
        )
