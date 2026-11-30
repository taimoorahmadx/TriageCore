"""Flows: a browser test written as data, so TriageCore can run it against any URL.

A flow file (YAML) lists the steps of one user journey. Each step names the element it acts on,
what it does, and how to tell that it worked. The ``mutation`` block of a step is used only by the
benchmark (src/eval/qa_benchmark.py); running a flow ignores it.

    id: todomvc
    title: TodoMVC core journey
    steps:
      - id: add_first
        name: Add "Buy milk"
        intent: New-todo text input in the page header
        action: fill            # click (default) or fill
        selector: .new-todo
        value: Buy milk
        press: Enter
        container: .header      # HTML region given to the relocator; also scopes the relocated selector
        expect: {selector: '.todo-list li:has-text("Buy milk")', state: visible}
        risk_tier: low          # low / medium / high: how costly a wrongly passed step is
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from src.browser.runner import ACTIONS, EXPECTED_STATES, StepSpec

RISK_TIERS = ("low", "medium", "high")


@dataclass(frozen=True)
class Mutation:
    """Benchmark only: the class the step's selector depends on and the name a refactor gives it."""

    css_class: str
    renamed: str


@dataclass(frozen=True)
class FlowStep:
    spec: StepSpec
    mutation: Mutation | None = None


@dataclass(frozen=True)
class FlowApp:
    """Benchmark only: one implementation of the flow's app, served from tests/apps/."""

    id: str
    page: str
    framework: str
    split: str = "dev"  # "dev": used to fit the model; "test": held out until the model is frozen


@dataclass(frozen=True)
class Flow:
    id: str
    title: str
    description: str
    steps: tuple[FlowStep, ...]
    apps: tuple[FlowApp, ...] = field(default=())


def _require(raw: dict[str, Any], key: str, where: str) -> Any:
    value = raw.get(key)
    if value in (None, ""):
        raise ValueError(f"{where}: '{key}' is required")
    return value


def parse_step(raw: dict[str, Any], index: int) -> FlowStep:
    where = f"step {index + 1}"
    step_id = _require(raw, "id", where)
    where = f"step '{step_id}'"
    action = raw.get("action", "click")
    if action not in ACTIONS:
        raise ValueError(f"{where}: action must be one of {ACTIONS}, got {action!r}")
    if action == "fill" and raw.get("value") is None:
        raise ValueError(f"{where}: a fill step needs 'value'")
    risk = raw.get("risk_tier", "medium")
    if risk not in RISK_TIERS:
        raise ValueError(f"{where}: risk_tier must be one of {RISK_TIERS}, got {risk!r}")
    expect = raw.get("expect") or {}
    if not isinstance(expect, dict):
        raise ValueError(f"{where}: 'expect' must be a mapping with 'selector' and optional 'state'")
    state = expect.get("state", "visible")
    if state not in EXPECTED_STATES:
        raise ValueError(f"{where}: expect.state must be one of {EXPECTED_STATES}, got {state!r}")
    spec = StepSpec(
        id=step_id,
        name=raw.get("name", step_id),
        intent=_require(raw, "intent", where),
        original_selector=_require(raw, "selector", where),
        risk_tier=risk,
        expected_state_selector=expect.get("selector"),
        expected_state=state,
        error_state_selector=raw.get("error_selector"),
        container_selector=raw.get("container"),
        action=action,
        value=None if raw.get("value") is None else str(raw["value"]),
        press=raw.get("press"),
        hover_selector=raw.get("hover"),
    )
    mutation = None
    if raw.get("mutation"):
        m = raw["mutation"]
        mutation = Mutation(css_class=_require(m, "class", where), renamed=_require(m, "renamed", where))
    return FlowStep(spec=spec, mutation=mutation)


def parse_flow(raw: dict[str, Any]) -> Flow:
    if not isinstance(raw, dict):
        raise ValueError("a flow file must be a mapping")
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        raise ValueError("a flow needs a non-empty 'steps' list")
    steps = tuple(parse_step(s, i) for i, s in enumerate(steps_raw))
    ids = [s.spec.id for s in steps]
    if len(ids) != len(set(ids)):
        raise ValueError(f"step ids must be unique: {ids}")
    apps = tuple(
        FlowApp(id=a["id"], page=a["page"], framework=a.get("framework", a["id"]), split=a.get("split", "dev"))
        for a in raw.get("apps", [])
    )
    return Flow(
        id=raw.get("id", "flow"),
        title=raw.get("title", raw.get("id", "flow")),
        description=raw.get("description", ""),
        steps=steps,
        apps=apps,
    )


def load_flow(path: str | Path) -> Flow:
    return parse_flow(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
