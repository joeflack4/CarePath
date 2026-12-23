import { expect, overflow, signIn, test } from './fixtures'
import { messages, mockInbox } from './inbox.fixtures'

// The Inbox tab and the offer under a chat answer, against a made-up /inbox API.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const list = (page) => page.getByRole('list', { name: 'Messages' })

async function open(page, who, address, options) {
  await signIn(page, who)
  const api = await mockInbox(page, options)
  await page.goto(`/#${address}`)
  return api
}

test('a patient sees the unread count, and opening a message marks it read', async ({ page }) => {
  const api = await open(page, 'MRN1001', 'home')
  await tabs(page).getByRole('button', { name: 'Inbox, 2 unread' }).click()
  await expect(page).toHaveURL(/#inbox$/)
  await expect(list(page).getByRole('listitem')).toHaveCount(3)

  const first = list(page).getByRole('button', { name: /^Unread About your potassium result/ })
  await expect(first).toContainText('Written by an AI model and approved by a person')
  await expect(first).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByText('above the range')).toBeHidden()
  await first.click()
  await expect(page.getByText('above the range')).toBeVisible()
  await expect(tabs(page).getByRole('button', { name: 'Inbox, 1 unread' })).toBeVisible()
  await expect(list(page).getByRole('button', { name: /^Unread/ })).toHaveCount(1)
  await expect(list(page).getByRole('listitem').nth(1)).toContainText('Standard wording')

  // Closing and opening again doesn't say it twice
  const again = list(page).getByRole('button', { name: /potassium/ })
  await again.click()
  await again.click()
  expect(api.sent).toEqual([{ method: 'POST', path: '/m3/read', body: null }])

  await list(page).getByRole('button', { name: /^Unread A new result/ }).click()
  await expect(tabs(page).getByRole('button', { name: 'Inbox', exact: true })).toBeVisible()
})

test('the count is asked for again after a while, and a new message shows up', async ({ page }) => {
  await page.clock.install()
  const api = await open(page, 'MRN1001', 'inbox', { items: messages().slice(2) })
  await expect(list(page).getByRole('listitem')).toHaveCount(1)
  api.items = messages()
  await page.clock.fastForward(31_000)
  await expect(tabs(page).getByRole('button', { name: 'Inbox, 2 unread' })).toBeVisible()
  await expect(list(page).getByRole('listitem')).toHaveCount(3)

  // Left alone for a long while, it stops asking
  await page.clock.fastForward('11:00')
  const before = api.asked.length
  await page.clock.runFor(120_000)
  expect(api.asked.length).toBe(before)
})

test('the admin reads the chosen patient’s inbox without marking anything', async ({ page }) => {
  const api = await open(page, 'admin', 'inbox/MRN1002')
  await expect(page.getByText('The messages Chidi Okafor has received')).toBeVisible()
  await expect(tabs(page).getByRole('button', { name: 'Inbox', exact: true })).toHaveAttribute('aria-current', 'page')
  await list(page).getByRole('button', { name: /potassium/ }).click()
  await expect(page.getByText('above the range')).toBeVisible()
  await expect(list(page).getByRole('button', { name: /^Unread/ })).toHaveCount(2)
  expect(api.asked).toContain('GET ?patient=MRN1002')
  expect(api.sent).toEqual([])

  await page.getByRole('button', { name: /^Patient:/ }).click()
  await page.getByRole('option', { name: /Mateo Rivera/ }).click()
  await expect(page).toHaveURL(/#inbox\/MRN1001$/)
  await expect(page.getByText('The messages Mateo Rivera has received')).toBeVisible()
})

test('an empty inbox says what will show up, and that nothing leaves the app', async ({ page }) => {
  await open(page, 'MRN1001', 'inbox', { items: [] })
  await expect(page.getByText('Notes about new lab results will show up here.')).toBeVisible()
  await expect(page.getByText('Nothing is ever sent outside this app')).toBeVisible()
})

test.describe('under a chat answer', () => {
  const offer = { to: 'clinic', reason: 'A missing result', offer: 'Ask the clinic to look for it', test: 'Hemoglobin' }
  const answer = (page) => page.getByTestId('answer')

  async function ask(page, who, options) {
    await page.route('**/triage', (route) => route.fulfill({
      json: { response: 'I don’t see that result.', conversation_id: 'C', trace_id: 'T', llm_mode: 'mock' },
    }))
    const api = await open(page, who, who === 'admin' ? 'chat/MRN1001' : 'chat', options)
    await page.getByLabel('Your Question').fill('My hemoglobin never arrived')
    await page.getByRole('button', { name: 'Submit' }).click()
    await expect(answer(page)).toBeVisible()
    return api
  }

  test('a patient can pass the question on', async ({ page }) => {
    const api = await ask(page, 'MRN1001', { route: offer })
    await page.getByRole('button', { name: offer.offer }).click()
    const done = page.getByText('Passed on. The clinic’s staff will see it in their queue.')
    await expect(done).toBeFocused()
    await expect(page.getByRole('button', { name: offer.offer })).toHaveCount(0)
    expect(api.sent).toEqual([
      { method: 'POST', path: '/route', body: { text: 'My hemoglobin never arrived' } },
      { method: 'POST', path: '/requests', body: { to: 'clinic', test: 'Hemoglobin' } },
    ])

    // It's remembered on the way to another tab and back
    await tabs(page).getByRole('button', { name: 'Home' }).click()
    await tabs(page).getByRole('button', { name: 'Chat' }).click()
    await expect(done).toBeVisible()
  })

  test('nothing shows when there is nothing to offer', async ({ page }) => {
    const api = await ask(page, 'MRN1001')
    await expect.poll(() => api.sent.length).toBe(1)
    await expect(page.getByRole('button', { name: offer.offer })).toHaveCount(0)
  })

  test('the admin’s questions are not sent', async ({ page }) => {
    const api = await ask(page, 'admin', { route: offer })
    await expect(page.getByRole('button', { name: offer.offer })).toHaveCount(0)
    expect(api.sent).toEqual([])
  })

  test('the answer does not wait for the offer', async ({ page }) => {
    await page.route('**/api/inbox/route', () => {}) // Never answered
    await ask(page, 'MRN1001')
    await expect(page.getByText(/^Total time:/)).toBeVisible()
    await page.getByLabel('Your Question').fill('Another one')
    await expect(page.getByRole('button', { name: 'Submit' })).toBeEnabled()
  })

  test.describe('when the server fails', () => {
    test.use({ expectedErrors: /status of 500/ })

    test('a failed check shows nothing', async ({ page }) => {
      const api = await ask(page, 'MRN1001', { route: offer, fail: { 'POST /route': 500 } })
      await expect.poll(() => api.sent.length).toBe(1)
      await expect(page.getByRole('button', { name: offer.offer })).toHaveCount(0)
      await expect(page.getByRole('alert')).toHaveCount(0)
    })

    test('a failed pass is said, and can be tried again', async ({ page }) => {
      await ask(page, 'MRN1001', { route: offer, fail: { 'POST /requests': 500 } })
      await page.getByRole('button', { name: offer.offer }).click()
      await expect(page.getByText('That didn’t go through.')).toBeVisible()
      await expect(page.getByRole('button', { name: offer.offer })).toBeEnabled()
    })
  })
})

test('the inbox fits a phone, for a patient and the admin', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  for (const who of ['MRN1001', 'admin']) {
    await open(page, who, who === 'admin' ? 'inbox/MRN1001' : 'inbox')
    await page.reload()
    await list(page).getByRole('button', { name: /potassium/ }).click()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
    // Every tab is in view, with none scrolled off the side
    expect(await tabs(page).evaluate((nav) => nav.scrollWidth - nav.clientWidth)).toBeLessThanOrEqual(0)
  }
})

test('what may be an emergency shows a notice, and is not offered to anyone', async ({ page }) => {
  await signIn(page, 'MRN1001')
  await page.goto('/#chat')
  await page.getByRole('textbox').first().fill('I have chest pain')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByRole('alert')).toContainText('call your local emergency number now')
  await expect(page.getByRole('button', { name: /Pass this on|Ask the clinic/ })).toHaveCount(0)
})

// The real server, with a script in place of a model: from the lab, through the queue, to the patient
test('with the real server, an unusual result waits for the admin and then reaches the patient', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents/queue')
  await page.getByLabel('What the lab sends').selectOption({ label: 'Potassium far above its range (Chidi Okafor)' })
  await page.getByRole('button', { name: 'Have the lab send it' }).click()
  await expect(page.getByText('Unusual result: Potassium')).toBeVisible()
  await expect(page.getByText('Urgent', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Send this to the patient' }).click()
  await expect(page.getByText('You sent the model’s words to the patient').or(page.getByText("You sent the model's words to the patient"))).toHaveCount(1)

  await page.goto('about:blank') // The queue would go on asking, as someone who may not
  await signIn(page, 'MRN1002')
  await page.goto('/#home')
  await page.getByRole('button', { name: /^Inbox/ }).click()
  await page.getByText('About your new lab results').click()
  await expect(page.getByText(/7\.4 mmol\/L/).first()).toBeVisible()
  await expect(page.getByText(/approved by a person/)).toBeVisible()
})

test('with the real server, a missing result asked about in the chat reaches the queue', async ({ page }) => {
  await signIn(page, 'MRN1003')
  await page.goto('/#chat')
  await page.getByRole('textbox').first().fill('My platelet count never arrived')
  await page.getByRole('button', { name: 'Submit' }).click()
  await page.getByRole('button', { name: 'Ask the clinic to look for this result' }).click()
  await expect(page.getByText('Passed on.')).toBeVisible()
  await page.goto('about:blank')
  await signIn(page)
  await page.goto('/#agents/queue')
  await expect(page.getByText('Look for a missing result: Platelets')).toBeVisible()
})
