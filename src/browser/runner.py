"""Browser evidence collector for the QA agent (Milestone 2).

For one test step whose selector may be broken, it:

1. tries the original selector;
2. if that fails, re-tries the ORIGINAL selector with growing pauses (a slow page, not a rename?);
3. if it still fails, asks the relocator (Groq) for a new selector and counts how many
   elements it matches;
4. clicks (only if exactly one target exists), then watches what happens for a short
   window: uncaught page errors, console errors, failed requests, and whether the
   step's expected-result / error markers appear;
5. returns the observations as ``raw_signals`` + ``context`` per docs/contracts/raw_signals.md.

It makes no decisions. Deciding is the ConfidenceEngine's job.
"""

from __future__ import annotations

import functools
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from src.browser.relocator import RelocationError, RelocationRequest, Relocator
from src.llm_cache import llm_meta


@dataclass(frozen=True)
class StepSpec:
    """One step of a browser test, as the test author wrote it."""

    id: str
    name: str
    intent: str  # what the element is for, given to the relocator
    original_selector: str
    risk_tier: str  # low / medium / high, see weights.yaml
    expected_state_selector: str | None = None  # matches the page state that shows the step worked
    error_state_selector: str | None = None  # visible when the app reports a failure
    # HTML region sent to the relocator. When it matches exactly one element, the relocated
    # selector is also counted and clicked inside it, so a per-row control stays per-row.
    container_selector: str | None = None
    action: str = "click"  # click | fill
    value: str | None = None  # text typed by a fill step
    press: str | None = None  # key pressed after filling, e.g. "Enter"
    hover_selector: str | None = None  # hovered first, for controls that only show on hover
    expected_state: str = "visible"  # "visible" or "hidden": what the expected selector must become


@dataclass(frozen=True)
class Timing:
    first_try_ms: int = 1000
    rewait_pauses_ms: tuple[int, ...] = (500, 1000, 2000)  # backoff before relocating
    click_timeout_ms: int = 2000
    observation_window_ms: int = 1500  # how long to wait for the expected result
    settle_ms: int = 400  # extra time to catch late errors


DEFAULT_TIMING = Timing()


@dataclass
class StepEvidence:
    step_id: str
    name: str
    status: str  # "passed" (original selector worked) or "triage" (engine must decide)
    raw_signals: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)
    observations: dict[str, list[str]] = field(default_factory=dict)  # the actual messages, for the UI
    relocation_error: str | None = None
    relocation_llm: dict[str, str] | None = None
    timings_ms: dict[str, int] = field(default_factory=dict)


BROWSER_RESOURCE_ERROR = "Failed to load resource"


def _is_app_console_error(msg_type: str, text: str) -> bool:
    """console.error messages written by the page's own code.

    Chromium also logs "Failed to load resource: ... 404" for every failed request.
    Those are already counted in ``failed_requests``; counting them again here would
    double-count one event across two evidence groups.
    """
    return msg_type == "error" and not text.startswith(BROWSER_RESOURCE_ERROR)


def _visible_unique(page: Page, selector: str) -> bool:
    try:
        loc = page.locator(selector)
        return loc.count() == 1 and loc.first.is_visible()
    except PlaywrightError:
        return False


def _count(page: Page | Locator, selector: str) -> tuple[int, str | None]:
    try:
        return page.locator(selector).count(), None
    except PlaywrightError as exc:  # syntactically invalid selector from the LLM
        return 0, f"invalid selector: {exc.message.splitlines()[0]}"


ACTIONS = ("click", "fill")
EXPECTED_STATES = ("visible", "hidden")


def perform(page: Page, locator: Locator, step: StepSpec, timeout_ms: int) -> None:
    """Do the step's action on one element. Raises Playwright errors on failure."""
    if step.hover_selector:
        page.locator(step.hover_selector).first.hover(timeout=timeout_ms)
    if step.action == "fill":
        locator.fill(step.value or "", timeout=timeout_ms)
        if step.press:
            locator.press(step.press, timeout=timeout_ms)
    elif step.action == "click":
        locator.click(timeout=timeout_ms)
    else:
        raise ValueError(f"unknown step action {step.action!r}; expected one of {ACTIONS}")


def _scope(page: Page, step: StepSpec) -> Page | Locator:
    """Where a relocated selector is resolved: the step's container if it is unique, else the page."""
    if step.container_selector:
        try:
            container = page.locator(step.container_selector)
            if container.count() == 1:
                return container
        except PlaywrightError:
            pass
    return page


def _region_html(page: Page, step: StepSpec) -> str:
    if step.container_selector:
        try:
            container = page.locator(step.container_selector)
            if container.count() >= 1:
                return container.first.inner_html()
        except PlaywrightError:
            pass
    return page.inner_html("body")


def _same_origin(url: str, page_url: str) -> bool:
    a, b = urlsplit(url), urlsplit(page_url)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def collect_step_evidence(page: Page, step: StepSpec, relocator: Relocator, timing: Timing = DEFAULT_TIMING) -> StepEvidence:
    if step.action not in ACTIONS:
        raise ValueError(f"step {step.id}: unknown action {step.action!r}; expected one of {ACTIONS}")
    if step.expected_state not in EXPECTED_STATES:
        raise ValueError(f"step {step.id}: expected_state must be one of {EXPECTED_STATES}")
    started = time.perf_counter()
    ms = lambda t0: int((time.perf_counter() - t0) * 1000)  # noqa: E731
    ev = StepEvidence(step_id=step.id, name=step.name, status="triage")

    # 1. The original selector, as the test was written.
    t0 = time.perf_counter()
    try:
        perform(page, page.locator(step.original_selector), step, timing.first_try_ms)
        ev.status = "passed"
        ev.timings_ms = {"first_try": ms(t0), "total": ms(started)}
        return ev
    except (PlaywrightTimeoutError, PlaywrightError):
        pass
    ev.timings_ms["first_try"] = ms(t0)

    # 2. Re-wait for the ORIGINAL selector with growing pauses: maybe the page is just slow.
    t0 = time.perf_counter()
    resolved_after_wait = False
    for pause in timing.rewait_pauses_ms:
        page.wait_for_timeout(pause)
        if step.hover_selector:  # controls that only show on hover need the hover to become visible
            try:
                page.locator(step.hover_selector).first.hover(timeout=pause)
            except PlaywrightError:
                pass
        if _visible_unique(page, step.original_selector):
            resolved_after_wait = True
            break
    ev.timings_ms["rewait"] = ms(t0)

    # 3. Relocate only if the original never appeared.
    target: Locator | None = None
    proposed: str | None = None
    match_count: int | None = None
    scoped = False
    if resolved_after_wait:
        target = page.locator(step.original_selector)
    else:
        t0 = time.perf_counter()
        dom_extract_started = time.perf_counter()
        html = _region_html(page, step)
        ev.timings_ms["dom_extract"] = ms(dom_extract_started)
        scope = _scope(page, step)
        scoped = scope is not page
        try:
            proposed = relocator.relocate(RelocationRequest(step.original_selector, step.intent, html))
            ev.relocation_llm = llm_meta(relocator)
            match_count, invalid = _count(scope, proposed)
            if invalid:
                ev.relocation_error = invalid
        except RelocationError as exc:
            ev.relocation_llm = llm_meta(relocator)
            ev.relocation_error = str(exc)
            match_count = 0
        ev.timings_ms["relocation"] = ms(t0)
        if match_count == 1:
            target = scope.locator(proposed)

    signals: dict[str, Any] = {
        "selector_healed": not resolved_after_wait,
        "relocated_match_count": match_count,
        "original_resolved_after_wait": resolved_after_wait,
        "action_succeeded": None,
        "uncaught_page_errors": None,
        "console_errors": None,
        "failed_requests": None,
        "third_party_failed_requests": None,
        "expected_state_reached": None,
        "error_state_shown": None,
    }

    # 4. Click and observe, but only if there is exactly one element to act on.
    obs: dict[str, list[str]] = {
        "page_errors": [], "console_errors": [], "failed_requests": [], "third_party_failed_requests": []
    }
    page_url = page.url

    def record_failure(url: str, why: str) -> None:
        key = "failed_requests" if _same_origin(url, page_url) else "third_party_failed_requests"
        obs[key].append(f"{url} ({why})")

    if target is not None:
        on_page_error = lambda err: obs["page_errors"].append(str(err))  # noqa: E731
        on_console = lambda msg: _is_app_console_error(msg.type, msg.text) and obs["console_errors"].append(msg.text)  # noqa: E731
        on_failed = lambda req: record_failure(req.url, str(req.failure))  # noqa: E731
        on_response = lambda res: res.status >= 400 and record_failure(res.url, f"HTTP {res.status}")  # noqa: E731
        page.on("pageerror", on_page_error)
        page.on("console", on_console)
        page.on("requestfailed", on_failed)
        page.on("response", on_response)
        t0 = time.perf_counter()
        try:
            perform(page, target, step, timing.click_timeout_ms)
            signals["action_succeeded"] = True
        except (PlaywrightTimeoutError, PlaywrightError):
            signals["action_succeeded"] = False

        if step.expected_state_selector:
            try:
                page.locator(step.expected_state_selector).first.wait_for(
                    state=step.expected_state, timeout=timing.observation_window_ms
                )
                signals["expected_state_reached"] = True
            except PlaywrightTimeoutError:
                signals["expected_state_reached"] = False
        page.wait_for_timeout(timing.settle_ms)
        if step.error_state_selector:
            signals["error_state_shown"] = page.locator(step.error_state_selector).first.is_visible()
        ev.timings_ms["observation"] = ms(t0)

        for event, handler in (("pageerror", on_page_error), ("console", on_console),
                               ("requestfailed", on_failed), ("response", on_response)):
            page.remove_listener(event, handler)
        signals["uncaught_page_errors"] = len(obs["page_errors"])
        signals["console_errors"] = len(obs["console_errors"])
        signals["failed_requests"] = len(obs["failed_requests"])
        signals["third_party_failed_requests"] = len(obs["third_party_failed_requests"])

    ev.raw_signals = signals
    ev.observations = obs
    ev.context = {
        "step_id": step.id,
        "page_url": page.url,
        "original_selector": step.original_selector,
        "proposed_selector": proposed,
        "relocation_scope": step.container_selector if scoped else None,
        "expected_state_selector": step.expected_state_selector,
        "error_state_selector": step.error_state_selector,
        "observation_window_ms": timing.observation_window_ms,
        "relocation_latency_ms": ev.timings_ms.get("relocation"),
        "risk_tier": step.risk_tier,
    }
    ev.timings_ms["total"] = ms(started)
    return ev


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


class _MountedHandler(_QuietHandler):
    def __init__(self, *args: Any, mounts: dict[str, Path], **kwargs: Any) -> None:
        self.mounts = {name: path.resolve() for name, path in mounts.items()}
        super().__init__(*args, **kwargs)

    def translate_path(self, path: str) -> str:
        components = [unquote(part) for part in urlsplit(path).path.split("/")]
        if len(components) < 2 or components[1] not in self.mounts:
            return super().translate_path(path)

        root = self.mounts[components[1]]
        candidate = root.joinpath(*components[2:]).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return str(root / "__not_found__")
        return str(candidate)


@contextmanager
def serve_directory(root: Path, *, mounts: dict[str, Path] | None = None) -> Iterator[str]:
    """Serve one folder and optional named static mounts over local HTTP."""
    handler_cls = _MountedHandler if mounts else _QuietHandler
    handler = functools.partial(
        handler_cls,
        directory=str(root),
        **({"mounts": mounts} if mounts else {}),
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
