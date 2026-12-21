import { expect, overflow, test } from './fixtures.js'

test.beforeEach(({ page }) => page.goto('/#growth-chart'))

test('a launch plots each measure, with a summary and a table', async ({ page }) => {
  await page.getByRole('link', { name: 'Avery' }).click()
  await expect(page.getByRole('heading', { name: 'Avery Example' })).toBeVisible()
  await expect(page).toHaveURL(/\/#growth-chart$/)
  await expect(page.getByText('59 records read, 3 skipped')).toBeVisible()

  for (const measure of ['Height', 'Weight', 'BMI']) {
    await page.getByRole('button', { name: measure }).click()
    await expect(page.getByRole('img', { name: `${measure} by age` })).toBeVisible()
    await expect(page.getByText(new RegExp(`^${measure} on .* percentile\\. This is within the range`))).toBeVisible()
    await expect(page.getByRole('table', { name: `${measure} measurements` }).getByRole('row').nth(10)).toBeVisible()
  }
  await page.getByText('Why records were skipped').click()
  await expect(page.getByText('1 × height out of range')).toBeVisible()

  // The browser holds no token, and scripts can't read the session cookie
  const cookies = await page.context().cookies()
  expect(cookies.map((cookie) => [cookie.name, cookie.httpOnly])).toEqual([['growth_chart_session', true]])

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('link', { name: 'Avery' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('link', { name: 'Avery' })).toBeVisible()
})

test('problems with signing in are explained', async ({ page }) => {
  await page.getByRole('link', { name: 'Access is denied' }).click()
  await expect(page.getByRole('alert')).toHaveText('Access was denied, so no data was loaded.')
  await page.getByRole('link', { name: 'A permission is missing' }).click()
  await expect(page.getByRole('alert')).toContainText('Permission to read measurements was not granted')
  await page.getByRole('link', { name: 'expires after 3 seconds' }).click()
  await expect(page.getByRole('heading', { name: 'Avery Example' })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('Your session expired', { timeout: 6000 })
  await expect(page.getByRole('heading', { name: 'Avery Example' })).toBeHidden()
})

test('works from the keyboard at phone width', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('link', { name: 'Jordan' }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Jordan Sample' })).toBeVisible()
  await page.getByRole('button', { name: 'Weight' }).press('Enter')
  await expect(page.getByRole('img', { name: 'Weight by age' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})
