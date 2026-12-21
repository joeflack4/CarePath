import { expect, overflow, test } from './fixtures'

// Runs against a live app in mock mode.
test.beforeEach(async ({ page }) => {
  await page.goto('/#chat')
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
  await ask(page, 'What are my medications?')
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Chat History' }).click()
  await expect(page.getByRole('table')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})
