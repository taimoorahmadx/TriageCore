// TodoMVC core journey (Knockout)
import { test, expect } from '@playwright/test';

// Pre-fetch Knockout.js and Director.js from CDN
let knockoutJs: string;
let directorJs: string;

test.beforeAll(async () => {
  const [koResp, dirResp] = await Promise.all([
    fetch('https://cdnjs.cloudflare.com/ajax/libs/knockout/3.5.1/knockout-latest.js'),
    fetch('https://cdnjs.cloudflare.com/ajax/libs/Director/1.2.8/director.min.js'),
  ]);
  knockoutJs = await koResp.text();
  directorJs = await dirResp.text();
});

test('TodoMVC core journey', async ({ page }) => {
  // Intercept missing Knockout.js and Director.js dependencies and serve from CDN
  await page.route('**/node_modules/knockout/build/output/knockout-latest.js', async route => {
    await route.fulfill({ body: knockoutJs, contentType: 'application/javascript' });
  });
  await page.route('**/node_modules/director/build/director.js', async route => {
    await route.fulfill({ body: directorJs, contentType: 'application/javascript' });
  });

  await page.goto('/todomvc-knockoutjs/index.html');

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
    await expect(page.locator('.clear-completed')).toBeVisible();
    await page.locator('.clear-completed').click();
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});
