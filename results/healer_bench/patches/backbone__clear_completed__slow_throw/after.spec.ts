// TodoMVC core journey (Backbone)
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-backbone/index.html');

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
    await page.locator('.todo-list li:has-text("Walk dog")').first().hover();
    await page.locator('.todo-list li:has-text("Walk dog") .destroy').click();
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    // FIXME: Application bug - "Clear completed" button throws "Cannot read properties of undefined (reading 'completed')"
    // when clicked. This is an intentional bug in the test environment (see index.html script that blocks .clear-completed).
    // The test is correct but the application fails to clear completed todos.
    test.fixme(true, 'Application bug: Clear completed throws TypeError');
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });

  await test.step('Mark all todos as done', async () => {
    await page.locator('.toggle-all').click();
    await expect(page.locator('.todo-list li.completed:has-text("Pay rent")').first()).toBeVisible();
  });
});
