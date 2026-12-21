import { expect, overflow, test } from './fixtures.js'

test.beforeEach(({ page }) => page.goto('/#lab-feed'))

const figure = async (page, label) =>
  Number(await page.locator('dl > div').filter({ hasText: label }).locator('dd').textContent())

test('sample messages move the counters without a reload', async ({ page }) => {
  await expect(page.getByText('Messages received')).toBeVisible()
  const before = await figure(page, 'Messages received')
  const rejected = await figure(page, 'Rejected')
  expect(before).toBeGreaterThanOrEqual(57)

  await page.getByRole('button', { name: 'Send sample messages' }).click()
  await expect(page.getByText('Sent 5 messages')).toBeVisible()
  // Other tests may send messages too
  await expect.poll(() => figure(page, 'Messages received')).toBeGreaterThanOrEqual(before + 5)
  await expect.poll(() => figure(page, 'Rejected')).toBeGreaterThan(rejected)
  await expect(page.getByRole('table', { name: 'Recent messages' })).toContainText('Duplicate of message')
})

test('a trend marks abnormal and corrected results', async ({ page }) => {
  await page.getByLabel('Patient').selectOption({ label: await page.getByRole('option', { name: 'Rivera, Mateo' }).textContent() })
  await page.getByLabel('Test').selectOption('2823-3')
  await expect(page.getByRole('img', { name: 'Potassium over time' })).toBeVisible()
  const table = page.getByRole('table', { name: 'Potassium results' })
  await expect(table.getByRole('row', { name: /4\.1 mmol\/L 3\.5 to 5 Normal Corrected/ })).toBeVisible()

  await page.getByLabel('Patient').selectOption({ label: await page.getByRole('option', { name: 'Nguyen, Linh' }).textContent() })
  await expect(table.getByRole('row', { name: /5\.7 mmol\/L 3\.5 to 5 High Final/ })).toBeVisible()
})

test('nothing runs off a phone screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('img', { name: 'over time' })).toBeVisible()
  await expect(page.getByRole('table', { name: 'Recent messages' })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})
