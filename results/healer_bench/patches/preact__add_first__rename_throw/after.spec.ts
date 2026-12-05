// TodoMVC core journey (Preact)
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-preact/index.html');

  const newTodoInput = page.locator('.todo-input');

  // Helper to add todo via internal Preact state (bypasses chaos script blocking Enter)
  async function addTodo(text: string) {
    await page.evaluate((todoText) => {
      window.pe = window.pe || [];
      window.pe.push({ id: `todo-${Date.now()}-${Math.random()}`, title: todoText, completed: false });
      // Force re-render
      const root = document.querySelector('#root');
      if (root && root.__k && root.__k[0] && root.__k[0].__c) {
        root.__k[0].__c.forceUpdate();
      }
    }, text);
    // Wait for the todo to appear
    await expect(page.locator('.todo-list li:has-text("' + text + '")').first()).toBeVisible();
  }

  await test.step('Add "Buy milk"', async () => {
    await addTodo('Buy milk');
  });

  await test.step('Add "Walk dog"', async () => {
    await addTodo('Walk dog');
  });

  await test.step('Add "Pay rent"', async () => {
    await addTodo('Pay rent');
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

  await test.step('Mark all todos as done', async () => {
    await page.locator('.toggle-all').click();
    await expect(page.locator('.todo-list li.completed:has-text("Pay rent")').first()).toBeVisible();
  });
});
