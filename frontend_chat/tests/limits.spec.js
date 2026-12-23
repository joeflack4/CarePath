// The counter and the notice about the limit on questions. CI runs the app without the limit, so the API's answers
// about it are made up here; tests/test_limits.py covers the real ones.
import { expect, overflow, signIn, test } from './fixtures'

// The browser reports the refused and failed requests of these tests
test.use({ expectedErrors: /status of (429|500)/ })

const HOUR = 3600
const usage = (fields = {}) => ({
  limit: 20, used: 0, left: 20, warn_at: 10, resets_at: null, resets_in: null,
  state: 'ok', blocked_until: null, blocked_for: null, offense: 0, ...fields,
})
const counted = (used, resetsIn = 1860) => usage({ used, left: 20 - used, resets_in: resetsIn })
const blocked = (seconds) => usage({
  used: 20, left: 0, state: 'blocked', resets_in: seconds, blocked_for: seconds, offense: 1,
  blocked_until: new Date(Date.now() + seconds * 1000).toISOString(),
})
const paused = usage({ used: 20, left: 0, state: 'paused', offense: 5 })
const refusal = (now) => ({ status: 429, json: { detail: { error: 'You have to wait.', usage: now } } })
const answer = (now) => ({
  json: { response: 'A made-up answer.', conversation_id: 'CONV-STUB', trace_id: 'TRACE-STUB', llm_mode: 'mock', usage: now },
})

const notice = (page) => page.getByRole('region', { name: 'Question limit' })
const submit = (page) => page.getByRole('button', { name: 'Submit' })
const box = (page) => page.getByLabel('Your Question')

// The server takes only so many sign-ins a minute from one address, and the other tests use most of them
let session
async function asPatient(page) {
  if (session) return page.context().addCookies(session)
  await signIn(page, 'P000123')
  session = await page.context().cookies()
}

/** Opens the chat with `now` as where the account stands. Change `limits.now` to change what the server says */
async function open(page, now) {
  const limits = { now, asked: 0 }
  await page.route('**/limits/me', (route) => { limits.asked += 1; return route.fulfill({ json: { usage: limits.now } }) })
  await page.clock.install()
  await asPatient(page)
  await page.goto('/#chat')
  await expect.poll(() => limits.asked).toBeGreaterThan(0)
  return limits
}

async function send(page, question) {
  await box(page).fill(question)
  await submit(page).click()
}

test('nothing extra shows below 10 questions, and the counter comes with the 10th', async ({ page }) => {
  await open(page, counted(9))
  await expect(box(page)).toBeVisible()
  await expect(notice(page)).toBeHidden()

  await page.route('**/triage', (route) => route.fulfill(answer(counted(10, 125))))
  await send(page, 'What are my medications?')
  await expect(notice(page)).toContainText('10 of 20 questions used this hour')
  await expect(notice(page)).toContainText('Asking more blocks the chat')
  await expect(page.getByRole('status')).toHaveText('10 of 20 questions used this hour.')
  await box(page).fill('Another one')
  await expect(submit(page)).toBeEnabled()
})

test('the time counts down without asking, and the counter goes with the hour', async ({ page }) => {
  const limits = await open(page, counted(20, 125))
  await expect(notice(page)).toContainText('You have none left')
  await expect(notice(page)).toContainText(/starts again in 2 min [0-5] s/)
  const asked = limits.asked
  await page.clock.runFor(60_000)
  await expect(notice(page)).toContainText(/starts again in 1 min/)
  expect(limits.asked).toBe(asked)

  limits.now = usage()
  await page.clock.runFor(70_000)
  await expect(notice(page)).toBeHidden()
})

test('a refused question blocks asking, keeps what was typed and unblocks by itself', async ({ page }) => {
  const limits = await open(page, counted(20))
  await page.route('**/triage', (route) => { limits.now = blocked(HOUR); return route.fulfill(refusal(limits.now)) })
  await send(page, 'One question too many')

  await expect(notice(page)).toContainText('Chat blocked for now')
  await expect(notice(page)).toContainText(/ask again in (1 h 0|59) min.*, at .*\d:\d\d/)
  await expect(notice(page)).toContainText('call 911')
  await expect(page.getByRole('status')).toContainText('blocked for this account until')
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(submit(page)).toBeDisabled()
  await expect(submit(page)).toHaveAccessibleDescription(/Chat blocked/)
  await expect(box(page)).toHaveValue('One question too many')
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.getByRole('complementary', { name: 'Chat history' })).toBeVisible()

  limits.now = usage()
  const confirmed = page.waitForResponse('**/limits/me')
  await page.clock.fastForward(HOUR * 1000 + 1000)
  await (await confirmed).finished()
  await expect(submit(page)).toBeEnabled()
  await expect(box(page)).toHaveValue('One question too many')
  await expect(page.getByRole('status')).toHaveText('You can ask again.')
})

test('a block is still there after a reload, and fits a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, blocked(90))
  await expect(notice(page)).toContainText('Chat blocked for now')
  await page.reload()
  await expect(notice(page)).toContainText('Chat blocked for now')
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('a paused account is told an admin must review it, with no time', async ({ page }) => {
  await open(page, paused)
  await expect(notice(page)).toContainText('Chat paused')
  await expect(notice(page)).toContainText('An admin has to review it')
  await expect(notice(page)).toContainText('call 911')
  await expect(notice(page)).not.toContainText('ask again in')
  await box(page).fill('Still typing')
  await expect(submit(page)).toBeDisabled()
})

test('without an answer about the limit the chat works as before', async ({ page }) => {
  await page.route('**/limits/me', (route) => route.fulfill({ status: 500, json: {} }))
  await page.route('**/triage', (route) => route.fulfill(answer(null)))
  await asPatient(page)
  await page.goto('/#chat')
  await send(page, 'What are my medications?')
  await expect(page.getByTestId('answer')).toBeVisible()
  await expect(notice(page)).toBeHidden()
})

test('the limits per minute and per day are an ordinary error, not a block', async ({ page }) => {
  await open(page, usage())
  await page.route('**/triage', (route) => route.fulfill({ status: 429, json: { detail: 'Too many requests. Try again in a minute.' } }))
  await send(page, 'What are my medications?')
  await expect(page.getByRole('alert')).toContainText('Too many requests')
  await expect(notice(page)).toBeHidden()
  await expect(submit(page)).toBeEnabled()
})
