"""Trace reader (src/browser/trace.py) and the fix gate pipeline on synthetic trace.zip files."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from src.agents.fix_gate import changed_steps, run_and_verify
from src.browser.trace import element_signature, read_trace, same_element_kind

ORIGIN = "http://127.0.0.1:9000"
SPEC = """import { test, expect } from '@playwright/test';
test('journey', async ({ page }) => {
  await page.goto('/app/index.html');
  await test.step('Add todo', async () => {
    await page.locator('.new-todo').fill('Buy milk');
  });
  await test.step('Mark done', async () => {
    await page.locator('li .toggle').click();
    await expect(page.locator('li.completed').first()).toBeVisible();
  });
});
"""
PATCHED = SPEC.replace("li .toggle", "li .todo-check")


def _jsonl(rows: list[dict]) -> str:
    return "\n".join(json.dumps(r) for r in rows) + "\n"


def make_trace(path: Path, element: str, *, page_error: bool = False, save_status: int = 200) -> Path:
    runner = [
        {"type": "before", "callId": "c@1", "method": "test.step", "title": "Add todo", "startTime": 100},
        {"type": "before", "callId": "c@2", "parentId": "c@1", "method": "pw:api", "title": "Fill", "startTime": 101},
        {"type": "after", "callId": "c@1", "endTime": 150},
        {"type": "before", "callId": "c@3", "method": "test.step", "title": "Mark done", "startTime": 200},
        {"type": "before", "callId": "c@4", "parentId": "c@3", "method": "pw:api", "title": "Click", "startTime": 201},
        {"type": "after", "callId": "c@3", "endTime": 300},
    ]
    browser = [
        {"type": "before", "callId": "c@2", "method": "fill", "startTime": 101, "params": {"selector": ".new-todo"}},
        {"type": "log", "callId": "c@2", "message": '  locator resolved to <input class="new-todo" type="text"/>'},
        {"type": "after", "callId": "c@2"},
        {"type": "before", "callId": "c@4", "method": "click", "startTime": 201, "params": {"selector": "li .x"}},
        {"type": "log", "callId": "c@4", "message": f"  locator resolved to {element}"},
        {"type": "after", "callId": "c@4"},
        {"type": "console", "messageType": "error", "time": 50, "text": "Failed to load resource: 404"},
    ]
    if page_error:
        browser.append({"type": "event", "method": "pageError", "time": 210,
                        "params": {"error": {"error": {"message": "TypeError: boom"}}}})
    network = [
        {"type": "resource-snapshot", "snapshot": {"_resourceType": "document", "_monotonicTime": 10,
                                                   "request": {"method": "GET", "url": f"{ORIGIN}/app/index.html"},
                                                   "response": {"status": 200}}},
        {"type": "resource-snapshot", "snapshot": {"_monotonicTime": 20, "request": {"method": "GET",
                                                   "url": f"{ORIGIN}/app/learn.json"}, "response": {"status": 404}}},
        {"type": "resource-snapshot", "snapshot": {"_monotonicTime": 220, "request": {"method": "POST",
                                                   "url": f"{ORIGIN}/app/api/todos"},
                                                   "response": {"status": save_status}}},
        {"type": "resource-snapshot", "snapshot": {"_monotonicTime": 230, "request": {"method": "GET",
                                                   "url": "http://localhost:9000/collect"},
                                                   "response": {"status": 404}}},
    ]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("test.trace", _jsonl(runner))
        archive.writestr("0-trace.trace", _jsonl(browser))
        archive.writestr("0-trace.network", _jsonl(network))
    return path


CHECKBOX_OLD = '<input type="checkbox" class="toggle" data-testid="todo-item-toggle"/>'
CHECKBOX_NEW = '<input type="checkbox" class="todo-check" data-testid="todo-item-toggle"/>'


def test_trace_signals_count_from_the_step(tmp_path):
    ev = read_trace(make_trace(tmp_path / "t.zip", CHECKBOX_NEW, page_error=True, save_status=500))
    assert ev.page_origin == ORIGIN
    assert [a.step for a in ev.actions] == ["Add todo", "Mark done"]
    since = ev.step_start("Mark done")
    assert ev.raw_signals(since) == {"uncaught_page_errors": 1, "console_errors": 0, "failed_requests": 1,
                                     "third_party_failed_requests": 1}
    assert ev.raw_signals()["failed_requests"] == 2  # the page-load 404 counts only without a start time


def test_element_identity_ignores_classes():
    old, new = element_signature(CHECKBOX_OLD), element_signature(CHECKBOX_NEW)
    assert same_element_kind(old, new) is True
    assert same_element_kind(old, element_signature('<button class="toggle">Clear</button>')) is False
    assert same_element_kind(old, None) is None


def test_changed_steps_finds_the_enclosing_step():
    assert changed_steps(SPEC, PATCHED) == ["Mark done"]


def test_verify_rejects_a_locator_fix_that_hides_a_failed_save(tmp_path, gate_engine):
    patched = make_trace(tmp_path / "p.zip", CHECKBOX_NEW, save_status=500)
    baseline = make_trace(tmp_path / "b.zip", CHECKBOX_OLD)
    result = run_and_verify(SPEC, PATCHED, "http://unused", patched_trace=patched, baseline_trace=baseline,
                            risk_tier="high", engine=gate_engine)
    assert result["status"] == "ok"
    assert result["evidence"]["raw_signals"]["target_same_kind"] is True
    assert result["evidence"]["raw_signals"]["failed_requests"] == 1
    assert result["recommended_action"] != "accept"


def test_verify_accepts_a_clean_locator_fix_on_a_low_risk_step(tmp_path, gate_engine):
    patched = make_trace(tmp_path / "p.zip", CHECKBOX_NEW)
    baseline = make_trace(tmp_path / "b.zip", CHECKBOX_OLD)
    result = run_and_verify(SPEC, PATCHED, "http://unused", patched_trace=patched, baseline_trace=baseline,
                            risk_tier="low", engine=gate_engine)
    assert result["recommended_action"] == "accept"


def test_verify_never_accepts_a_skipped_test(tmp_path, gate_engine):
    patched = make_trace(tmp_path / "p.zip", CHECKBOX_NEW)
    result = run_and_verify(SPEC, SPEC.replace("test('journey'", "test.fixme('journey'"), "http://unused",
                            patched_trace=patched, risk_tier="low", engine=gate_engine)
    assert result["recommended_action"] != "accept"


def test_verify_fails_safe_to_escalate(tmp_path, gate_engine):
    result = run_and_verify(SPEC, PATCHED, "http://unused", patched_trace=make_trace(tmp_path / "p.zip", CHECKBOX_NEW),
                            risk_tier="medium", engine=gate_engine)  # tier unknown to these weights
    assert result["status"] == "error" and result["recommended_action"] == "escalate"


def test_verify_with_sqlite_store_persists_non_null_run_id(tmp_path, gate_engine):
    from src.db.store import SqliteStore

    store = SqliteStore(tmp_path / "verify.sqlite3")
    patched = make_trace(tmp_path / "p.zip", CHECKBOX_NEW)
    baseline = make_trace(tmp_path / "b.zip", CHECKBOX_OLD)
    result = run_and_verify(
        SPEC,
        PATCHED,
        "http://unused",
        patched_trace=patched,
        baseline_trace=baseline,
        risk_tier="low",
        engine=gate_engine,
        store=store,
    )
    assert result["status"] == "ok"
    assert result["run_id"]
    rows = store.list_decisions(limit=5, source="fix_gate")
    assert len(rows) == 1
    assert rows[0]["run_id"] == result["run_id"]
