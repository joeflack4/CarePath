import { expect, overflow, signIn, test } from './fixtures'

// Follow-up questions: the thread, going on with a saved conversation, and what stops one. Runs against a live app in mock mode
// unless a test makes up the answers itself.
test.use({ expectedErrors: /status of (404|500)/ })

const answers = (page) => page.getByTestId('answer')
const asked = (page) => page.getByTestId('asked')
const box = (page) => page.getByLabel('Your Question')
const button = (page, name) => page.getByRole('button', { name, exact: true })
const history = (page) => page.getByRole('complementary', { name: 'Chat history' })
  .or(page.getByRole('dialog', { name: 'Chat history' }))

async function open(page, who = 'MRN1001') {
  // Asked beside every patient's question. The server takes 20 a minute from one address, and the inbox's own tests need them
  await page.route('**/inbox/route', (route) => route.fulfill({ json: { to: 'chat', reason: '', offer: null, notice: null, test: null } }))
  await signIn(page, who)
  await page.goto(who === 'admin' ? '/#chat/MRN1001' : '/#chat')
  await page.reload()
}

async function ask(page, question, number) {
  await box(page).fill(question)
  await button(page, 'Submit').click()
  await expect(answers(page)).toHaveCount(number)
}

// Made-up answers: each call gets the next one. Returns the bodies that were sent
async function stub(page, ...replies) {
  const sent = []
  await page.route('**/triage', (route) => {
    const reply = replies[sent.length]
    sent.push(route.request().postDataJSON())
    return route.fulfill(reply.status ? reply : {
      json: { response: `Answer ${sent.length}`, conversation_id: 'CONV-STUB', trace_id: 'T', llm_mode: 'mock', turn: sent.length, turns_left: 9, ...reply },
    })
  })
  return sent
}

for (const [width, height] of [[1280, 720], [390, 844]]) {
  test(`a follow-up is understood, and the conversation is kept and continued, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await open(page)
    const first = `What was my last Potassium result? (${Date.now()})`
    await ask(page, first, 1)
    await expect(box(page)).toHaveValue('')
    await ask(page, 'And now?', 2)
    await expect(answers(page).last()).toContainText('The latest Potassium result')
    await expect(answers(page).last()).toBeInViewport()
    await expect(asked(page)).toHaveText([first, 'And now?'])
    expect(await overflow(page)).toBeLessThanOrEqual(0)

    await button(page, 'New chat').click()
    await expect(answers(page)).toHaveCount(0)
    await button(page, 'History').click()
    const line = history(page).getByRole('button', { name: first })
    await expect(line).toHaveCount(1)
    await expect(line).toContainText('2 questions')
    await line.click()
    await expect(page.getByText(/^Past conversation/)).toBeVisible()
    await expect(asked(page)).toHaveText([first, 'And now?'])
    await ask(page, 'And before that?', 3)
    await expect(answers(page).last()).toContainText('The latest Potassium result')
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  })
}

test('a question asked in another tab is shown too, and none is lost', async ({ page, context }) => {
  await open(page, 'MRN1002')
  const first = `What do my labs show? (${Date.now()})`
  await ask(page, first, 1)
  const other = await context.newPage()
  await other.goto('/#chat')
  await button(other, 'History').click()
  await history(other).getByRole('button', { name: first }).click()
  await ask(other, 'From the other tab', 2)
  await box(page).fill('From the first tab')
  await button(page, 'Submit').click()
  await expect(asked(page)).toHaveText([first, 'From the other tab', 'From the first tab'])
})

test('the admin can read what a patient asked, but not go on with it', async ({ page }) => {
  await open(page, 'MRN1003')
  const question = `What do my labs show? (${Date.now()})`
  await ask(page, question, 1)
  await page.goto('about:blank')
  await signIn(page)
  await page.goto('/#chat/MRN1003')
  await button(page, 'History').click()
  await history(page).getByRole('button', { name: question }).click()
  await expect(asked(page)).toHaveText(question)
  await expect(page.getByRole('note')).toHaveText(/only they can go on with it/)
  await expect(box(page)).toHaveCount(0)

  await page.goto('/#chat/MRN1001')
  await history(page).getByRole('radio', { name: 'Everyone' }).check()
  await history(page).getByRole('button', { name: question }).click()
  await button(page, 'New chat').click()
  await expect(box(page)).toBeVisible()
})

test('the browser names the conversation and sends nothing else about it', async ({ page }) => {
  const sent = await stub(page, {}, {}, { turn: 1 })
  await open(page)
  await ask(page, 'One?', 1)
  await ask(page, 'Two?', 2)
  await button(page, 'New chat').click()
  await ask(page, 'Three?', 1)
  expect(sent).toEqual([
    { patient_mrn: 'MRN1001', query: 'One?' },
    { patient_mrn: 'MRN1001', query: 'Two?', conversation_id: 'CONV-STUB' },
    { patient_mrn: 'MRN1001', query: 'Three?' },
  ])
})

test('the last questions are announced, and a full conversation offers a new one', async ({ page }) => {
  await stub(page, { turns_left: 1 }, { turns_left: 0 })
  await open(page)
  await ask(page, 'One?', 1)
  await expect(page.getByText('You can ask 1 more question in this chat.')).toBeVisible()
  await ask(page, 'Two?', 2)
  await expect(box(page)).toHaveCount(0)
  await expect(page.getByRole('note')).toHaveText(/reached its limit of questions. Start a new chat/)
  await button(page, 'New chat').click()
  await expect(box(page)).toBeVisible()
})

test('a conversation that is gone can be left with the question in hand', async ({ page }) => {
  const sent = await stub(page, {}, { status: 404, json: { detail: 'This conversation can’t be continued.' } }, { turn: 1 })
  await open(page)
  await ask(page, 'One?', 1)
  await box(page).fill('Two?')
  await button(page, 'Submit').click()
  await expect(page.getByRole('alert')).toContainText('can’t be continued')
  await button(page, 'Ask in a new chat').click()
  await expect(answers(page)).toHaveCount(0)
  await expect(box(page)).toHaveValue('Two?')
  await button(page, 'Submit').click()
  await expect(answers(page)).toHaveCount(1)
  expect(sent[2].conversation_id).toBeUndefined()
})

test('after a failure the conversation is still there, and Try again sends the question', async ({ page }) => {
  const sent = await stub(page, {}, { status: 500, json: {} }, { turn: 2 })
  await open(page)
  await ask(page, 'One?', 1)
  await box(page).fill('Two?')
  await button(page, 'Submit').click()
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(box(page)).toHaveValue('Two?')
  await expect(asked(page)).toHaveText(['One?'])
  await button(page, 'Try again').click()
  await expect(asked(page)).toHaveText(['One?', 'Two?'])
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(sent.map((body) => body.conversation_id)).toEqual([undefined, 'CONV-STUB', 'CONV-STUB'])
})

test('an answer that could not be saved says so', async ({ page }) => {
  await stub(page, { turn: null, turns_left: null, conversation_id: null })
  await open(page)
  await ask(page, 'One?', 1)
  await expect(page.getByText("This answer couldn't be saved, so the assistant won't remember it.")).toBeVisible()
})

for (const [width, height] of [[1280, 720], [390, 844]]) {
  test(`a long conversation says what is summarized for the AI, and still shows all of it, at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await stub(page, {}, {}, { summarized: 1 }, { summarized: 2, refused: true })
    await open(page)
    const note = page.getByText('Earlier messages are summarized for the AI')
    await ask(page, 'One?', 1)
    await ask(page, 'Two?', 2)
    await expect(note).toHaveCount(0)
    await ask(page, 'Three?', 3)
    const turns = page.getByRole('log').getByRole('listitem')
    await expect(turns.nth(0)).toContainText('Earlier messages are summarized for the AI')
    await ask(page, 'Four?', 4)
    await expect(turns.nth(1)).toContainText('Earlier messages are summarized for the AI')
    await expect(note).toHaveCount(1)
    await expect(asked(page)).toHaveText(['One?', 'Two?', 'Three?', 'Four?'])
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  })
}
