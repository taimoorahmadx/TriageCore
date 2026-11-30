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

_INSTALL_JS = """
(args) => {
  const { cls, renamed, rename, block, effects, delayMs, isFill, thirdParty } = args;
  const hook = rename ? renamed : cls;
  if (rename) {
    // A refactor renames the stylesheet too: copy every rule that uses the old class.
    const escaped = cls.replace(/[.*+?^${}()|[\\]\\\\-]/g, '\\\\$&');
    const uses = new RegExp('\\\\.' + escaped + '(?![\\\\w-])');
    const usesAll = new RegExp('\\\\.' + escaped + '(?![\\\\w-])', 'g');
    for (const sheet of Array.from(document.styleSheets)) {
      let rules;
      try { rules = Array.from(sheet.cssRules); } catch (err) { continue; }
      const copies = rules.filter((r) => r.selectorText && uses.test(r.selectorText))
                          .map((r) => r.cssText.replace(usesAll, '.' + renamed));
      for (const text of copies) { try { sheet.insertRule(text, sheet.cssRules.length); } catch (err) {} }
    }
    const apply = () => document.querySelectorAll('.' + CSS.escape(cls)).forEach((el) => {
      el.classList.remove(cls);
      el.classList.add(renamed);
    });
    apply();
    new MutationObserver(apply).observe(document.documentElement,
      { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
  }
  if (delayMs > 0) {
    const style = document.createElement('style');
    style.textContent = '.' + CSS.escape(cls) + ' { display: none !important; }';
    document.head.append(style);
    setTimeout(() => style.remove(), delayMs);
  }
  const onHook = (e) => e.target instanceof Element && e.target.closest('.' + CSS.escape(hook));
  const isCommit = (e) => isFill ? (e.type === 'keydown' && e.key === 'Enter') : e.type === 'click';
  const once = () => { let done = false; return (fn) => { if (!done) { done = true; fn(); } }; };
  const fireOnce = once();
  const effectOnce = once();
  const failingSave = () => fetch('api/todos', { method: 'POST', body: '{}' }).catch(() => {});
  if (effects.length) {
    const run = () => {
      if (effects.includes('console_noise')) console.error('[analytics] Failed to flush event queue: quota exceeded');
      if (effects.includes('third_party_404')) { const img = new Image(); img.src = thirdParty + '/collect?e=' + Date.now(); }
      if (effects.includes('persist_fail')) failingSave();
    };
    // Capture phase on window: runs before any blocking listener and before the app, and an app
    // calling stopPropagation cannot hide it. The timeout lets the app's handler run first.
    window.addEventListener(isFill ? 'keydown' : 'click', (e) => {
      if (onHook(e) && isCommit(e)) effectOnce(() => setTimeout(run, 30));
    }, true);
  }
  if (block) {
    const events = isFill ? ['keydown', 'keypress', 'keyup', 'input', 'change']
                          : ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'];
    const stop = (e) => {
      if (!onHook(e)) return;
      e.stopImmediatePropagation();
      e.preventDefault();
      if (!isCommit(e)) return;
      if (block === 'throw') fireOnce(() => { throw new TypeError("Cannot read properties of undefined (reading 'completed')"); });
      if (block === 'request') fireOnce(failingSave);
    };
    events.forEach((type) => window.addEventListener(type, stop, true));
  }
}
"""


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
