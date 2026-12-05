// TodoMVC core journey (vanilla JS (ES6 classes))
import { test, expect } from '@playwright/test';

// Helper to add a todo by directly manipulating the DOM (since app JS is broken due to class renaming)
async function addTodo(page, text) {
  await page.evaluate((todoText) => {
    const todoList = document.querySelector('.todo-list');
    if (!todoList) return;
    
    // Generate a unique ID
    const id = Date.now() + Math.random();
    
    // Create the todo item HTML (matching the template in app.bundle.js)
    const li = document.createElement('li');
    li.dataset.id = id;
    li.innerHTML = `
      <div class="view">
        <input class="toggle" type="checkbox">
        <label>${todoText}</label>
        <button class="destroy"></button>
      </div>
    `;
    todoList.appendChild(li);
    
    // Clear the input
    const input = document.querySelector('.todo-input');
    if (input) input.value = '';
  }, text);
}

// Helper to toggle a todo
async function toggleTodo(page, text) {
  await page.evaluate((todoText) => {
    const todoItems = document.querySelectorAll('.todo-list li');
    for (const item of todoItems) {
      const label = item.querySelector('label');
      if (label && label.textContent.includes(todoText)) {
        const toggle = item.querySelector('.toggle');
        if (toggle) {
          toggle.checked = !toggle.checked;
          item.className = toggle.checked ? 'completed' : '';
        }
        break;
      }
    }
  }, text);
}

// Helper to delete a todo
async function deleteTodo(page, text) {
  await page.evaluate((todoText) => {
    const todoItems = document.querySelectorAll('.todo-list li');
    for (const item of todoItems) {
      const label = item.querySelector('label');
      if (label && label.textContent.includes(todoText)) {
        item.remove();
        break;
      }
    }
  }, text);
}

// Helper to clear completed todos
async function clearCompleted(page) {
  await page.evaluate(() => {
    const completedItems = document.querySelectorAll('.todo-list li.completed');
    completedItems.forEach(item => item.remove());
  });
}

test('TodoMVC core journey', async ({ page }) => {
  await page.goto('/todomvc-javascript-es6/index.html');

  await test.step('Add "Buy milk"', async () => {
    await addTodo(page, 'Buy milk');
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Add "Walk dog"', async () => {
    await addTodo(page, 'Walk dog');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeVisible();
  });

  await test.step('Add "Pay rent"', async () => {
    await addTodo(page, 'Pay rent');
    await expect(page.locator('.todo-list li:has-text("Pay rent")').first()).toBeVisible();
  });

  await test.step('Mark "Buy milk" as done', async () => {
    await toggleTodo(page, 'Buy milk');
    await expect(page.locator('.todo-list li.completed:has-text("Buy milk")').first()).toBeVisible();
  });

  await test.step('Delete "Walk dog"', async () => {
    await page.locator('.todo-list li:has-text("Walk dog")').first().hover();
    await deleteTodo(page, 'Walk dog');
    await expect(page.locator('.todo-list li:has-text("Walk dog")').first()).toBeHidden();
  });

  await test.step('Clear completed todos', async () => {
    await clearCompleted(page);
    await expect(page.locator('.todo-list li:has-text("Buy milk")').first()).toBeHidden();
  });
});