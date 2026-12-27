import { expect, overflow, signIn, test } from './fixtures'
import { mockHelp } from './help.fixtures'

// The help assistant, against a made-up API and made-up scripts. The sign-in is the real app's.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const tab = (page, name) => tabs(page).getByRole('button', { name, exact: true })
const robot = (page) => page.getByRole('button', { name: 'Open the help assistant' })
const settings = (page) => page.getByRole('button', { name: 'Settings' })
const toggle = (page) => page.getByRole('switch', { name: 'Help assistant: show the robot at the bottom right' })

async function open(page, { who = 'MRN1001', address = 'home', ...options } = {}) {
  await mockHelp(page, options)
  await signIn(page, who)
  await page.goto(`/#${address}`)
  await expect(tab(page, 'Home')).toBeVisible()
}

// The page is left first. Otherwise a request of the last account can still be under way, and its 401 fails the test
async function comeBackAs(page, who) {
  await page.goto('about:blank')
  await signIn(page, who)
  await page.goto('/#home')
}

test('the robot is there at first, stays off once switched off, and comes back', async ({ page }) => {
  await open(page)
  await expect(robot(page)).toBeVisible()
  await settings(page).click()
  await expect(toggle(page)).toBeChecked()
  await toggle(page).click({ force: true }) // The box itself is drawn as a switch over it
  await expect(robot(page)).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(toggle(page)).toHaveCount(0)
  await expect(settings(page)).toBeFocused()

  await page.reload()
  await expect(tab(page, 'Help')).toBeVisible() // The page stays
  await expect(robot(page)).toHaveCount(0)
  await settings(page).click()
  await expect(toggle(page)).not.toBeChecked()
  await page.keyboard.press('Tab')
  await page.keyboard.press('Space')
  await expect(robot(page)).toBeVisible()
  await page.reload()
  await expect(robot(page)).toBeVisible()
})

test('hiding it from the robot says where to switch it on again, for that account only', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: 'Hide the assistant' }).click()
  await expect(robot(page)).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'Turn it on again under Settings' })).toBeVisible()
  await page.getByRole('button', { name: 'OK', exact: true }).click()
  await expect(page.getByText('The help assistant is off.')).toHaveCount(0)

  await comeBackAs(page, 'admin')
  await expect(robot(page)).toBeVisible()
  await comeBackAs(page, 'MRN1001')
  await expect(settings(page)).toBeVisible()
  await expect(robot(page)).toHaveCount(0)
})

test('the robot’s chat is thrown away at sign-out and when another account signs in', async ({ page }) => {
  await open(page)
  await expect(robot(page)).toBeVisible()
  const kept = () => page.evaluate(() => sessionStorage.getItem('multipaas-help:/api/help'))
  const keep = () => page.evaluate(() => sessionStorage.setItem('multipaas-help:/api/help', 'a chat'))
  await keep()
  await page.reload()
  await expect(robot(page)).toBeVisible()
  expect(await kept()).toBe('a chat') // The same account, after a reload

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('button', { name: 'Sign in as admin' })).toBeVisible()
  expect(await kept()).toBe(null)

  // Another account, without signing out here first, and with its robot switched off
  await comeBackAs(page, 'MRN1001')
  await expect(robot(page)).toBeVisible()
  await keep()
  await page.evaluate(() => localStorage.setItem('carepath_help_robot:admin:', 'off'))
  await comeBackAs(page, 'admin')
  await expect(settings(page)).toBeVisible()
  expect(await kept()).toBe(null)
})

test('the Help page shows the guide, at the address that names a part of it', async ({ page }) => {
  await open(page)
  await tab(page, 'Help').click()
  await expect(page).toHaveURL(/#help$/)
  await expect(page.getByRole('heading', { name: 'Help', level: 2 })).toBeVisible()
  await expect(page.getByText('Guide: contents')).toBeVisible()
  await page.evaluate(() => { window.location.hash = '#help/chat/ask-a-question' })
  await expect(page.getByText('Guide: chat ask-a-question')).toBeVisible()
  await page.reload()
  await expect(page.getByText('Guide: chat ask-a-question')).toBeVisible()
  await tab(page, 'Help').click()
  await expect(page.getByText('Guide: contents')).toBeVisible()
})

test('only the admin has the Help desk', async ({ page }) => {
  await open(page, { address: 'helpdesk' })
  await expect(tab(page, 'Help desk')).toHaveCount(0)
  await expect(page).toHaveURL(/#home$/)

  await comeBackAs(page, 'admin')
  await expect(tab(page, 'Help desk')).toBeVisible()
  await page.goto('/#helpdesk')
  await expect(tab(page, 'Help desk')).toHaveAttribute('aria-current', 'page')
  await expect(page.getByText('Desk of admin')).toBeVisible()
})

test('without the help assistant there is no robot, switch or page', async ({ page }) => {
  await open(page, { who: 'admin', address: 'help/chat', enabled: false })
  await expect(page).toHaveURL(/#home\/MRN1001$/)
  await expect(tab(page, 'Help')).toHaveCount(0)
  await expect(tab(page, 'Help desk')).toHaveCount(0)
  await expect(settings(page)).toHaveCount(0)
  await expect(robot(page)).toHaveCount(0)
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 780 }, hasTouch: true })

  test('the settings fit, and the robot leaves the last thing on the page free', async ({ page }) => {
    await open(page, { who: 'admin', address: 'chat' })
    await settings(page).click()
    const panel = await page.getByRole('group', { name: 'Settings' }).boundingBox()
    expect(panel.x).toBeGreaterThanOrEqual(0)
    expect(panel.x + panel.width).toBeLessThanOrEqual(390)
    await page.keyboard.press('Escape')
    expect(await overflow(page)).toBeLessThanOrEqual(0)

    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
    const last = await page.locator('footer').last().evaluate((footer) => footer.getBoundingClientRect().bottom - parseFloat(getComputedStyle(footer).paddingBottom))
    expect(last).toBeLessThanOrEqual((await page.locator('multipaas-help').boundingBox()).y)
  })
})
