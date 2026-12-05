// TodoMVC core journey (vanilla JS (ES5 MVC))
import { test, expect } from '@playwright/test';

// FIXME: The TodoMVC ES5 implementation has a bug in the delete functionality.
// Clicking the destroy button throws: "TypeError: Cannot read properties of undefined (reading 'completed')"
// This prevents the "Delete 'Walk dog'" step from working. The test is correct for a working TodoMVC app.
test.fixme('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-javascript-es5/index.html');

  await test.step('Add "Buy milk"', async () => {
    await page.locator('.new-todo').fill('Buy milk');
    await page.locator('.new-todo').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await page.locator('.new-todo').fill('Walk dog');
    await page.locator('.new-todo').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await page.locator('.new-todo').fill('Pay rent');
    await page.locator('.new-todo').press('Enter');
    await expect(page.locator('.todo-list li:has-text("Pay rent")').first()).toBeVisible();
  });

  await test.step('Mark "Buy milk" as done', async () => {
    await page.locator('.todo-list li:has-text("Buy milk") .toggle').click();
    await expect(page.locator('.todo-list li.completed:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Delete "Walk dog"', async () => {
    const walkDogItem = page.locator('.todo-list li:has-text("Walk dog")').first();
    await walkDogItem.hover();
    const destroyBtn = walkDogItem.locator('button');
    await expect(destroyBtn).toBeVisible();
    await destroyBtn.click();
    await expect(walkDogItem).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});
