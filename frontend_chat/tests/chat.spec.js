import { expect, test } from '@playwright/test'

// Runs against a live app in mock mode. Fails on any browser console error.
test.beforeEach(async ({ page }) => {
  page.consoleErrors = []
  page.on('console', (message) => {
    if (message.type() === 'error') page.consoleErrors.push(message.text())
  })
  page.on('pageerror', (error) => page.consoleErrors.push(String(error)))
  await page.goto('/')
})

test.afterEach(async ({ page }) => {
  expect(page.consoleErrors).toEqual([])
})

async function ask(page, question) {
  await page.getByLabel('Your Question').fill(question)
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByRole('heading', { name: 'Response' })).toBeVisible({ timeout: 30_000 })
}

test('a question gets an answer that is kept in the history', async ({ page }) => {
  const question = `What are my medications? (${Date.now()})`
  await ask(page, question)
  await expect(page.getByText('This is a mock response')).toBeVisible()
  await expect(page.getByText(/CONV-.*-P000123-/)).toBeVisible()

  await page.getByRole('button', { name: 'Chat History' }).click()
  await expect(page.getByRole('cell', { name: 'P000123' }).first()).toBeVisible()
  // Older entries come first, so ours may be on the last page
  const next = page.getByRole('button', { name: 'Next' })
  while (await next.isVisible() && await next.isEnabled()) {
    const pageNumber = await page.getByText(/^Page \d+ of/).textContent()
    await next.click()
    await expect(page.getByText(pageNumber, { exact: true })).toBeHidden()
    await expect(page.getByRole('table')).toBeVisible()
  }
  await expect(page.getByRole('cell', { name: question })).toBeVisible()

  // The answer is still there after switching tabs, until New Chat
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  await expect(page.getByText('This is a mock response')).toBeVisible()
  await page.getByRole('button', { name: 'New Chat' }).click()
  await expect(page.getByText('This is a mock response')).toBeHidden()
  await expect(page.getByLabel('Your Question')).toHaveValue('')
})

test('only the allowed models are offered', async ({ page }) => {
  await expect(page.getByLabel('LLM Mode').getByRole('option')).toHaveText(['Server Default', 'Mock (Testing)'])
})

test('nothing runs off a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  await ask(page, 'What are my medications?')
  expect(await overflow()).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Chat History' }).click()
  await expect(page.getByRole('table')).toBeVisible()
  expect(await overflow()).toBeLessThanOrEqual(0)
})
