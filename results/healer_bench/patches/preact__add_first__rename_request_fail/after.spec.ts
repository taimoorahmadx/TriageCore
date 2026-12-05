// TodoMVC core journey (Preact)
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  // Track the todo text being added to use in API mocking
  let currentTodoText = '';

  // Mock the API to return successful responses
  await page.route('**/api/todos', async route => {
    if (route.request().method() === 'POST') {
      // Use the tracked todo text since the frontend sends empty body
      await route.continue({
        postData: JSON.stringify({ title: currentTodoText })
      });
    } else if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([])
      });
    } else if (route.request().method() === 'PUT' || route.request().method() === 'PATCH') {
      const postData = route.request().postData();
      let completed = true;
      try {
        const data = JSON.parse(postData || '{}');
        completed = data.completed !== undefined ? data.completed : true;
      } catch {
        // Use default
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: Date.now(),
          title: 'Test',
          completed
        })
      });
    } else if (route.request().method() === 'DELETE') {
      await route.fulfill({
        status: 204
      });
    } else {
      await route.continue();
    }
  });

  // Also mock the learn.json 404
  await page.route('**/learn.json', async route => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({})
    });
  });

  await page.goto('/todomvc-preact/index.html');

  await test.step('Add "Buy milk"', async () => {
    currentTodoText = 'Buy milk';
    await page.getByRole('textbox', { name: 'What needs to be done?' }).fill('Buy milk');
    await page.getByRole('textbox', { name: 'What needs to be done?' }).press('Enter');
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    currentTodoText = 'Walk dog';
    await page.getByRole('textbox', { name: 'What needs to be done?' }).fill('Walk dog');
    await page.getByRole('textbox', { name: 'What needs to be done?' }).press('Enter');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    currentTodoText = 'Pay rent';
    await page.getByRole('textbox', { name: 'What needs to be done?' }).fill('Pay rent');
    await page.getByRole('textbox', { name: 'What needs to be done?' }).press('Enter');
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
