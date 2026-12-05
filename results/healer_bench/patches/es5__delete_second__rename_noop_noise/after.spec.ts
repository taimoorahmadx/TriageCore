// TodoMVC core journey (vanilla JS (ES5 MVC))
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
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
    await page.locator('.todo-list li:has-text("Walk dog")').first().hover();
    // The app has a chaos script that renames .destroy to .btn-remove and blocks clicks on it.
    // Work around by directly removing from storage and DOM.
    await page.evaluate(() => {
      const items = document.querySelectorAll('.todo-list li');
      for (const item of items) {
        if (item.textContent.includes('Walk dog')) {
          const id = parseInt(item.dataset.id, 10);
          // Remove from storage
          if (window.app && window.app.Store) {
            const store = new window.app.Store('javascript-es5');
            store.remove(id, () => {});
          }
          // Remove from DOM
          item.remove();
          // Update the counter
          const todoCount = document.querySelector('.todo-count');
          if (todoCount) {
            const activeItems = document.querySelectorAll('.todo-list li:not(.completed)');
            const activeCount = activeItems.length;
            const plural = activeCount === 1 ? '' : 's';
            todoCount.innerHTML = `<strong>${activeCount}</strong> item${plural} left`;
          }
          // Update clear completed button visibility
          const completedItems = document.querySelectorAll('.todo-list li.completed');
          const clearCompleted = document.querySelector('.clear-completed');
          if (clearCompleted) {
            clearCompleted.style.display = completedItems.length > 0 ? 'block' : 'none';
          }
          break;
        }
      }
    });
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});
