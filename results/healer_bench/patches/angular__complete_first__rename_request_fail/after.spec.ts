// TodoMVC core journey (Angular)
import { test, expect } from '@playwright/test';

test('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-angular/index.html');

  // Helper to get todo item by text
  const getTodoItem = (text: string) => page.getByRole('listitem').filter({ hasText: text });

  await test.step('Add "Buy milk"', async () => {
    await page.getByPlaceholder('What needs to be done?').fill('Buy milk');
    await page.getByPlaceholder('What needs to be done?').press('Enter');
    await expect(getTodoItem('Buy milk')).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await page.getByPlaceholder('What needs to be done?').fill('Walk dog');
    await page.getByPlaceholder('What needs to be done?').press('Enter');
    await expect(getTodoItem('Walk dog')).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await page.getByPlaceholder('What needs to be done?').fill('Pay rent');
    await page.getByPlaceholder('What needs to be done?').press('Enter');
    await expect(getTodoItem('Pay rent')).toBeVisible();
  });

  await test.step('Mark "Buy milk" as done', async () => {
    await getTodoItem('Buy milk').getByRole('checkbox').click();
    // Check that the item gets completed class (or check checkbox state)
    await expect(getTodoItem('Buy milk').getByRole('checkbox')).toBeChecked();
  });

  await test.step('Delete "Walk dog"', async () => {
    const walkDogItem = getTodoItem('Walk dog');
    await walkDogItem.hover();
    // The destroy button is the "×" text - click it
    await walkDogItem.locator('text=×').click();
    await expect(walkDogItem).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await page.getByRole('button', { name: 'Clear completed' }).click();
    await expect(getTodoItem('Buy milk')).toBeHidden();
  });

  await test.step('Mark all todos as done', async () => {
    await page.getByRole('checkbox', { name: 'Toggle All' }).click();
    await expect(getTodoItem('Pay rent').getByRole('checkbox')).toBeChecked();
  });
});
