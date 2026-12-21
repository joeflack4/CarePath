import { expect, test } from '@playwright/test'

// The Apps page and both apps, against a live app. Fails on any browser console error.
const errors = new WeakMap()

test.beforeEach(async ({ page }) => {
  const seen = []
  errors.set(page, seen)
  page.on('console', (message) => { if (message.type() === 'error') seen.push(message.text()) })
  page.on('pageerror', (error) => seen.push(String(error)))
})

test.afterEach(async ({ page }) => {
  expect(errors.get(page)).toEqual([])
})

// With letters spaced out, because fonts are wider on some devices
const overflow = (page) => page.evaluate(() => {
  document.body.style.letterSpacing = '0.08em'
  return document.documentElement.scrollWidth - window.innerWidth
})

test('a picked patient is launched into the growth chart, and back', async ({ page, context }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Apps' }).click()
  await page.getByRole('radio', { name: /Jordan Sample/ }).check()

  const visited = []
  page.on('request', (request) => { if (request.isNavigationRequest()) visited.push(new URL(request.url())) })
  await page.getByRole('link', { name: 'Launch for Jordan Sample' }).click()
  await expect(page.getByRole('heading', { name: 'Jordan Sample' })).toBeVisible()

  // A real SMART EHR launch: the app got iss and launch, then used PKCE and state
  expect(visited.map((url) => url.pathname)).toEqual([
    '/apps/growth-chart/launch', '/apps/growth-chart/mock/auth/authorize', '/apps/growth-chart/callback', '/apps/growth-chart/',
  ])
  expect(visited[0].searchParams.get('iss')).toContain('/apps/growth-chart/mock/fhir')
  expect(visited[0].searchParams.get('launch')).toBe('demo-boy')
  expect(visited[1].searchParams.get('code_challenge_method')).toBe('S256')
  expect(visited[2].searchParams.get('state')).toBe(visited[1].searchParams.get('state'))
  const [cookie] = await context.cookies(page.url())
  expect(cookie).toMatchObject({ name: 'growth_app_session', httpOnly: true, path: '/apps/growth-chart/' })

  for (const measure of ['Weight', 'BMI', 'Height']) {
    await page.getByRole('tab', { name: measure }).click()
    await expect(page.getByRole('heading', { name: `Data table: ${measure}` })).toBeVisible()
    await expect(page.getByText(new RegExp(`${measure} on .* percentile`))).toBeVisible()
  }

  await page.getByRole('link', { name: 'Back to CarePath' }).click()
  await expect(page.getByRole('link', { name: /^Launch for/ })).toBeVisible()
})

for (const [button, message] of [
  ['Test: user denies access', 'Access was denied'],
  ['Test: scope not granted', 'was not granted'],
]) {
  test(`growth chart: ${button}`, async ({ page }) => {
    await page.goto('/apps/growth-chart/')
    await page.getByRole('link', { name: button }).click()
    await expect(page.getByRole('alert')).toContainText(message)
  })
}

test('growth chart: an expired session, a wrong state and signing out', async ({ page }) => {
  await page.goto('/apps/growth-chart/')
  await page.getByRole('link', { name: 'Test: token expires' }).click()
  await page.waitForTimeout(1500)
  await page.goto('/apps/growth-chart/')
  await expect(page.getByRole('alert')).toContainText('Your session expired')

  await page.goto('/apps/growth-chart/launch?iss=mock&launch=demo-girl')
  await expect(page.getByRole('heading', { name: 'Avery Example' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('link', { name: /Demo: Avery/ })).toBeVisible()

  await page.goto('/apps/growth-chart/?error=state_mismatch&message=made-up')
  await expect(page.getByRole('alert')).toContainText('did not match this browser session')
  await expect(page.getByText('made-up')).toHaveCount(0)
})

test('sample messages move the lab feed without a reload', async ({ page }) => {
  await page.goto('/apps/lab-feed/')
  const total = page.locator('dl.cards div', { hasText: 'Messages' }).locator('dd')
  await expect(total).toHaveText(/\d+/)
  const button = page.getByRole('button', { name: 'Send sample messages' })
  await expect(async () => { // Someone else may have just sent some
    await button.click()
    await expect(page.getByRole('status')).toContainText('Sending 8', { timeout: 1000 })
  }).toPass({ timeout: 25_000 })
  const before = Number(await total.textContent())
  await expect(page.getByRole('status')).toContainText('Sent 8', { timeout: 10_000 })
  await expect.poll(async () => Number(await total.textContent())).toBeGreaterThan(before)
  await expect(page.getByRole('row', { name: /Duplicate of message/ }).first()).toBeVisible()
  await expect(page.getByRole('row', { name: /Rejected AE/ }).first()).toBeVisible()
})

test('a trend marks abnormal and corrected results by more than colour', async ({ page }) => {
  await page.goto('/apps/lab-feed/')
  await page.getByLabel('Patient').selectOption({ label: await page.locator('option', { hasText: 'MRN1001' }).textContent() })
  await page.getByLabel('Test').selectOption('2823-3')
  await expect(page.getByRole('cell', { name: 'Corrected' }).first()).toBeVisible()
  await expect(page.locator('.ring').first()).toBeVisible()
  await expect(page.locator('.ref-band')).toBeVisible()
  expect(await page.locator('.flag').count()).toBe(await page.locator('.dot.abnormal').count())
})

test('the apps fit a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#apps')
  await expect(page.getByRole('link', { name: /^Launch for/ })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('link', { name: /^Launch for/ }).click()
  await expect(page.getByRole('table')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.goto('/apps/lab-feed/')
  await expect(page.locator('.chart')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('the page says so when the apps are down', async ({ page }) => {
  await page.route('**/api/apps/status', (route) => route.fulfill({ json: { available: false } }))
  await page.goto('/#apps')
  await expect(page.getByRole('status')).toContainText('The rest of CarePath still works')
})
