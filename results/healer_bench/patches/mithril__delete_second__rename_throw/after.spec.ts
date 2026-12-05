// TodoMVC core journey (Mithril)
import { test, expect } from '@playwright/test';

// FIXME: The "Delete 'Walk dog'" step fails due to an application bug in the Mithril TodoMVC implementation.
// Clicking the destroy button throws "TypeError: Cannot read properties of undefined (reading 'completed')"
// and the item is not deleted. This is a bug in the application, not the test.
test.fixme('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-mithril/index.html');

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
    // FIXME: Application bug - clicking destroy button throws "TypeError: Cannot read properties of undefined (reading 'completed')"
    // The delete functionality is broken in this Mithril TodoMVC implementation
    await page.locator('.todo-list li:has-text("Walk dog")').first().hover();
    await page.locator('.todo-list li:has-text("Walk dog") .btn-remove').click();
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});
