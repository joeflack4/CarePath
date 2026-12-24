import { expect, overflow, signIn, test } from './fixtures'

const accessPage = (page) => page.getByRole('link', { name: 'See its access page' }).click()
const openChart = (page) => page.getByRole('link', { name: 'Open growth chart' }).click()
const allow = (page) => page.getByRole('button', { name: 'Allow', exact: true }).click()
const labs = (page) => page.getByRole('region', { name: 'Lab results', exact: true })

test.beforeEach(({ page }) => signIn(page, 'admin'))

test('the growth chart opens by itself, on Home and on Charts', async ({ page, context }) => {
  await signIn(page, 'MRN1001')
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
  await expect(page.getByRole('img', { name: /^Height by age, with \d+ measurements/ })).toBeVisible()
  await page.getByRole('button', { name: 'Charts' }).click()
  await expect(page.getByRole('img', { name: /^Height by age, with \d+ measurements/ })).toBeVisible()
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
  expect(cookies.map((c) => c.name).sort()).toEqual(['carepath_session', 'carepath_visitor'])
  for (const cookie of cookies) expect(cookie).toMatchObject({ httpOnly: true, sameSite: 'Lax' })
  expect(await page.evaluate(() => document.cookie + JSON.stringify({ ...localStorage, ...sessionStorage }))).toBe('{}')
})

test('the access page works, and denied, missing and expired access is explained', async ({ page }) => {
  const alert = page.getByRole('alert')
  await page.goto('/#charts/MRN1002')
  await accessPage(page)
  await expect(page.getByRole('heading', { name: "Let Growth chart read Chidi Okafor's record?" })).toBeVisible()
  await page.getByRole('button', { name: "Don't allow" }).click()
  await expect(page).toHaveURL(/#charts\/MRN1002/)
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

  await page.goto('/api/growth-chart/callback?state=wrong&code=wrong')
  await expect(alert).toContainText('That sign-in could not be matched')
})

test('lab trends mark abnormal and corrected results by more than colour', async ({ page }) => {
  await page.goto('/#home/MRN1001')
  await labs(page).getByRole('button', { name: /Potassium/ }).click()
  await expect(labs(page).getByRole('img', { name: /^Potassium over time/ })).toBeVisible()
  await expect(labs(page).getByText('6.9 before correction')).toBeVisible()
  const table = labs(page).getByRole('table', { name: 'Potassium results' })
  await expect(table.getByText('Corrected, was 6.9')).toBeVisible()
  await labs(page).getByRole('button', { name: /Leukocytes/ }).click()
  await expect(labs(page).getByRole('table', { name: 'Leukocytes results' }).getByText('High').first()).toBeVisible()

  // A result that is text, with its escapes resolved
  await page.goto('/#home/MRN1004')
  await labs(page).getByRole('button', { name: /Leukocytes/ }).click()
  await expect(labs(page).getByText('Hemolyzed \\ sample | recollect')).toBeVisible()
})

test('a new lab result arrives and the chat can answer about it', async ({ page }) => {
  await page.goto('/#home/MRN1003')
  await expect(page.getByRole('heading', { name: 'Linh Nguyen' })).toBeVisible()
  await page.getByRole('button', { name: 'Send a sample lab result' }).click()
  await expect(page.getByText(/^\d new lab results arrived\. Outside the reference range: /)).toBeVisible({ timeout: 15_000 })
  await labs(page).getByRole('button', { name: /New/ }).first().click()
  await labs(page).getByRole('button', { name: 'Ask about this' }).click()

  await expect(page.getByRole('heading', { name: 'Ask about Linh Nguyen' })).toBeVisible()
  await expect(page.getByLabel('Your Question')).toHaveValue(/^What does the latest .* result mean\?$/)
  await page.getByRole('button', { name: 'Submit' }).click()
  const answer = page.getByTestId('answer')
  await expect(answer).toContainText('Demo answer: fixed wording')
  await expect(answer).toContainText('reference range')
})

test('demo answers read correctly as Markdown', async ({ page }) => {
  const answer = page.getByTestId('answer')
  async function ask(question) {
    await page.getByLabel('Your Question').fill(question)
    await page.getByRole('button', { name: 'Submit' }).click()
    await expect(answer).toContainText('Demo answer')
  }
  // Choose the child by asking from their page
  await page.goto('/#home/MRN1001')
  await labs(page).getByRole('button', { name: /Leukocytes/ }).click()
  await labs(page).getByRole('button', { name: 'Ask about this' }).click()
  await ask('What does the latest Leukocytes result mean?')
  await expect(answer.locator('p').nth(1)).toContainText(/[\d.]+ thousand per µL, on/)
  await expect(answer.locator('p').nth(2)).toHaveText(/^Earlier results: /) // On a line of its own
  await expect(answer.locator('em, strong, code')).toHaveCount(0)

  await page.getByRole('button', { name: 'New chat' }).click()
  await ask('Can you explain the recent lab results and growth?')
  await expect(answer.getByRole('listitem').first()).toHaveText(/^[A-Z][\w ]+: [\d.]+/)
  await expect(answer.locator('p', { hasText: /^BMI was .* kg\/m²/ })).toBeVisible()
  await page.getByRole('button', { name: 'History', exact: true }).click()
  await expect(page.getByRole('complementary', { name: 'Chat history' }).getByRole('listitem').first()).toBeVisible()
})

test('the lab feed counts sample messages as they arrive', async ({ page }) => {
  await page.goto('/#labs/MRN1001?show=everyone')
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
  await page.goto('/#home/MRN1001')
  await expect(labs(page).getByRole('table')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: /^Patient:/ }).click()
  await page.getByRole('option', { name: /Alice Nguyen/ }).click()
  await expect(page.getByRole('heading', { name: 'Alice Nguyen' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: 'Labs' }).click()
  await page.getByRole('button', { name: /^Patient:/ }).click()
  await page.getByRole('option', { name: /Everyone/ }).click()
  await expect(page.getByRole('table', { name: 'Recent messages' }).getByRole('link').first()).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)

  await page.goto('/#charts/MRN1001')
  await accessPage(page)
  await expect(page.getByRole('button', { name: 'Allow', exact: true })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await allow(page)
  await expect(page.getByRole('img', { name: /^Height by age/ })).toBeInViewport()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

for (const [screen, width] of [['a desktop', 1280], ['a phone', 390]]) {
  test(`an adult is told the growth curves are for children, on ${screen}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/#home/P000123')
    const chart = page.getByRole('region', { name: 'Growth chart', exact: true })
    for (const where of ['Home', 'Charts']) {
      if (where === 'Charts') await page.getByRole('button', { name: 'Charts' }).click()
      await expect(chart.getByText('Growth curves are for ages 2 to 20')).toBeVisible()
      await expect(chart.getByRole('tab')).toHaveCount(0)
      await expect(chart.getByRole('img')).toHaveCount(0)
      await expect(chart.getByRole('button', { name: 'Ask about this' })).toHaveCount(0)
      await chart.getByText(/^Weight as a table/).click()
      await expect(chart.getByRole('table', { name: 'Weight measurements' })).toBeVisible()
      expect(await overflow(page)).toBeLessThanOrEqual(0)
    }
  })
}

const timeline = (page) => page.getByRole('region', { name: 'Timeline' })

for (const [device, width, height] of [['a desktop', 1280, 720], ['a phone', 390, 844]]) {
  test(`Home shows what is booked and which doctor was seen, on ${device}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await signIn(page, 'MRN1002')
    await page.goto('/#home')
    const booked = timeline(page).getByRole('list', { name: 'Upcoming' }).getByRole('listitem')
    await expect(booked).toHaveCount(2)
    await expect(booked.filter({ hasText: 'Eye exam' })).toContainText(/2:15 PM.*Dr\. Elena Marsh, CarePath Eye Clinic/s)
    await expect(timeline(page).getByText(/^Dr\. (Daniel Osei|Maya Lindqvist), CarePath Pediatrics$/).first()).toBeVisible()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  })
}

test('without an appointment, Home and the chat say that nothing is booked', async ({ page }) => {
  await signIn(page, 'MRN1005')
  await page.goto('/#home')
  await expect(timeline(page).getByText('Nothing is booked.')).toBeVisible()
  await page.goto('/#chat')
  await page.getByLabel('Your Question').fill('When is my next appointment?')
  await page.getByRole('button', { name: 'Submit' }).click()
  await expect(page.getByTestId('answer')).toContainText('Nothing is booked.')
})
