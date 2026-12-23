import { expect, overflow, signIn, test } from './fixtures'
import { mockLimits, stopped } from './limits.fixtures'

// The admin's Limits page, against a made-up API. The sign-in is the real app's.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const rows = (page) => page.getByRole('list', { name: 'Blocked and paused accounts' }).getByRole('listitem')
const dialog = (page) => page.getByRole('dialog')

// One sign-in for all of these: the server allows 120 a minute from one address, which every test shares
let admin
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await signIn(page)
  admin = await page.context().cookies()
  await page.close()
})

async function open(page, options, address = 'limits') {
  await page.context().addCookies(admin)
  const api = await mockLimits(page, options)
  await page.goto(`/#${address}`)
  return api
}

test('the admin sees who is stopped, why and until when, and the time counts down', async ({ page }) => {
  await page.clock.install()
  await open(page, undefined, 'home')
  await tabs(page).getByRole('button', { name: 'Limits' }).click()
  await expect(page).toHaveURL(/#limits$/)
  await expect(rows(page)).toHaveCount(3)
  await expect(rows(page).nth(0)).toContainText('Chidi Okafor')
  await expect(rows(page).nth(0)).toContainText('Paused')
  await expect(rows(page).nth(0)).toContainText('An admin unblocks it')
  await expect(rows(page).nth(1)).toContainText('Asked more than 20 questions in an hour.')
  await expect(rows(page).nth(1)).toContainText('4be07a')
  await expect(rows(page).nth(1)).toContainText(/(1 h 0 min 0|59 min \d+) s left/)
  await expect(rows(page).nth(2)).toContainText('The admin')
  await page.clock.runFor(60_000)
  await expect(rows(page).nth(1)).toContainText(/5[89] min \d+ s left/)
  await expect(page.getByText('blocked for 1 hour, then 2, 6 and 24 hours')).toBeVisible()
})

test('a block that ends leaves the list by itself', async ({ page }) => {
  await page.clock.install()
  const items = [{ ...stopped()[1], blocked_for: 30 }]
  const api = await open(page, { items })
  await expect(rows(page)).toHaveCount(1)
  api.items = []
  await page.clock.runFor(31_000)
  await expect(page.getByText('Nobody is blocked or paused.')).toBeVisible()
})

test('unblocking asks first, names the account, and updates the list', async ({ page }) => {
  const api = await open(page)
  const button = page.getByRole('button', { name: 'Unblock Mateo Rivera, visitor 4be07a' })
  await button.focus()
  await page.keyboard.press('Enter')
  await expect(dialog(page)).toContainText('Unblock Mateo Rivera?')
  await expect(dialog(page)).toContainText('Visitor 4be07a')
  await page.keyboard.press('Escape')
  await expect(dialog(page)).toBeHidden()
  await expect(button).toBeFocused()
  expect(api.unblocked).toEqual([])

  await page.keyboard.press('Enter')
  await dialog(page).getByRole('button', { name: 'Yes, unblock' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Unblocked Mateo Rivera' })).toBeVisible()
  await expect(rows(page)).toHaveCount(2)
  await expect(button).toHaveCount(0)
  expect(api.unblocked).toEqual(['blocked-1'])
})

for (const [status, words] of [
  [404, 'Mateo Rivera wasn’t blocked any more, so there was nothing to unblock.'],
  [500, 'Mateo Rivera could not be unblocked'],
]) {
  test.describe(`when unblocking answers ${status}`, () => {
    test.use({ expectedErrors: new RegExp(`status of ${status}`) })

    test('it says so in plain words', async ({ page }) => {
      const api = await open(page)
      api.unblockStatus = status
      await page.getByRole('button', { name: /^Unblock Mateo/ }).click()
      await dialog(page).getByRole('button', { name: 'Yes, unblock' }).click()
      await expect(page.getByRole('alert')).toContainText(words)
      await expect(dialog(page)).toBeHidden()
    })
  })
}

test('it says when nobody is blocked, and can be refreshed', async ({ page }) => {
  const api = await open(page, { items: [] })
  await expect(page.getByText('Nobody is blocked or paused.')).toBeVisible()
  api.items = stopped()
  await page.getByRole('button', { name: 'Refresh' }).click()
  await expect(rows(page)).toHaveCount(3)
})

test('it fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await open(page)
  await expect(rows(page)).toHaveCount(3)
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  // The seventh tab fits with the others
  expect(await tabs(page).evaluate((nav) => nav.scrollWidth - nav.clientWidth)).toBeLessThanOrEqual(0)
  await page.getByRole('button', { name: /^Unblock Chidi/ }).click()
  await expect(dialog(page).getByRole('button', { name: 'Yes, unblock' })).toBeInViewport()
})

test('a patient has no Limits tab, and the address sends them home', async ({ page }) => {
  await signIn(page, 'MRN1001')
  const api = await mockLimits(page)
  await page.goto('/#limits')
  await expect(page).toHaveURL(/#home$/)
  await expect(tabs(page).getByRole('button', { name: 'Limits' })).toHaveCount(0)
  expect(api.asked).toBe(0)
})
