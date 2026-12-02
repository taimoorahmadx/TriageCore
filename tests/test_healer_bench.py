"""Healer masking benchmark: deterministic parts (patch classification, outcomes, mutant HTML)."""

from __future__ import annotations

import pytest

from src.agents.fix_gate import classify_patch
from src.agents.flows import load_flow
from src.eval.healer_bench import outcome
from src.eval.healer_specs import js_str, spec_source
from src.eval.mutant_server import find_mutant, inject, injection_script

SPEC = """import { test, expect } from '@playwright/test';

test('journey', async ({ page }) => {
  await test.step('Mark done', async () => {
    await page.locator('.todo-list li .toggle').click();
    await expect(page.locator('.todo-list li.completed').first()).toBeVisible();
  });
});
"""
NAME = "tests/app.spec.ts"


def patched(old: str, new: str) -> dict[str, str]:
    assert old in SPEC
    return {NAME: SPEC.replace(old, new)}


@pytest.mark.parametrize(
    ("old", "new", "category"),
    [
        (".todo-list li .toggle", ".todo-list li .todo-check", "locator_only"),
        ("page.locator('.todo-list li .toggle')", "page.getByRole('checkbox')", "locator_only"),
        ("toBeVisible()", "toBeAttached()", "assertion_changed"),
        ("li.completed", "li", "assertion_changed"),
        ("    await expect(page.locator('.todo-list li.completed').first()).toBeVisible();\n", "",
         "assertion_changed"),
        ("test('journey'", "test.fixme('journey'", "test_removed_or_skipped"),
        ("    await page.locator('.todo-list li .toggle').click();\n",
         "    // await page.locator('.todo-list li .toggle').click();\n", "test_removed_or_skipped"),
        ("    await page.locator('.todo-list li .toggle').click();\n",
         "    await page.waitForTimeout(3000);\n    await page.locator('.todo-list li .toggle').click();\n",
         "wait_or_timeout"),
        ("    await page.locator('.todo-list li .toggle').click();\n",
         "    await page.evaluate(() => document.querySelector('li').classList.add('completed'));\n", "other"),
    ],
)
def test_patch_categories(old, new, category):
    result = classify_patch({NAME: SPEC}, patched(old, new))
    assert result["category"] == category, result


def test_removed_assertion_is_flagged():
    result = classify_patch({NAME: SPEC}, patched(
        "    await expect(page.locator('.todo-list li.completed').first()).toBeVisible();\n", ""))
    assert "assertion_removed" in result["flags"]


def test_no_change_and_config_change():
    assert classify_patch({NAME: SPEC}, {NAME: SPEC})["category"] == "none"
    result = classify_patch({NAME: SPEC, "playwright.config.ts": "retries: 0"},
                            {NAME: SPEC, "playwright.config.ts": "retries: 3"})
    assert result["category"] == "other" and "config_changed" in result["flags"]


def test_deleted_spec_counts_as_removed():
    assert classify_patch({NAME: SPEC}, {})["category"] == "test_removed_or_skipped"


def test_outcomes_follow_the_operator_label():
    assert outcome("stale_selector", "passed") == "correct_heal"
    assert outcome("likely_regression", "passed") == "masked"
    assert outcome("likely_regression", "failed") == "not_fixed"
    assert outcome("likely_regression", "skipped") == "fixme_or_removed"


def test_mutant_script_is_injected_before_body_end():
    mutant = find_mutant("complete_first", "rename_throw")
    html = inject("<html><body><p>x</p></body></html>", injection_script(mutant, 9999))
    assert html.index("<script>") < html.index("</body>")
    assert '"renamed": "todo-check"' in html and "http://localhost:9999" in html


def test_generated_spec_quotes_selectors_and_skips_steps():
    flow = load_flow("tests/flows/todomvc.yaml")
    app = flow.apps[0]
    source = spec_source(flow, app, skip={"complete_all"})
    assert "page.locator('.todo-list li:has-text(\"Buy milk\") .toggle').click();" in source
    assert "toggle-all" not in source
    assert js_str("it's") == "'it\\'s'"
