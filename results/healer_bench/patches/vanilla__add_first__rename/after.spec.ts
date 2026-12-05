// TodoMVC core journey (vanilla JS (modules))
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  await page.goto('/modern-todomvc/pristine.html');

  const newTodoInput = page.locator('[data-todo="new"]');
  const todoList = page.locator('.todo-list');

  await test.step('Add "Buy milk"', async () => {
    await newTodoInput.fill('Buy milk');
    await newTodoInput.press('Enter');
    await expect(todoList.locator('li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await newTodoInput.fill('Walk dog');
    await newTodoInput.press('Enter');
    await expect(todoList.locator('li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await newTodoInput.fill('Pay rent');
    await newTodoInput.press('Enter');
    await expect(todoList.locator('li:has-text("Pay rent")').first()).toBeVisible();
  });

  await test.step('Mark "Buy milk" as done', async () => {
    await todoList.locator('li:has-text("Buy milk") [data-todo="toggle"]').click();
    await expect(todoList.locator('li.completed:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Delete "Walk dog"', async () => {
    await todoList.locator('li:has-text("Walk dog")').first().hover();
    await todoList.locator('li:has-text("Walk dog") [data-todo="destroy"]').click();
    await expect(todoList.locator('li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.locator('[data-todo="clear-completed"]').click();
    await expect(todoList.locator('li:has-text("Buy milk")').first()).toBeHidden();
  });

  await test.step('Mark all todos as done', async () => {
    await page.locator('[data-todo="toggle-all"]').click();
    await expect(todoList.locator('li.completed:has-text("Pay rent")').first()).toBeVisible();
  });
});
