// TodoMVC core journey (Knockout)
import { test, expect } from '@playwright/test';

test.fixme('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-knockoutjs/index.html');

  // The Knockout.js TodoMVC app fails to load due to missing dependencies:
  // - node_modules/knockout/build/output/knockout-latest.js (404)
  // - node_modules/director/build/director.js (404)
  // This causes "ReferenceError: ko is not defined" and the app is non-functional.
  // The test selectors are correct (.todo-input instead of .new-todo), but the
  // application cannot add todos without Knockout.js loaded.

  await test.step('Add "Buy milk"', async () => {
    await page.locator('.todo-input').fill('Buy milk');
    await page.locator('.todo-input').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await page.locator('.todo-input').fill('Walk dog');
    await page.locator('.todo-input').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await page.locator('.todo-input').fill('Pay rent');
    await page.locator('.todo-input').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Pay rent")').first()).toBeVisible();
  });

  await test.step('Mark "Buy milk" as done', async () => {
    await page.locator('.todo-list li:has-text("Buy milk") .toggle').click();
    await expect(page.locator('.todo-list li.completed:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Delete "Walk dog"', async () => {
    await page.locator('.todo-list li:has-text("Walk dog")').first().hover();
    await page.locator('.todo-list li:has-text("Walk dog") .destroy').click();
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});
