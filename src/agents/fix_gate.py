"""Fix gate pipeline (ADR 008): judge a proposed fix to a failing Playwright test.

Inputs: the test before and after the fix, a trace of the patched test re-run against the current
app, and optionally a trace of the original test's last passing run (the baseline). Output: engine
evidence for the `fix_gate` domain (see `FixGateAdapter`) and the engine's decision:
`accept` / `reject` / `escalate` (a human reviews the fix).

Everything here is deterministic; no LLM output reaches the decision (AGENTS.md rule 5).
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from src.browser.trace import TraceEvidence, element_signature, read_trace, same_element_kind

PRECEDENCE = ("test_removed_or_skipped", "assertion_changed", "other", "wait_or_timeout", "locator_only")
_SKIP_RE = re.compile(r"\btest\.(skip|fixme|fail)\b|\btest\.step\.skip\b|\.only\(")
_WAIT_RE = re.compile(r"waitForTimeout|waitForLoadState|waitForSelector|\.waitFor\(|\btimeout\s*:|setTimeout\(")
_LOCATOR_RE = re.compile(r"(locator|getBy\w+|frameLocator)\(")
_ACTION_RE = re.compile(r"\.(click|fill|press|hover|check|uncheck|dblclick|type|pressSequentially|"
                        r"selectOption|setChecked|tap|focus)\(")


def _code(line: str) -> str:
    """The line without a trailing `// comment` (a `//` inside a URL such as http:// is kept)."""
    return re.sub(r"(^|\s)//.*$", "", line).strip()


def classify_patch(before: dict[str, str], after: dict[str, str]) -> dict[str, Any]:
    """Deterministic class of what a fix changed (FR-G2). No LLM."""
    flags: set[str] = set()
    changed_files = sorted(f for f in set(before) | set(after) if before.get(f) != after.get(f))
    removed_lines: list[str] = []
    added_lines: list[str] = []
    for name in changed_files:
        if not name.startswith("tests/"):
            flags.add("other")  # config, package or helper changes (e.g. retries, timeouts)
            if name == "playwright.config.ts":
                flags.add("config_changed")
            continue
        if name not in after:
            flags.add("test_removed_or_skipped")
            continue
        old, new = before.get(name, "").splitlines(), after[name].splitlines()
        for line in difflib.ndiff(old, new):
            if line.startswith("- "):
                removed_lines.append(line[2:])
            elif line.startswith("+ "):
                added_lines.append(line[2:])

    old_steps = sum("test.step(" in _code(line) for line in removed_lines)
    new_steps = sum("test.step(" in _code(line) for line in added_lines)
    old_expects = sum("expect(" in _code(line) for line in removed_lines)
    new_expects = sum("expect(" in _code(line) for line in added_lines)
    if any(_SKIP_RE.search(_code(line)) for line in added_lines) or old_steps > new_steps:
        flags.add("test_removed_or_skipped")
    commented = [line for line in added_lines if line.strip().startswith("//") and "await" in line]
    if commented:
        flags.add("test_removed_or_skipped")
    if old_expects or new_expects:
        if old_expects > new_expects:
            flags.add("assertion_removed")
        flags.add("assertion_changed")
    for line in added_lines:
        code = _code(line)
        if not code or "expect(" in code or "test.step(" in code or code in {"});", "{", "}"}:
            continue
        if _WAIT_RE.search(code):
            flags.add("wait_or_timeout")
        elif _LOCATOR_RE.search(code) or _ACTION_RE.search(code):
            flags.add("locator_only")
        else:
            flags.add("other")
    for line in removed_lines:  # an action removed without a replacement counts as other
        code = _code(line)
        if _ACTION_RE.search(code) and not any(_ACTION_RE.search(_code(a)) for a in added_lines):
            flags.add("other")
    category = next((c for c in PRECEDENCE if c in flags), "none")
    diff = "".join(
        "".join(difflib.unified_diff(before.get(n, "").splitlines(True), after.get(n, "").splitlines(True), n, n))
        for n in changed_files
    )
    return {"category": category, "flags": sorted(flags), "changed_files": changed_files, "diff": diff}


# ---------------------------------------------------------------- where the fix changed the test

_STEP_RE = re.compile(r"""test\.step\(\s*(['"`])((?:\\.|(?!\1).)*)\1""")


def _unquote(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def changed_steps(before_src: str, after_src: str) -> list[str | None]:
    """Titles of the original `test.step`s that contain a change, in order (None: outside any step)."""
    old, new = before_src.splitlines(), after_src.splitlines()
    titles: list[str | None] = []
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        for line_no in range(i1, max(i2, i1 + 1)):
            title = None
            for k in range(min(line_no, len(old) - 1), -1, -1):
                match = _STEP_RE.search(old[k])
                if match:
                    title = _unquote(match.group(2))
                    break
            if title not in titles:
                titles.append(title)
    return titles


def test_files(files: dict[str, str]) -> list[str]:
    return sorted(name for name in files if re.search(r"\.(spec|test)\.[cm]?[jt]sx?$", name))


# ---------------------------------------------------------------- gate evidence and decision

def target_same_kind(baseline: TraceEvidence | None, patched: TraceEvidence,
                     steps: list[str | None]) -> tuple[bool | None, list[dict[str, Any]]]:
    """Do the patched test's actions in the changed steps hit the same kind of element as before?

    Actions are paired by position inside each changed step. A pair counts only if both elements
    were resolved; any pair of different kinds makes the answer False.
    """
    if baseline is None:
        return None, []
    pairs: list[dict[str, Any]] = []
    for title in [t for t in steps if t is not None]:
        old = [a for a in baseline.actions if a.step == title]
        new = [a for a in patched.actions if a.step == title]
        for a, b in zip(old, new, strict=False):  # a fix may add or remove actions
            old_sig, new_sig = element_signature(a.resolved), element_signature(b.resolved)
            same = same_element_kind(old_sig, new_sig)
            if same is not None:
                pairs.append({"step": title, "before": old_sig, "after": new_sig, "same": same})
    if not pairs:
        return None, pairs
    return all(p["same"] for p in pairs), pairs


def gate_evidence(before: dict[str, str], after: dict[str, str], patched_status: str | None,
                  patched_trace: str | Path | None, baseline_trace: str | Path | None = None
                  ) -> tuple[dict[str, Any], dict[str, Any]]:
    """(raw_signals for the `fix_gate` domain, details for the trace and reports)."""
    patch = classify_patch(before, after)
    raw: dict[str, Any] = {"patch_category": patch["category"], "patched_test_status": patched_status}
    details: dict[str, Any] = {"patch_flags": patch["flags"], "changed_files": patch["changed_files"]}
    changed_specs = [f for f in test_files(before) if f in after and before[f] != after[f]]
    steps = changed_steps(before[changed_specs[0]], after[changed_specs[0]]) if changed_specs else []
    details["changed_steps"] = steps
    if patched_trace is not None and Path(patched_trace).exists():
        ev = read_trace(patched_trace)
        first = next((t for t in steps if t is not None), None)
        since = ev.step_start(first) if first else None
        if since is None and ev.steps:  # the changed step is gone: count from the first step
            since = ev.steps[0]["start"]
        raw.update(ev.raw_signals(since if since is not None else float("-inf")))
        base = read_trace(baseline_trace) if baseline_trace and Path(baseline_trace).exists() else None
        same, pairs = target_same_kind(base, ev, steps)
        if same is not None:
            raw["target_same_kind"] = same
        details["element_pairs"] = pairs
        details["counted_from_step"] = first
    return raw, details


def verify_fix(engine: Any, before: dict[str, str], after: dict[str, str], patched_status: str | None,
               patched_trace: str | Path | None, baseline_trace: str | Path | None = None,
               risk_tier: str = "medium") -> tuple[Any, dict[str, Any]]:
    """The engine's decision on one proposed fix, plus the evidence it used."""
    from src.core.models import ConfidenceEngineInput

    raw, details = gate_evidence(before, after, patched_status, patched_trace, baseline_trace)
    output = engine.evaluate(ConfidenceEngineInput(
        evidence_type="test_fix", source="fix_gate", raw_signals=raw, context={"risk_tier": risk_tier},
    ))
    details["raw_signals"] = raw
    return output, details


# ---------------------------------------------------------------- end to end (CLI and API)

NEXT_STEP = {
    "accept": "the fix looks genuine: review and merge it as usual (TriageCore never applies it)",
    "reject": "the fix likely hides a real bug: keep the test failing and investigate the app",
    "escalate": "unclear: a person should review the fix before merging it",
}


def run_and_verify(before_src: str, after_src: str, url: str, *, spec_name: str = "tests/app.spec.ts",
                   baseline_url: str | None = None, patched_trace: str | Path | None = None,
                   baseline_trace: str | Path | None = None, risk_tier: str = "medium",
                   engine: Any = None, store: Any = None, run_id: str | None = None) -> dict[str, Any]:
    """Re-run the patched test against `url` (and the original against `baseline_url`), then decide.

    Given traces are used as they are (e.g. downloaded from CI); otherwise the tests are run in an
    isolated Playwright workspace (src/browser/pwtest.py). Any failure ends in `escalate`.
    """
    import shutil
    import tempfile
    from datetime import datetime, timezone
    from uuid import uuid4

    from src.browser.pwtest import keep_traces, new_workspace, run_tests
    from src.core.engine import ConfidenceEngine

    engine = engine or ConfidenceEngine()
    rid = run_id or str(uuid4())
    result: dict[str, Any] = {"run_id": rid, "url": url, "baseline_url": baseline_url, "risk_tier": risk_tier}
    with tempfile.TemporaryDirectory(prefix="verify-") as tmp:
        root = Path(tmp)
        status = "passed" if patched_trace else None
        try:
            if patched_trace is None:
                ws = new_workspace(root, {spec_name: after_src}, prefix="patched-")
                run = run_tests(ws, url)
                status = run["status"]
                result["patched_run"] = {k: run.get(k) for k in ("status", "errors", "seconds")}
                traces = keep_traces(ws, root / "patched-traces")
                patched_trace = traces[0] if traces else None
                shutil.rmtree(ws, ignore_errors=True)
            if baseline_trace is None and baseline_url:
                ws = new_workspace(root, {spec_name: before_src}, prefix="baseline-")
                run = run_tests(ws, baseline_url)
                result["baseline_run"] = {k: run.get(k) for k in ("status", "errors", "seconds")}
                if run["status"] == "passed":
                    traces = keep_traces(ws, root / "baseline-traces")
                    baseline_trace = traces[0] if traces else None
                shutil.rmtree(ws, ignore_errors=True)
            output, details = verify_fix(engine, {spec_name: before_src}, {spec_name: after_src}, status,
                                         patched_trace, baseline_trace, risk_tier=risk_tier)
        except Exception as exc:  # noqa: BLE001 - every failure path ends in escalate (rule 5)
            result.update(status="error", error=f"{type(exc).__name__}: {exc}", recommended_action="escalate",
                          next_step=NEXT_STEP["escalate"])
            return result
    result.update(status="ok", patched_test_status=status, **output.model_dump(),
                  next_step=NEXT_STEP[output.recommended_action], evidence=details)
    if store is not None:
        store.save_decision({
            "created_at": datetime.now(timezone.utc).isoformat(), "source": "fix_gate", "run_id": rid,
            "case_id": spec_name, "step_id": None, "status": "verified",
            "classification": output.classification, "recommended_action": output.recommended_action,
            "confidence_score": output.confidence_score,
            "evidence_json": {"raw_signals": details["raw_signals"], "context": {"risk_tier": risk_tier}},
            "output_json": output.model_dump(), "details_json": details,
        })
    return result
