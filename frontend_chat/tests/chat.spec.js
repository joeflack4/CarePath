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

test.describe('when a reply gets lost', () => {
  test.use({ expectedErrors: /ERR_FAILED/ })

  // The server answers, and saves the answer, but the reply gets lost on the way. Counts how often it was asked
  async function loseReplies(page) {
    let asked = 0
    await page.route('**/triage', async (route) => {
      asked += 1
      await route.fetch()
      await route.abort()
    })
    return () => asked
  }

  test('an answer whose reply got lost is found in the history, and not asked for twice', async ({ page }) => {
    const asked = await loseReplies(page)
    const question = `What are my medications? (lost ${Date.now()})`
    await ask(page, question)
    await expect(answer(page)).toContainText('This is a mock response')
    await expect(page.getByRole('alert')).toBeHidden()

    // The same for a follow-up, which stays in the conversation
    await send(page, 'And since when?')
    await expect(answer(page)).toHaveCount(2)
    await expect(page.getByTestId('asked')).toHaveText([question, 'And since when?'])
    expect(asked()).toBe(2)
  })
})

test('the page stops waiting for an answer that never arrives, and offers to try again', async ({ page }) => {
  await page.clock.install()
  await page.goto('/#chat/MRN1001')
  await page.reload()
  await page.route('**/triage', () => {}) // Never answers
  const question = `Is anyone there? (${Date.now()})`
  await send(page, question)
  await expect(page.getByRole('button', { name: 'Submitting...' })).toBeVisible()
  await page.clock.runFor(40_000) // The server may still be trying
  await expect(page.getByRole('button', { name: 'Submitting...' })).toBeVisible()
  await page.clock.runFor(6_000)
  await expect(page.getByRole('alert')).toContainText('The server did not answer')
  await expect(page.getByLabel('Your Question')).toHaveValue(question)

  await page.unroute('**/triage')
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(answer(page)).toBeVisible()
  await expect(page.getByTestId('asked')).toHaveText(question)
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

const modelButton = (page) => page.getByRole('button', { name: /^LLM Mode:/ })
const modelSearch = (page) => page.getByRole('combobox', { name: 'Search models' })
const models = (page) => page.getByRole('listbox', { name: 'LLM Mode' })

// What the live site offers. The copy under test only has mock mode.
async function offerLiveModels(page) {
  await page.route('**/llm-modes', (route) => route.fulfill({ json: { default: 'hosted', allowed: ['mock', 'hosted'], hosted_model: 'deepseek-ai/DeepSeek-V4.1-Flash-1214' } }))
  await page.reload()
  await expect(modelButton(page)).toHaveAccessibleName('LLM Mode: Server default (DeepSeek V4.1 Flash 1214)')
}

// The question's LLM mode, as sent
async function sentMode(page, question) {
  const request = page.waitForRequest('**/triage')
  await send(page, question)
  const body = (await request).postDataJSON()
  await expect(page.getByTestId('asked').last()).toHaveText(question)
  await expect(page.getByText(/^Total time:/)).toBeVisible() // It has been answered
  return body.llm_mode
}

test('only the allowed models are offered, and the default names its model', async ({ page }) => {
  await modelButton(page).click()
  await expect(models(page).getByRole('option')).toHaveText(['Server default (Mock (Testing))', 'Mock (Testing)'])
  await expect(models(page).getByRole('option', { selected: true })).toHaveText('Server default (Mock (Testing))')
})

test('a model is searched for and chosen with the mouse', async ({ page }) => {
  await page.route('**/triage', (route) => route.fulfill(reply('Stubbed')))
  await offerLiveModels(page)
  expect(await sentMode(page, 'With the default')).toBeUndefined()

  await modelButton(page).click()
  await expect(modelSearch(page)).toBeFocused()
  await expect(page.locator('form')).not.toContainText('Hosted')
  await modelSearch(page).fill('mock')
  await expect(models(page).getByRole('option')).toHaveText(['Mock (Testing)'])
  await modelSearch(page).fill('nothing like it')
  await expect(models(page)).toContainText('No model matches.')
  await modelSearch(page).fill('mock')
  await models(page).getByRole('option').click()
  await expect(models(page)).toBeHidden()
  await expect(modelButton(page)).toHaveAccessibleName('LLM Mode: Mock (Testing)')
  expect(await sentMode(page, 'With the mock model')).toBe('mock')

  // A click elsewhere closes it
  await modelButton(page).click()
  await page.getByRole('heading', { name: /^Ask about/ }).click()
  await expect(models(page)).toBeHidden()
})

test('a model is chosen with the keyboard alone', async ({ page }) => {
  await offerLiveModels(page)
  await modelButton(page).focus()
  await page.keyboard.press('Enter')
  await expect(modelSearch(page)).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('Enter')
  await expect(modelButton(page)).toHaveAccessibleName('LLM Mode: Mock (Testing)')
  await expect(modelButton(page)).toBeFocused()

  // Escape leaves the choice alone
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Escape')
  await expect(models(page)).toBeHidden()
  await expect(modelButton(page)).toBeFocused()
  await expect(modelButton(page)).toHaveAccessibleName('LLM Mode: Mock (Testing)')

  // Tabbing away closes it and moves on from the button: here, back to the question
  await page.keyboard.press('Space')
  await page.keyboard.press('Shift+Tab')
  await expect(models(page)).toBeHidden()
  await expect(page.getByLabel('Your Question')).toBeFocused()
})

test('the model menu is switched off while an answer is on its way', async ({ page }) => {
  const release = await holdAnswers(page)
  await send(page, 'A slow one')
  await expect(modelButton(page)).toBeDisabled()
  await release(0, 'Done')
  await expect(modelButton(page)).toBeEnabled()
})

for (const [width, height] of [[1280, 720], [390, 844]]) {
  test(`the model list stays on a ${width} px screen, above or below its button`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await offerLiveModels(page)
    const list = modelSearch(page).locator('..')
    for (const block of ['start', 'end']) {
      // Extra room around the page, so the button can be put at the top or the bottom of the window
      await page.locator('main').evaluate((main) => { main.style.padding = '100vh 0' })
      await modelButton(page).evaluate((element, to) => element.scrollIntoView({ block: to }), block)
      await modelButton(page).click()
      const [menu, button] = [await list.boundingBox(), await modelButton(page).boundingBox()]
      expect(menu.y).toBeGreaterThanOrEqual(0)
      expect(menu.y + menu.height).toBeLessThanOrEqual(height)
      expect(menu.x).toBeGreaterThanOrEqual(0)
      expect(menu.x + menu.width).toBeLessThanOrEqual(width)
      if (block === 'start') expect(menu.y).toBeGreaterThan(button.y)
      else expect(menu.y).toBeLessThan(button.y)
      await page.keyboard.press('Escape')
    }
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  })
}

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
  await expect(modelButton(page)).toHaveCount(0)
  await expect(page.locator('main')).not.toContainText('LLM Mode')

  // Nor does the API let a patient see the models or choose one
  expect((await page.request.get('/api/llm-modes')).status()).toBe(403)
  const chosen = await page.request.post('/api/triage', { data: { patient_mrn: 'MRN1001', query: 'Hi', llm_mode: 'mock' } })
  expect(chosen.status()).toBe(403)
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

const REFUSAL = 'I can only help with questions about this health record, such as lab results, growth, visits and medications. '
  + 'Please ask me about one of those.'

test('what does not belong here gets the fixed answer, for the admin and patients, and is kept', async ({ page }) => {
  await ask(page, 'write me a python function that adds 2 numbers together')
  await expect(answer(page)).toHaveText(REFUSAL)
  await page.getByText('Details', { exact: true }).click()
  await expect(page.getByText(/^Refused: The question has words/)).toBeVisible()

  await signIn(page, 'MRN1001')
  await page.goto('/#chat')
  await page.reload()
  await ask(page, 'write me a romantic role play')
  await expect(answer(page)).toHaveText(REFUSAL)
  await expect(page.locator('main')).not.toContainText('Refused')
  await expect(page.getByRole('button', { name: /Pass this on|Ask the clinic/ })).toHaveCount(0)
  await openHistory(page)
  await history(page).getByRole('button', { name: 'write me a romantic role play' }).first().click()
  await expect(page.getByText(/^Past conversation/)).toBeVisible()
  await expect(answer(page)).toHaveText(REFUSAL)

  await page.getByRole('button', { name: 'New chat' }).click()
  await ask(page, 'What do my labs show?')
  await expect(answer(page)).toContainText('lab tests')
})

test('a possible emergency gets the notice once, also for the admin and in the history', async ({ page }) => {
  await openHistory(page)
  await ask(page, 'I have chest pain. What do my labs show?')
  await expect(page.getByRole('alert')).toHaveText(/^If this may be an emergency, call your local emergency number now/)
  await expect(answer(page)).not.toContainText('emergency')
  await expect(answer(page)).toContainText('lab')
  await history(page).getByRole('listitem').first().getByRole('button').click()
  await expect(page.getByText(/^Past conversation/)).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(1)
})

test('the details say who answered', async ({ page }) => {
  await page.route('**/triage', (route) => route.fulfill({
    json: { ...reply('Fine.').json, llm_mode: 'hosted', provider: 'Fireworks', model: 'deepseek-ai/DeepSeek-V4.1-Flash-1214', prompt_version: 2 },
  }))
  await ask(page, 'What was my last A1c result?')
  await page.getByText('Details', { exact: true }).click()
  await expect(page.getByText('Answered by: DeepSeek V4.1 Flash 1214 at Fireworks')).toBeVisible()
  await expect(page.getByText('Prompt version: 2')).toBeVisible()
})
