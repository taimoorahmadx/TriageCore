// TodoMVC core journey (Knockout)
import { test, expect } from '@playwright/test';

test.fixme('TodoMVC core journey', async ({ page }) => {
  // FIXME: The Knockout.js TodoMVC app on the test server has missing dependencies:
  // - knockout-latest.js returns 404 (not found at /todomvc-knockoutjs/node_modules/knockout/build/output/knockout-latest.js)
  // - director.js returns 404 (not found at /todomvc-knockoutjs/node_modules/director/build/director.js)
  // Without these dependencies, the Knockout application fails to initialize (ReferenceError: ko is not defined),
  // making the todo functionality non-operational. The test cannot pass until the server environment is fixed.
  await page.goto('/todomvc-knockoutjs/index.html');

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
