import { expect, overflow, signIn, test } from './fixtures'

// The chart opens by itself. Close it to get the link that asks for permission
const closeChart = (page) => page.getByRole('button', { name: 'Sign out of the chart' }).click()
const openChart = (page) => page.getByRole('link', { name: 'Open growth chart' }).click()
const allow = (page) => page.getByRole('button', { name: 'Allow', exact: true }).click()
const labs = (page) => page.getByRole('region', { name: 'Lab results', exact: true })

test('the growth chart opens by itself, closes, and opens again with permission', async ({ page, context }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
  await expect(page.getByText('Demo with synthetic data')).toBeVisible()
  await expect(page.getByRole('img', { name: /^Height by age/ })).toBeVisible()
  await closeChart(page)
  await openChart(page)
  await expect(page.getByRole('heading', { name: "Let Growth chart read Mateo Rivera's record?" })).toBeVisible()
  await allow(page)

  await expect(page).toHaveURL(/#charts\/MRN1001\?growth=connected/)
  const chart = page.getByRole('img', { name: /^Height by age, with \d+ measurements/ })
  await expect(chart).toBeVisible()
  await expect(page.getByText(/^Height on .* percentile\. This is within the range/)).toBeVisible()

  // The three measures, by keyboard
  await page.getByRole('tab', { name: 'Height' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('img', { name: /^Weight by age/ })).toBeVisible()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('img', { name: /^BMI by age/ })).toBeVisible()
  await page.getByText(/^BMI as a table/).click()
  await expect(page.getByRole('table', { name: 'BMI measurements' }).getByRole('cell', { name: 'percentile' }).first()).toBeVisible()
  await page.getByText(/^3 of \d+ records skipped/).click()
  await expect(page.getByText('1 Height is not plausible')).toBeVisible()

  // The browser holds a session key that scripts can't read, and no token
  const cookies = await context.cookies()
  expect(cookies).toHaveLength(1)
  expect(cookies[0]).toMatchObject({ name: 'carepath_session', httpOnly: true, sameSite: 'Lax' })
  expect(await page.evaluate(() => document.cookie + JSON.stringify({ ...localStorage, ...sessionStorage }))).toBe('{}')

  await closeChart(page)
  await expect(page.getByRole('link', { name: 'Open growth chart' })).toBeVisible()
})

test('denied, missing scope, expired and mismatched sign-ins are explained', async ({ page }) => {
  const alert = page.getByRole('alert')
  await page.goto('/#patient/MRN1002')
  await closeChart(page)
  await openChart(page)
  await page.getByRole('button', { name: "Don't allow" }).click()
  await expect(alert).toContainText('Access was not allowed')

  await openChart(page)
  await page.getByLabel(/Measurements and results/).uncheck()
  await allow(page)
  await expect(alert).toContainText('Not enough access')

  await openChart(page)
  await page.getByLabel(/End access after 5 seconds/).check()
  await allow(page)
  await expect(page.getByRole('img', { name: /^Height by age/ })).toBeVisible()
  await expect(alert).toContainText('The growth chart session expired', { timeout: 10_000 })

  // An answer that belongs to no sign-in is ignored
  await page.goto('/api/growth-chart/callback?state=wrong&code=wrong')
  await expect(page).toHaveURL(/growth=state_mismatch/)
})

test('lab trends mark abnormal and corrected results by more than colour', async ({ page }) => {
  await page.goto('/#patient/MRN1001')
  await labs(page).getByRole('button', { name: /Potassium/ }).click()
  await expect(labs(page).getByRole('img', { name: /^Potassium over time/ })).toBeVisible()
  await expect(labs(page).getByText('6.9 before correction')).toBeVisible()
  const table = labs(page).getByRole('table', { name: 'Potassium results' })
  await expect(table.getByText('Corrected, was 6.9')).toBeVisible()
  await expect(table.getByText('High').first()).toBeVisible()

  // A result that is text, with its escapes resolved
  await page.goto('/#patient/MRN1004')
  await labs(page).getByRole('button', { name: /Leukocytes/ }).click()
  await expect(labs(page).getByText('Hemolyzed \\ sample | recollect')).toBeVisible()
})

test('a new lab result arrives and the chat can answer about it', async ({ page }) => {
  await page.goto('/#patient/MRN1003')
  await expect(page.getByRole('heading', { name: 'Linh Nguyen' })).toBeVisible()
  await page.getByRole('button', { name: 'Send a sample lab result' }).click()
  await expect(page.getByText(/^\d new lab results arrived\. Outside the reference range: /)).toBeVisible({ timeout: 15_000 })
  await labs(page).getByRole('button', { name: /New/ }).first().click()
  await labs(page).getByRole('button', { name: 'Ask about this' }).click()

  await expect(page.getByLabel('Patient MRN')).toHaveValue('MRN1003')
  await expect(page.getByLabel('Your Question')).toHaveValue(/^What does the latest .* result mean\?$/)
  await page.getByRole('button', { name: 'Submit' }).click()
  const answer = page.getByTestId('answer')
  await expect(answer).toContainText('Demo answer: fixed wording')
  await expect(answer).toContainText('reference range')
  await page.getByRole('link', { name: 'Back to the patient record' }).click()
  await expect(page.getByRole('heading', { name: 'Linh Nguyen' })).toBeVisible()
})

test('demo answers read correctly as Markdown', async ({ page }) => {
  const answer = page.getByTestId('answer')
  async function ask(question) {
    await page.goto('/#chat')
    await page.getByLabel('Patient MRN').fill('MRN1001')
    await page.getByLabel('Your Question').fill(question)
    await page.getByRole('button', { name: 'Submit' }).click()
    await expect(answer).toContainText('Demo answer')
  }
  await ask('What does the latest Leukocytes result mean?')
  await expect(answer.locator('p').nth(1)).toContainText(/[\d.]+ thousand per µL, on/)
  await expect(answer.locator('p').nth(2)).toHaveText(/^Earlier results: /) // On a line of its own
  await expect(answer.locator('em, strong, code')).toHaveCount(0)

  await page.getByRole('button', { name: 'New Chat' }).click()
  await ask('Can you explain the recent lab results and growth?')
  await expect(answer.getByRole('listitem').first()).toHaveText(/^[A-Z][\w ]+: [\d.]+/)
  await expect(answer.locator('p', { hasText: /^BMI was .* kg\/m²/ })).toBeVisible()
  await page.getByRole('button', { name: 'Chat History' }).click()
  await expect(page.getByRole('table')).toBeVisible()
})

test('the lab feed counts sample messages as they arrive', async ({ page }) => {
  await page.goto('/#feed')
  const total = (label) => page.locator('dl > div', { has: page.getByText(label, { exact: true }) }).locator('dd').first()
  await expect(total('Messages')).toHaveText(/\d+/)
  const before = Number(await total('Messages').textContent())
  const rejected = Number(await total('Rejected').textContent())
  await page.getByRole('button', { name: 'Send sample messages' }).click()
  await expect(page.getByText('Sent 5 messages. 4 accepted (AA), 1 rejected (AE).')).toBeVisible({ timeout: 20_000 })
  // Another test may be sending too, so at least
  await expect.poll(async () => Number(await total('Messages').textContent())).toBeGreaterThanOrEqual(before + 5)
  expect(Number(await total('Rejected').textContent())).toBeGreaterThan(rejected)
  await expect(page.getByText('OBX-1: value "pending" is not numeric').first()).toBeVisible()
})

test('nothing runs off a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#patient/MRN1001')
  await expect(labs(page).getByRole('table')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await closeChart(page)
  await openChart(page)
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await allow(page)
  await expect(page.getByRole('img', { name: /^Height by age/ })).toBeInViewport()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('combobox', { name: 'Patient' }).selectOption('P000123')
  await expect(page.getByRole('heading', { name: 'Alice Nguyen' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Lab Feed' }).click()
  await expect(page.getByRole('table', { name: 'Recent messages' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('a patient gets their own record and nobody else\'s', async ({ page }) => {
  await signIn(page, 'MRN1002')
  const status = async (path) => (await page.request.get(`/api${path}`)).status()
  expect(await status('/patient-record/patients/MRN1002')).toBe(200)
  expect(await status('/growth-chart/data?patient=MRN1002')).toBe(200)
  expect(await status('/patient-record/patients/MRN1001')).toBe(403)
  expect(await status('/growth-chart/data?patient=MRN1001')).toBe(403)
  expect(await status('/patient-record/patients')).toBe(403)
  await page.request.post('/api/auth/logout')
  expect(await status('/patient-record/patients/MRN1002')).toBe(401)
})
