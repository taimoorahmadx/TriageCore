"""Read a Playwright `trace.zip` into the evidence TriageCore uses (ADR 008, FR-G4).

A trace from `@playwright/test` holds two kinds of JSON-lines files:
- `test.trace`: the test runner's view (each `test.step`, each API call, and their errors);
- `<n>-trace.trace` and `<n>-trace.network`: the browser context's view (actions with the element
  each locator resolved to, console messages, page errors, and every network request with status).
Call ids are shared, so each action can be placed in its `test.step`.

The same signals as the live collector (src/browser/runner.py) come out: uncaught page errors,
app console errors (without Chromium's "Failed to load resource" lines), failed first-party
requests (HTTP >= 400 or no response), and failed third-party requests (background noise).
Signals are counted from a given start time, so page-load noise before the step of interest is
left out, as the live collector only observes its observation window.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ACTION_METHODS = {"click", "dblclick", "fill", "press", "type", "check", "uncheck", "setChecked", "hover",
                  "selectOption", "tap", "setInputFiles", "focus"}
BROWSER_RESOURCE_ERROR = "Failed to load resource"
_RESOLVED = re.compile(r"locator resolved to (<.*>)\s*$")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True)
class TraceAction:
    call_id: str
    method: str
    selector: str | None
    time: float
    step: str | None = None
    resolved: str | None = None  # the element the locator resolved to, as Playwright printed it
    error: str | None = None


@dataclass
class TraceEvidence:
    actions: list[TraceAction] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)  # {title, start, end, error}
    page_errors: list[tuple[float, str]] = field(default_factory=list)
    console_errors: list[tuple[float, str]] = field(default_factory=list)
    requests: list[dict[str, Any]] = field(default_factory=list)  # {time, method, url, status, failed}
    page_origin: str | None = None

    def step_start(self, title: str) -> float | None:
        return next((s["start"] for s in self.steps if s["title"] == title), None)

    def failed_requests(self, since: float = float("-inf")) -> tuple[list[str], list[str]]:
        """(first-party, third-party) failed request URLs at or after `since`."""
        first, third = [], []
        for req in self.requests:
            if req["time"] < since or not req["failed"]:
                continue
            (first if _origin(req["url"]) == self.page_origin else third).append(req["url"])
        return first, third

    def raw_signals(self, since: float = float("-inf")) -> dict[str, int]:
        """Counts for the QA evidence groups (docs/contracts/raw_signals.md keys)."""
        first, third = self.failed_requests(since)
        return {
            "uncaught_page_errors": sum(t >= since for t, _ in self.page_errors),
            "console_errors": sum(t >= since for t, _ in self.console_errors),
            "failed_requests": len(first),
            "third_party_failed_requests": len(third),
        }


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _lines(archive: zipfile.ZipFile, name: str) -> list[dict[str, Any]]:
    out = []
    for line in archive.read(name).decode("utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _error_text(error: Any) -> str | None:
    if not error:
        return None
    message = error.get("message") if isinstance(error, dict) else str(error)
    return _ANSI.sub("", message or "").strip().splitlines()[0][:300] if message else None


def read_trace(path: str | Path) -> TraceEvidence:
    ev = TraceEvidence()
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        runner = _lines(archive, "test.trace") if "test.trace" in names else []
        browser = [e for n in sorted(names) if re.fullmatch(r"\d+-trace\.trace", n) for e in _lines(archive, n)]
        network = [e for n in sorted(names) if re.fullmatch(r"\d+-trace\.network", n) for e in _lines(archive, n)]

    # test.step boundaries and each runner call's parent, to place actions in steps.
    parent: dict[str, str | None] = {}
    step_titles: dict[str, str] = {}
    steps: dict[str, dict[str, Any]] = {}
    for e in runner:
        if e.get("type") == "before":
            parent[e["callId"]] = e.get("parentId")
            if e.get("method") == "test.step":
                step_titles[e["callId"]] = e.get("title", "")
                steps[e["callId"]] = {"title": e.get("title", ""), "start": e.get("startTime", 0.0),
                                      "end": None, "error": None}
        elif e.get("type") == "after" and e.get("callId") in steps:
            steps[e["callId"]].update(end=e.get("endTime"), error=_error_text(e.get("error")))
    ev.steps = sorted(steps.values(), key=lambda s: s["start"])

    def step_of(call_id: str) -> str | None:
        seen = set()
        current: str | None = call_id
        while current and current not in seen:
            seen.add(current)
            if current in step_titles:
                return step_titles[current]
            current = parent.get(current)
        return None

    befores: dict[str, dict[str, Any]] = {}
    resolved: dict[str, str] = {}
    errors: dict[str, str | None] = {}
    for e in browser:
        kind = e.get("type")
        if kind == "before" and e.get("method") in ACTION_METHODS:
            befores[e["callId"]] = e
        elif kind == "log" and e.get("callId"):
            match = _RESOLVED.search(e.get("message", ""))
            if match:
                resolved[e["callId"]] = match.group(1)
        elif kind == "after" and e.get("callId") in befores:
            errors[e["callId"]] = _error_text(e.get("error"))
        elif kind == "console" and e.get("messageType") == "error":
            text = e.get("text", "")
            if not text.startswith(BROWSER_RESOURCE_ERROR):
                ev.console_errors.append((e.get("time", 0.0), text))
        elif kind == "event" and e.get("method") == "pageError":
            err = ((e.get("params") or {}).get("error") or {}).get("error") or {}
            ev.page_errors.append((e.get("time", 0.0), err.get("message", "page error")))
    for call_id, e in sorted(befores.items(), key=lambda kv: kv[1].get("startTime", 0.0)):
        ev.actions.append(TraceAction(
            call_id=call_id, method=e["method"], selector=(e.get("params") or {}).get("selector"),
            time=e.get("startTime", 0.0), step=step_of(call_id), resolved=resolved.get(call_id),
            error=errors.get(call_id),
        ))

    for entry in network:
        snap = entry.get("snapshot") or {}
        response = snap.get("response") or {}
        status = response.get("status")
        url = (snap.get("request") or {}).get("url", "")
        if ev.page_origin is None and snap.get("_resourceType") == "document":
            ev.page_origin = _origin(url)
        ev.requests.append({
            "time": snap.get("_monotonicTime", 0.0), "method": (snap.get("request") or {}).get("method"),
            "url": url, "status": status,
            "failed": bool(response.get("_failureText")) or status is None or status == -1 or status >= 400,
        })
    return ev


# ---------------------------------------------------------------- element identity

class _FirstTag(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tag: str | None = None
        self.attrs: dict[str, str] = {}
        self.text = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.tag is None:
            self.tag, self.attrs = tag, {k: v or "" for k, v in attrs}

    handle_startendtag = handle_starttag

    def handle_data(self, data: str) -> None:
        if self.tag is not None and len(self.text) < 200:
            self.text += data


IDENTITY_ATTRS = ("type", "role", "aria-label", "name", "data-testid", "placeholder", "href")


def element_signature(snippet: str | None) -> dict[str, str] | None:
    """What an element *is*, ignoring classes and ids (which refactors rename)."""
    if not snippet:
        return None
    parser = _FirstTag()
    parser.feed(snippet)
    if parser.tag is None:
        return None
    sig = {"tag": parser.tag}
    sig.update({a: parser.attrs[a] for a in IDENTITY_ATTRS if parser.attrs.get(a)})
    text = " ".join(parser.text.split())
    if text:
        sig["text"] = text[:80]
    return sig


def same_element_kind(old: dict[str, str] | None, new: dict[str, str] | None) -> bool | None:
    """True if both describe the same kind of element: same tag, and every identity field both have agrees."""
    if old is None or new is None:
        return None
    if old["tag"] != new["tag"]:
        return False
    shared = (set(old) & set(new)) - {"tag"}
    return all(old[k].strip().lower() == new[k].strip().lower() for k in shared)
