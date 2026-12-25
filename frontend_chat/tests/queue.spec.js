import { mockAgents } from './agents.fixtures'
import { expect, overflow, signIn, test } from './fixtures'
import { mockQueue, queueItems } from './queue.fixtures'

// The admin's queue, against a made-up API. The sign-in is the real app's.
const sections = (page) => page.getByRole('navigation', { name: 'Agent pages' })
const items = (page) => page.getByRole('list', { name: 'Open' }).locator('> li')
const itemCalled = (page, title) => page.getByRole('listitem', { name: title })

async function open(page, address = 'agents/queue', options) {
  await signIn(page)
  await mockAgents(page)
  const api = await mockQueue(page, options)
  await page.goto(`/#${address}`)
  return api
}

test('the section link counts what is open, after Results', async ({ page }) => {
  await open(page, 'agents')
  await expect(sections(page).getByRole('link')).toHaveText([/^Results/, /^Queue/, 'Try it', 'Controls', 'Experiments'])
  await sections(page).getByRole('link', { name: 'Queue, 3 open' }).click()
  await expect(page).toHaveURL(/#agents\/queue$/)
  await expect(page.getByText('This queue is only yours')).toBeVisible()
  await expect(items(page)).toHaveCount(3)
  await expect(items(page).nth(0)).toContainText('Urgent')
  await expect(items(page).nth(0)).toContainText('New results')
  await expect(items(page).nth(1)).toContainText('Approval needed')
  await expect(items(page).nth(2)).toContainText('Patient request')
  await expect(items(page).nth(2)).toContainText('Mateo Rivera, Dec 21')

  await expect(page.getByRole('list', { name: 'Closed items' })).toBeHidden()
  await page.getByText('Closed (1)').click()
  await expect(page.getByRole('list', { name: 'Closed items' })).toContainText('Marked as done')
  await expect(page.getByRole('list', { name: 'Closed items' }).getByRole('link', { name: /^Open the case/ })).toHaveAttribute('href', '#agents/case/case-old')
})

test('an unusual result shows its values, the draft and its checks, and the draft can be sent', async ({ page }) => {
  const api = await open(page)
  const item = itemCalled(page, 'Potassium is above its range')
  const results = item.getByRole('list', { name: 'Results' }).getByRole('listitem')
  await expect(results.nth(0)).toContainText('Potassium: 6.9 mmol/L')
  await expect(results.nth(0)).toContainText('Range 3.5 to 5')
  await expect(results.nth(0)).toContainText('Above its range')
  await expect(results.nth(0)).toContainText('Before, newest first: 4.4, 4.1')
  await expect(results.nth(1)).toContainText('Not flagged')
  await expect(item).toContainText('Your potassium was 6.9 mmol/L')
  await expect(item).toContainText('Every number is in the record')
  await expect(item).toContainText('A new lab result is in your record.')
  await item.getByRole('button', { name: 'Send this to the patient' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Sent the draft to Mateo Rivera’s inbox.' })).toBeFocused()
  await expect(items(page)).toHaveCount(2)
  await expect(sections(page).getByRole('link', { name: 'Queue, 2 open' })).toBeVisible()
  expect(api.sent).toEqual([{ path: '/queue/q1/close', body: { how: 'send_draft' } }])
})

test('it shows how you decide, and says when that was too quick to read', async ({ page }) => {
  const decisions = { count: 9, refused: 2, too_quick: 3, quick_seconds: 5, median_seconds: 7.2 }
  await open(page, 'agents/queue', { decisions })
  const panel = page.getByRole('region', { name: 'How you decide' })
  await expect(panel).toContainText('Decided9')
  await expect(panel).toContainText('3 approvals were given too quickly')
  expect(await overflow(page)).toBe(0)
})

test('your own words are checked before they can be sent', async ({ page }) => {
  const api = await open(page)
  const item = itemCalled(page, 'Potassium is above its range')
  await item.getByRole('button', { name: 'Change the words' }).click()
  const words = item.getByRole('textbox', { name: 'Your words for the patient' })
  await expect(words).toHaveValue(/^Your potassium was 6.9/)
  await words.fill('Don’t worry about it.')
  await item.getByRole('button', { name: 'Check your words' }).click()
  await expect(item.getByText('1 check failed, so this can’t be sent yet')).toBeVisible()
  await expect(item.getByRole('button', { name: 'Send your words' })).toHaveCount(0)
  await words.fill('Your potassium was 6.9. Your care team can explain it.')
  await item.getByRole('button', { name: 'Check your words' }).click()
  await item.getByRole('button', { name: 'Send your words' }).click()
  await expect(page.getByText('Sent your words to Mateo Rivera’s inbox.')).toBeVisible()
  expect(api.sent.at(-1)).toEqual({ path: '/queue/q1/close', body: { how: 'send_own' } })
})

test('the agent can look for a result that a patient misses', async ({ page }) => {
  const api = await open(page, 'agents/queue', { found: 'case-new' })
  await expect(page.getByRole('button', { name: 'Have the agent look for it' })).toHaveCount(1)
  await page.getByRole('button', { name: 'Have the agent look for it' }).click()
  await expect(page).toHaveURL(/#agents\/case\/case-new$/)
  expect(api.sent).toEqual([{ path: '/queue/q3/look', body: {} }])
})

test('without a message that fits, the request stays and the page says why', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: 'Have the agent look for it' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'the lab may never have sent it' })).toBeFocused()
  await expect(items(page)).toHaveCount(3)
})

for (const [button, how, words] of [
  ['Send the standard wording', 'send_standard', 'Sent the standard wording to Mateo Rivera’s inbox.'],
  ['Close without sending', 'dont_send', 'Closed. Nothing was sent.'],
]) {
  test(`a result can be closed with “${button}”`, async ({ page }) => {
    const api = await open(page)
    await page.getByRole('button', { name: button }).click()
    await expect(page.getByText(words)).toBeVisible()
    expect(api.sent).toEqual([{ path: '/queue/q1/close', body: { how } }])
  })
}

test('with no draft that passed, only the standard wording can be sent', async ({ page }) => {
  const [first] = queueItems()
  await open(page, 'agents/queue', { items: [{ ...first, review: { ...first.review, draft: null } }] })
  await expect(page.getByText('Nothing the model wrote passed the checks')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send this to the patient' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Send the standard wording' })).toBeVisible()
})

test('a request is marked as done, and an approval is decided in its case', async ({ page }) => {
  const api = await open(page)
  const approval = itemCalled(page, 'A code match waits for approval')
  await expect(approval.getByRole('button')).toHaveCount(0)
  await itemCalled(page, 'Asked the clinic to look for Hemoglobin').getByRole('button', { name: 'Mark as done' }).click()
  await expect(items(page)).toHaveCount(2)
  expect(api.sent).toEqual([{ path: '/queue/q3/close', body: { how: 'done' } }])
  await approval.getByRole('link', { name: 'Open the case' }).click()
  await expect(page).toHaveURL(/#agents\/case\/case-new$/)
})

test('having the lab send results says where they went', async ({ page }) => {
  const api = await open(page)
  const send = page.getByRole('button', { name: 'Have the lab send it' })
  await send.click()
  await expect(page.getByText('Routine, so the standard wording went to Chidi Okafor’s inbox at once.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'See the inbox' })).toHaveAttribute('href', '#inbox/MRN1002')
  await page.getByLabel('What the lab sends').selectOption('high')
  await send.click()
  await expect(page.getByText('Unusual, so it waits in the list below. Nothing has been sent to Mateo Rivera yet.')).toBeVisible()
  await expect(items(page)).toHaveCount(4)
  expect(api.sent.map((s) => s.body)).toEqual([{ scenario: 'routine' }, { scenario: 'high' }])
})

test('an empty queue says so, with no count on the link', async ({ page }) => {
  await open(page, 'agents/queue', { items: [] })
  await expect(page.getByText('Nothing is waiting.')).toBeVisible()
  await expect(sections(page).getByRole('link', { name: 'Queue', exact: true })).toBeVisible()
})

test.describe('when the server says no', () => {
  test.use({ expectedErrors: /status of (409|429)/ })

  test('an item closed already is explained', async ({ page }) => {
    await open(page, 'agents/queue', { fail: { 'POST /queue/q3/close': 409 } })
    await page.getByRole('button', { name: 'Mark as done' }).click()
    await expect(page.getByRole('alert')).toContainText('That one was closed already.')
  })

  test('a limit on the lab is explained', async ({ page }) => {
    await open(page, 'agents/queue', { fail: { 'POST /reviews': 429 } })
    await page.getByRole('button', { name: 'Have the lab send it' }).click()
    await expect(page.getByRole('alert')).toContainText('The limit has been reached')
  })
})

test('the queue fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await open(page)
  await expect(items(page)).toHaveCount(3)
  await page.getByText('Closed (1)').click()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('a second opinion shows with a result, and Jev can hold back a routine one', async ({ page }) => {
  await open(page)
  const item = itemCalled(page, 'Potassium is above its range')
  await expect(item).toContainText('% that a nurse should see these results first')
  await expect(item).toContainText('The fixed rules had asked for a person already.')
  await page.getByLabel('What the lab sends').selectOption('routine')
  await page.getByRole('button', { name: 'Have the lab send it' }).click()
  const tried = page.getByRole('region', { name: 'Try it' })
  await expect(tried).toContainText('the standard wording went to Chidi Okafor’s inbox at once')
  await expect(tried).toContainText('So the patient heard at once.')
  await page.getByLabel('What the lab sends').selectOption('falling')
  await page.getByRole('button', { name: 'Have the lab send it' }).click()
  await expect(tried).toContainText('The fixed rules call it routine, but Jev asks for a person, so it waits in the list below.')
})

const checked = {
  id: 'q7', kind: 'check', urgency: 'soon', title: 'A code match looks wrong: UGLU read as Glucose', reason: 'Checked 7 days after it was approved. Glucose 14 mg/dL is far outside the usual range.',
  mrn: 'MRN1004', patient_name: 'Harper Nguyen', created_at: '2026-12-21T09:00:00Z', state: 'open', resolution: null, case_id: 'case-old', review: null,
}
const match = {
  local_code: 'UGLU', standard_code: '2345-7', test: 'Glucose', message_id: 'LAB1', reason: 'The name is the same.', approved_by: 'You', at: '2026-12-14T09:00:00Z',
  evidence: [{ check: 'The unit fits', ok: true, detail: 'The lab uses mg/dL' }], undone: null,
  results: [{ id: 'r1', test: 'Glucose [Mass/volume] in Serum or Plasma', value: '14 mg/dL', taken_at: '2026-12-14T08:00:00Z', message_id: 'LAB1', goes_back_to: null }],
}

test('a match that looks wrong shows its results, and can be undone from the queue', async ({ page }) => {
  await open(page, 'agents/queue', { items: [{ ...checked, match }] })
  await page.route('**/agents/cases/case-old/undo-match', (route) => route.fulfill({ json: {} }))
  const item = itemCalled(page, 'A code match looks wrong').first()
  await expect(item).toContainText('Match checked again')
  await expect(item).toContainText('UGLU stands for Glucose (2345-7)')
  await expect(item.getByRole('table', { name: 'Results read with UGLU' })).toContainText('14 mg/dL')
  await expect(item.getByRole('button', { name: 'Mark as done' })).toBeVisible()
  expect(await overflow(page)).toBe(0)
  await item.getByRole('button', { name: 'Undo this match' }).click()
  const asked = page.waitForRequest('**/agents/cases/case-old/undo-match')
  await item.getByRole('button', { name: 'Yes, undo it' }).click()
  expect((await asked).postDataJSON()).toEqual({ local_code: 'UGLU' })
  await expect(page.getByRole('status').filter({ hasText: 'Undid the match' })).toBeFocused()
})

test('a match with no result left says so, also after it is undone', async ({ page }) => {
  await open(page, 'agents/queue', { items: [{ ...checked, match: { ...match, results: [] } }] })
  await page.route('**/agents/cases/case-old/undo-match', (route) => route.fulfill({ json: {} }))
  await expect(page.getByText('No result in the record comes from this match.')).toBeVisible()
  await page.getByRole('button', { name: 'Undo this match' }).click()
  await expect(page.getByText('There are no results to take back')).toBeVisible()
  await page.getByRole('button', { name: 'Yes, undo it' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'There were no results to take back' })).toBeFocused()
})
