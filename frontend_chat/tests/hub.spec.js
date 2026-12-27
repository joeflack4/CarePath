import { Buffer } from 'node:buffer'
import { expect, overflow, signIn, test } from './fixtures'
import { mockHub } from './hub.fixtures'

// The admin's Data hub, against a made-up API. The sign-in is the real app's.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const records = (page) => page.getByRole('table', { name: 'Records' })
const editor = (page) => page.getByRole('textbox', { name: /^The record’s text/ })

async function open(page, address = 'hub', options) {
  await signIn(page)
  const hub = await mockHub(page, options)
  await page.goto(`/#${address}`)
  return hub
}

test('the tab shows the way of a record, and what needs a person', async ({ page }) => {
  await open(page)
  await expect(tabs(page).getByRole('button', { name: 'Data hub' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByText('Don’t upload real patient data')).toBeVisible()
  const labs = page.getByRole('region', { name: 'The way of a record' }).getByRole('group', { name: 'Lab results' })
  await expect(labs.getByRole('listitem').first()).toContainText('1 sent in')
  await expect(labs).toContainText('1 rejected')
  await expect(page.getByRole('group', { name: 'Tested by dbt' })).toContainText('8 passed')
  await expect(records(page)).toContainText('XX-1 is not a lab test')
  await expect(records(page)).toContainText('Rejected')
})

test('a sample is sent, and the list then shows everything', async ({ page }) => {
  const hub = await open(page)
  await page.getByRole('group', { name: 'Claims (X12-style)' }).getByRole('button', { name: 'Send a good file' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Sent claims: 1 record.' })).toBeVisible()
  expect(hub.sent).toEqual([{ path: '/samples', body: { kind: 'claim', what: 'good' } }])
  await expect(page.getByRole('combobox', { name: 'Show' })).toHaveValue('')
  await expect(records(page)).toContainText('A claim record')
})

test('a file from the computer is recognised, one that is too big is not sent, and a sample downloads', async ({ page }) => {
  const hub = await open(page)
  const picker = page.getByLabel('File to send')
  await picker.setInputFiles({ name: 'big.csv', mimeType: 'text/csv', buffer: Buffer.alloc(200_001, 'a') })
  await expect(page.getByRole('status').filter({ hasText: 'big.csv is too big' })).toBeVisible()
  expect(hub.sent).toEqual([])
  await picker.setInputFiles({ name: 'mine.csv', mimeType: 'text/csv', buffer: Buffer.from('member_id,mrn\nM1,MRN1001\n') })
  await expect(page.getByRole('status').filter({ hasText: 'mine.csv was recognised as eligibility (CSV): 1 record received.' })).toBeVisible()
  expect(hub.sent[0].body).toEqual({ name: 'mine.csv', text: 'member_id,mrn\nM1,MRN1001\n' })

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download the good lab results sample' }).click()
  expect((await download).suggestedFilename()).toBe('lab-good.hl7')
})

test('a rejected record is fixed, replayed and followed until it is loaded', async ({ page }) => {
  const hub = await open(page)
  await records(page).getByRole('link', { name: 'Lab result LAB002 for MRN1003' }).click()
  await expect(page).toHaveURL(new RegExp(`#hub/record/${hub.BAD_ID}$`))
  await expect(page.getByText('XX-1 is not a lab test that this feed knows.')).toBeVisible()
  await expect(editor(page)).toHaveValue(hub.BAD.replaceAll('\r', '\n')) // One segment on each line
  await editor(page).fill(hub.BAD.replaceAll('\r', '\n').replace('XX-1', '718-7'))
  await page.getByRole('button', { name: 'Replay' }).click()

  await expect(page).not.toHaveURL(new RegExp(hub.BAD_ID))
  await expect(page.getByRole('status').filter({ hasText: 'Try 2: loaded.' })).toBeVisible({ timeout: 10_000 })
  expect(hub.sent[0].body.raw).toBe(hub.BAD.replace('XX-1', '718-7')) // With its own segment ends
  const changes = page.getByRole('list', { name: 'Old and new text, line by line' })
  await expect(changes).toContainText('− Before')
  await expect(changes).toContainText('OBX|1|NM|718-7')
  await expect(page.getByLabel('Observation as JSON')).toContainText('13.1')
  await page.getByRole('link', { name: 'Try 1' }).click()
  await expect(page.getByRole('link', { name: 'Open the newer try' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Replay' })).toHaveCount(0)
})

test.describe('when somebody else got there first', () => {
  test.use({ expectedErrors: /status of 409/ })

  test('a replay says so, and the page shows where the record stands', async ({ page }) => {
    const hub = await open(page, 'hub', { conflict: true })
    await records(page).getByRole('link').first().click()
    await page.getByRole('button', { name: 'Replay' }).click()
    await expect(page.getByRole('alert')).toContainText('isn’t waiting to be fixed any more')
    await expect(page.getByRole('status').filter({ hasText: 'decided not to fix' })).toBeVisible({ timeout: 10_000 })
    await expect(page).toHaveURL(new RegExp(hub.BAD_ID))
  })
})

test('the pipeline shows topics, messages, runs and tests in words', async ({ page }) => {
  await open(page, 'hub/pipeline')
  await expect(page.getByRole('table', { name: 'Kafka topics' })).toContainText('intake.claims')
  await expect(page.getByRole('list', { name: 'Messages in intake.hl7' })).toContainText('Partition 0, offset 1')
  await expect(page.getByRole('table', { name: 'Recent Airflow runs' })).toContainText('hl7_results')
  const checks = page.getByRole('region', { name: 'dbt tests' })
  await expect(checks).toContainText('! Warn')
  await expect(checks).toContainText('Every claim has a known patient.')
  await expect(checks).toContainText('1 row failed it')
  await expect(page.getByText('The messages are only yours.')).toBeVisible()
})

test('while the hub starts, the page says so', async ({ page }) => {
  await open(page, 'hub', { ready: { kafka: false, airflow: false }, empty: true })
  await expect(page.getByRole('status').filter({ hasText: 'Kafka and Airflow are starting, about a minute.' })).toBeVisible()
  await expect(page.getByText('Nothing needs a person.')).toBeVisible()
})

test('without a hub there is no tab, and its address leads home', async ({ page }) => {
  await open(page, 'hub', { available: false })
  await expect(tabs(page).getByRole('button', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(tabs(page).getByRole('button', { name: 'Data hub' })).toHaveCount(0)
})

test('a patient has no tab, and the page does not ask', async ({ page }) => {
  await signIn(page, 'MRN1001')
  const asked = []
  page.on('request', (request) => request.url().includes('/data-hub/') && asked.push(request.url()))
  await page.goto('/#hub')
  await expect(tabs(page).getByRole('button', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(tabs(page).getByRole('button', { name: 'Data hub' })).toHaveCount(0)
  expect(asked).toEqual([])
})

test('everything works with the keyboard', async ({ page }) => {
  const hub = await open(page)
  const button = page.getByRole('group', { name: 'Eligibility (CSV)' }).getByRole('button', { name: 'Send a good file' })
  await button.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('status').filter({ hasText: 'Sent eligibility' })).toBeVisible()
  await expect(button).toBeFocused()
  await records(page).getByRole('link', { name: 'Lab result LAB002 for MRN1003' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('region', { name: 'One record' })).toBeFocused()
  await editor(page).focus()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Replay' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).not.toHaveURL(new RegExp(hub.BAD_ID))
})

test('fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await open(page)
  await expect(records(page)).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await records(page).getByRole('link').first().click()
  await expect(editor(page)).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.goto('/#hub/pipeline')
  await expect(page.getByRole('list', { name: 'Messages in intake.hl7' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

/** Count the overview's calls, and how many were under way at once. Each takes `slow` milliseconds to answer */
async function watch(page, slow = 0) {
  const seen = { calls: 0, open: 0, most: 0 }
  await page.route('**/api/data-hub/overview', async (route) => {
    seen.calls += 1
    seen.most = Math.max(seen.most, ++seen.open)
    await new Promise((done) => setTimeout(done, slow))
    seen.open -= 1
    await route.fallback()
  })
  return seen
}

/** As the browser does when the tab goes out of sight, or comes back */
const hide = (page, hidden) => page.evaluate((value) => {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => value })
  document.dispatchEvent(new Event('visibilitychange'))
}, hidden)

test('a slow answer is waited for before the page asks again', async ({ page }) => {
  await signIn(page)
  await mockHub(page)
  const seen = await watch(page, 1500)
  await page.clock.install()
  await page.goto('/#hub')
  await expect.poll(() => seen.calls).toBe(1)
  await page.clock.runFor(60_000) // The page's time only. The answer is still on its way
  expect(seen.calls).toBe(1)
  await expect(page.getByRole('region', { name: 'The way of a record' })).toBeVisible()
  expect(seen.most).toBe(1)
})

test('the page asks less often when nothing moves, not while hidden, and pauses when nobody is there', async ({ page }) => {
  await signIn(page)
  await mockHub(page)
  const seen = await watch(page)
  await page.clock.install()
  await page.goto('/#hub')
  await expect(records(page)).toBeVisible()
  const first = seen.calls
  await page.clock.runFor(8000)
  expect(seen.calls).toBe(first) // Nothing is on its way: 10 seconds, not 4
  await page.clock.runFor(3000)
  await expect.poll(() => seen.calls).toBe(first + 1)

  await hide(page, true)
  await page.clock.runFor(60_000)
  expect(seen.calls).toBe(first + 1)
  await hide(page, false)
  await expect.poll(() => seen.calls).toBe(first + 2)

  await page.waitForLoadState('networkidle') // The page has that answer before its time jumps, or it takes the jump for a slow one
  await page.clock.fastForward('11:00')
  const resume = page.getByRole('button', { name: 'Resume' })
  await expect(resume).toBeVisible()
  const paused = seen.calls
  await page.clock.runFor(60_000)
  expect(seen.calls).toBe(paused)
  await resume.click()
  await expect.poll(() => seen.calls).toBe(paused + 1)
  await expect(resume).toHaveCount(0)
})
