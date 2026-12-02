"""Mutation operators for the QA benchmark.

A mutant breaks one step of a working flow in a known way, so its ground truth is fixed by
construction before any run (standard mutation analysis), never typed in after seeing results.

Every mutant that needs relocation first RENAMES the CSS class the step's selector depends on, as
a refactor would. Some mutants then also break the app behind the renamed element:

| Operator               | What changes                                                | Truth             | Acceptable |
|------------------------|-------------------------------------------------------------|-------------------|------------|
| rename                 | class renamed; app works                                    | stale_selector    | heal       |
| rename_console_noise   | + a harmless console.error from an "analytics" script       | stale_selector    | heal       |
| rename_third_party_404 | + a tracking pixel on another origin returns 404            | stale_selector    | heal       |
| rename_throw           | + the handler throws before doing anything                  | likely_regression | escalate   |
| rename_noop            | + the handler silently does nothing                         | likely_regression | escalate   |
| rename_request_fail    | + the handler is replaced by a failing first-party API call | likely_regression | escalate   |
| rename_persist_fail    | + the UI updates but saving to the first-party API fails    | likely_regression | escalate   |
| slow_short             | element appears 1.6 s late (no rename)                      | flaky             | flag       |
| slow_long              | element appears 3.0 s late (no rename)                      | flaky             | flag       |
| slow_throw             | element appears 1.6 s late and its handler throws           | likely_regression | escalate   |

Mutations are injected into the running page through Playwright; no app file is changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Page, Route

from src.agents.flows import FlowStep

THIRD_PARTY_ORIGIN = "https://stats.thirdparty-analytics.example"


@dataclass(frozen=True)
class Operator:
    id: str
    cause: str
    acceptable: tuple[str, ...]
    rename: bool = False
    block: str | None = None  # "throw" | "silent" | "request": the app handler never runs
    effect: str | tuple[str, ...] | None = None  # "console_noise" | "third_party_404" | "persist_fail"
    delay_ms: int = 0  # the original element is hidden this long after the step starts
    mechanism: str = ""  # finer hidden state for the evidence model; defaults to the cause
    split: str = "dev"  # "test": combinations held out until the model was frozen

    @property
    def effects(self) -> tuple[str, ...]:
        if self.effect is None:
            return ()
        return (self.effect,) if isinstance(self.effect, str) else tuple(self.effect)

    @property
    def hidden_state(self) -> str:
        return self.mechanism or self.cause


STALE, REGRESSION, FLAKY = "stale_selector", "likely_regression", "flaky"

OPERATORS: tuple[Operator, ...] = (
    Operator("rename", STALE, ("heal",), rename=True),
    Operator("rename_console_noise", STALE, ("heal",), rename=True, effect="console_noise"),
    Operator("rename_third_party_404", STALE, ("heal",), rename=True, effect="third_party_404"),
    Operator("rename_throw", REGRESSION, ("escalate",), rename=True, block="throw", mechanism="regression_crash"),
    Operator("rename_noop", REGRESSION, ("escalate",), rename=True, block="silent", mechanism="regression_silent"),
    Operator("rename_request_fail", REGRESSION, ("escalate",), rename=True, block="request",
             mechanism="regression_request"),
    Operator("rename_persist_fail", REGRESSION, ("escalate",), rename=True, effect="persist_fail",
             mechanism="regression_save"),
    Operator("slow_short", FLAKY, ("flag",), delay_ms=1600),
    Operator("slow_long", FLAKY, ("flag",), delay_ms=3000),
    Operator("slow_throw", REGRESSION, ("escalate",), block="throw", delay_ms=1600, mechanism="regression_crash"),
    # Held-out combinations (added 2026-11-17 after the model was frozen): background noise on top
    # of real regressions, so noise cannot be learned as a sign of a harmless change.
    Operator("rename_noise_both", STALE, ("heal",), rename=True, effect=("console_noise", "third_party_404"),
             split="test"),
    Operator("rename_throw_noise", REGRESSION, ("escalate",), rename=True, block="throw",
             effect=("console_noise", "third_party_404"), mechanism="regression_crash", split="test"),
    Operator("rename_noop_noise", REGRESSION, ("escalate",), rename=True, block="silent", effect="console_noise",
             mechanism="regression_silent", split="test"),
    Operator("rename_persist_fail_noise", REGRESSION, ("escalate",), rename=True,
             effect=("persist_fail", "third_party_404"), mechanism="regression_save", split="test"),
    Operator("slow_noise", FLAKY, ("flag",), delay_ms=2200, effect="third_party_404", split="test"),
)
OPERATORS_BY_ID = {op.id: op for op in OPERATORS}

MUTANT_INSTALL_JS_PATH = Path(__file__).with_name("mutant_install.js")


def install_js_source() -> str:
    """The shared installer as a bare function expression (header comment lines removed)."""
    lines = MUTANT_INSTALL_JS_PATH.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.startswith("//")).strip()


_INSTALL_JS = install_js_source()


def install_routes(page: Page) -> None:
    """Deterministic network responses for the mutants; registered once per page."""

    def api(route: Route) -> None:
        route.fulfill(status=500, content_type="application/json", body='{"error": "internal"}')

    def third_party(route: Route) -> None:
        route.fulfill(status=404, content_type="text/plain", body="not found")

    page.route("**/api/**", api)
    page.route(f"{THIRD_PARTY_ORIGIN}/**", third_party)


def apply_mutation(page: Page, step: FlowStep, op: Operator) -> None:
    if step.mutation is None:
        raise ValueError(f"step {step.spec.id} has no mutation hook")
    page.evaluate(
        _INSTALL_JS,
        {
            "cls": step.mutation.css_class,
            "renamed": step.mutation.renamed,
            "rename": op.rename,
            "block": op.block,
            "effects": list(op.effects),
            "delayMs": op.delay_ms,
            "isFill": step.spec.action == "fill",
            "thirdParty": THIRD_PARTY_ORIGIN,
        },
    )


class OracleRelocator:
    """Validation only: returns the selector a correct relocation would give (the renamed class).

    Used to check that each mutant behaves as its label says before the real (LLM) run. Never used
    to produce benchmark results.
    """

    def __init__(self, step: FlowStep) -> None:
        if step.mutation is None:
            raise ValueError("oracle needs a mutation hook")
        self.selector = "." + step.mutation.renamed

    def relocate(self, request: object) -> str:
        return self.selector


def mutant_behaves_as_labelled(op: Operator, signals: dict) -> tuple[bool, str]:
    """Check oracle-run evidence against what the operator is supposed to cause."""
    reached = signals.get("expected_state_reached")
    page_errors = signals.get("uncaught_page_errors") or 0
    first_party = signals.get("failed_requests") or 0
    if signals.get("action_succeeded") is not True:
        return False, "the action on the true element did not succeed"
    if op.delay_ms and op.delay_ms <= 3000 and signals.get("original_resolved_after_wait") is not True:
        return False, "the delayed element was not found by the re-wait"
    if op.cause in (STALE, FLAKY):
        if reached is not True:
            return False, "the app did not reach the expected state, so this is not a harmless change"
        if page_errors or first_party:
            return False, "a harmless mutant produced a runtime failure"
        return True, "ok"
    if "persist_fail" in op.effects:
        if reached is not True or first_party < 1:
            return False, "persist_fail should update the UI and fail one first-party request"
        return True, "ok"
    if reached is not False:
        return False, "the broken handler still reached the expected state"
    return True, "ok"
