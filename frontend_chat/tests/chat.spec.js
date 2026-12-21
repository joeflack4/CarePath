import { expect, overflow, signIn, test } from './fixtures'

// Runs against a live app in mock mode.
test.beforeEach(async ({ page }) => {
  await signIn(page, 'admin')
  await page.goto('/#chat/P000123')
})

const answer = (page) => page.getByTestId('answer')
const history = (page) => page.getByRole('complementary', { name: 'Chat history' })
  .or(page.getByRole('dialog', { name: 'Chat history' }))
const openHistory = (page) => page.getByRole('button', { name: 'History', exact: true }).click()

async function send(page, question) {
  await page.getByLabel('Your Question').fill(question)
  await page.getByRole('button', { name: 'Submit' }).click()
}

async function ask(page, question) {
  await send(page, question)
  await expect(answer(page)).toBeVisible({ timeout: 30_000 })
}

const reply = (text) => ({
  json: { response: text, conversation_id: 'CONV-STUB', trace_id: 'TRACE-STUB', llm_mode: 'mock', inference_time_ms: 5 },
})

// Holds each question until the test answers it
async function holdAnswers(page) {
  const held = []
  await page.route('**/triage', (route) => { held.push(route) })
  return async (number, text) => {
    await expect.poll(() => held.length).toBeGreaterThan(number)
    const done = page.waitForResponse('**/triage')
    await held[number].fulfill(reply(text))
    await (await done).finished()
  }
}

test('an answer is added to the history and can be opened again', async ({ page }) => {
  await openHistory(page)
  const question = `What are my medications? (${Date.now()})`
  await ask(page, question)
  await expect(answer(page)).toContainText('This is a mock response')

  // Technical ids are tucked away
  await expect(page.getByText(/CONV-.*-P000123-/)).toBeHidden()
  await page.getByText('Details', { exact: true }).click()
  await expect(page.getByText(/CONV-.*-P000123-/)).toBeVisible()

  // The panel was open while asking, and now has the question, on the first page or (oldest first) the last
  const item = history(page).getByRole('button', { name: question })
  await expect(history(page).getByRole('listitem').first()).toBeVisible()
  const next = history(page).getByRole('button', { name: 'Next' })
  while (!(await item.isVisible()) && await next.isVisible() && await next.isEnabled()) {
    const pageNumber = await history(page).getByText(/^Page \d+ of/).textContent()
    await next.click()
    await expect(history(page).getByText(pageNumber, { exact: true })).toBeHidden()
    await expect(history(page).getByRole('listitem').first()).toBeVisible()
  }

  await page.getByRole('button', { name: 'New chat' }).click()
  await expect(answer(page)).toBeHidden()
  await item.click()
  await expect(page.getByTestId('asked')).toHaveText(question)
  await expect(answer(page)).toContainText('This is a mock response')
  await page.getByRole('button', { name: 'New chat' }).click()
  await expect(answer(page)).toBeHidden()
  await expect(page.getByLabel('Your Question')).toHaveValue('')
})

test('the answer is still there after switching tabs', async ({ page }) => {
  await ask(page, 'What are my medications?')
  await page.getByRole('button', { name: 'Labs' }).click()
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  await expect(answer(page)).toContainText('This is a mock response')
})

test('a late answer is not shown under a new question', async ({ page }) => {
  const release = await holdAnswers(page)
  await send(page, 'First question')
  await page.getByRole('button', { name: 'New chat' }).click()
  await send(page, 'Second question')
  await release(0, 'Answer to the first')
  await expect(page.getByRole('button', { name: 'Submitting...' })).toBeVisible()
  await expect(answer(page)).toBeHidden()
  await release(1, 'Answer to the second')
  await expect(answer(page)).toHaveText('Answer to the second')
  await expect(page.getByTestId('asked')).toHaveText('Second question')
})

test('a late answer is not shown after the patient has changed', async ({ page }) => {
  const release = await holdAnswers(page)
  await send(page, 'About the first patient')
  await page.goto('/#patient/MRN1001')
  await page.getByRole('region', { name: 'Lab results', exact: true }).getByRole('button', { name: 'Ask about this' }).first().click()
  await expect(page.getByRole('heading', { name: 'Ask about Mateo Rivera' })).toBeVisible()
  await release(0, 'Answer about the first patient')
  await expect(page.getByLabel('Your Question')).toHaveValue(/^What does the latest .* result mean\?$/)
  await expect(answer(page)).toBeHidden()
})

test('only the allowed models are offered', async ({ page }) => {
  await expect(page.getByLabel('LLM Mode').getByRole('option')).toHaveText(['Server Default', 'Mock (Testing)'])
})

test('on a phone the history covers the chat, works by keyboard and nothing runs off', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await ask(page, 'What are my medications?')
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await openHistory(page)
  const panel = page.getByRole('dialog', { name: 'Chat history' })
  await expect(panel.getByRole('listitem').first()).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await expect(page.getByRole('button', { name: 'History', exact: true })).toBeFocused()
  await openHistory(page)
  await panel.getByRole('listitem').first().getByRole('button').click()
  await expect(panel).toBeHidden()
  await expect(page.getByText(/^Past conversation/)).toBeVisible()
})

const MARKDOWN_ANSWER = [
  'Your latest A1c was **7.4%**.',
  '',
  '## Next steps',
  '',
  '- Repeat the test in 3 months',
  '- Keep a *food diary*',
  '',
  '<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>',
  '',
  '![tracker](https://example.com/x.png)',
].join('\n')

async function askWithStub(page, text) {
  await page.route('**/triage', (route) => route.fulfill(reply(text)))
  await ask(page, 'What was my last A1c result?')
}

test('answers show as formatted Markdown, not raw HTML or images', async ({ page }) => {
  await askWithStub(page, MARKDOWN_ANSWER)
  await expect(answer(page).locator('strong')).toHaveText('7.4%')
  await expect(answer(page).locator('li')).toHaveCount(2)
  await expect(answer(page).getByRole('heading', { name: 'Next steps' })).toBeVisible()
  await expect(answer(page)).not.toContainText('**')
  await expect(answer(page).locator('img, script')).toHaveCount(0)
  expect(await page.evaluate(() => window.__pwned)).toBeUndefined()
})

test('a long Markdown answer fits a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const long = Array.from({ length: 12 }, (_, i) => `- **Item ${i}** ${'word '.repeat(30)}`).join('\n')
    + '\n\n`' + 'x'.repeat(200) + '`\n\nhttps://example.com/' + 'a'.repeat(150)
  await askWithStub(page, long)
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('Markdown elements carry no stray node attribute', async ({ page }) => {
  await askWithStub(page, 'Hello **there**\n\n- one\n- two')
  await expect(answer(page).locator('[node]')).toHaveCount(0)
})

test('choosing another patient never shows the first one\'s late answer', async ({ page }) => {
  const release = await holdAnswers(page)
  await send(page, 'About the first patient')
  await page.goto('/#chat/MRN1001')
  await expect(page.getByRole('heading', { name: 'Ask about Mateo Rivera' })).toBeVisible()
  await release(0, 'Answer about the first patient')
  await expect(answer(page)).toBeHidden()
  await expect(page.getByLabel('Your Question')).toHaveValue('')
})

test('a patient asks about themselves and sees only their own history, with no technical ids', async ({ page }) => {
  await ask(page, 'About somebody else') // As the admin, about P000123
  await signIn(page, 'MRN1001')
  await page.goto('/#chat')
  await page.reload()

  await expect(page.getByRole('heading', { name: 'Ask about your health' })).toBeVisible()
  await expect(page.getByLabel('LLM Mode')).toHaveCount(0)
  const question = `What are my medications? (${Date.now()})`
  await ask(page, question)
  await expect(page.getByText('Details', { exact: true })).toHaveCount(0)
  await openHistory(page)
  await expect(history(page).getByRole('button', { name: question })).toBeVisible()
  await expect(history(page).getByRole('radio')).toHaveCount(0)
  await expect(history(page)).not.toContainText('About somebody else')
  await history(page).getByRole('button', { name: question }).click()
  await expect(page.getByTestId('asked')).toHaveText(question)
  await expect(page.locator('main')).not.toContainText(/CONV-|TRACE|MRN|P000123/)
})

test('the admin can see everyone\'s history', async ({ page }) => {
  await openHistory(page)
  await ask(page, `About P000123 (${Date.now()})`)
  await page.goto('/#chat/MRN1002')
  await expect(history(page)).not.toContainText('About P000123')
  await history(page).getByRole('radio', { name: 'Everyone' }).check()
  await expect(history(page)).toContainText('About P000123')
})
