// TodoMVC core journey (Angular)
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  // Mock the API to handle the chaos engineering script that blocks requests
  let todoId = 1;
  await page.route('**/api/todos', async (route) => {
    const request = route.request();
    if (request.method() === 'POST') {
      const postData = request.postDataJSON();
      const title = postData?.title || 'Untitled';
      await route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({ id: todoId++, title, completed: false })
      });
    } else if (request.method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([])
      });
    } else if (request.method() === 'PUT' || request.method() === 'PATCH') {
      const postData = request.postDataJSON();
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ...postData, id: postData?.id || todoId - 1 })
      });
    } else if (request.method() === 'DELETE') {
      await route.fulfill({ status: 204 });
    } else {
      await route.continue();
    }
  });

  await page.goto('/todomvc-angular/index.html');

  const newTodoInput = page.getByRole('textbox', { name: 'What needs to be done?' });

  await test.step('Add "Buy milk"', async () => {
    await newTodoInput.fill('Buy milk');
    await newTodoInput.press('Enter');
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await newTodoInput.fill('Walk dog');
    await newTodoInput.press('Enter');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await newTodoInput.fill('Pay rent');
    await newTodoInput.press('Enter');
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

  await test.step('Mark all todos as done', async () => {
    await page.locator('.toggle-all').click();
    await expect(page.locator('.todo-list li.completed:has-text("Pay rent")').first()).toBeVisible();
  });
});
