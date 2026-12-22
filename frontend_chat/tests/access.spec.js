import { expect, overflow, signIn, test } from './fixtures'

// Signing in, and what a patient and the admin see. Runs against a live app in mock mode.
const NAME = 'AI Powered Health Record App'
const patientButton = (page) => page.getByRole('button', { name: 'Sign in as a patient' })
const tab = (page, name) => page.getByRole('navigation', { name: 'Pages' }).getByRole('button', { name })
const picker = (page) => page.getByRole('button', { name: /^Patient:/ })
const choose = async (page, name) => {
  await picker(page).click()
  await page.getByRole('option', { name }).click()
}
const recentMessages = (page) => page.getByRole('table', { name: 'Recent messages' })

test('choosing a patient signs in at once, and only their own data shows', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveTitle(NAME)
  await expect(page.getByRole('heading', { name: NAME })).toBeVisible()
  await expect(page.getByText('Every patient is synthetic and there are no passwords')).toBeVisible()
  await patientButton(page).click()
  await expect(page.getByRole('menuitem')).toHaveCount(6)
  await page.getByRole('menuitem', { name: 'Chidi Okafor' }).click()

  await expect(page.getByText('Signed in as Chidi Okafor')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Chidi Okafor' })).toBeVisible()
  await expect(picker(page)).toHaveCount(0)
  await tab(page, 'Labs').click()
  await expect(page.getByRole('heading', { name: 'Lab feed' })).toBeVisible()
  await expect(recentMessages(page).getByRole('columnheader', { name: 'Patient' })).toHaveCount(0)
  await tab(page, 'Charts').click()
  await expect(page.getByRole('img', { name: /^Height by age/ })).toBeVisible()
  await expect(page.getByRole('link', { name: 'open an outside record' })).toHaveCount(0)
  await tab(page, 'Chat').click()
  await expect(page.getByLabel('Your Question')).toBeVisible()
  await expect(page.getByText('MRN100')).toHaveCount(0)
})

test('the patient list works by keyboard, and moving through it signs nobody in', async ({ page }) => {
  await page.goto('/')
  const item = (name) => page.getByRole('menuitem', { name })
  await expect(patientButton(page)).toBeEnabled() // Once the patients have loaded. Before that it can't take the focus
  await patientButton(page).focus()
  await page.keyboard.press('ArrowDown')
  await expect(item('Mateo Rivera')).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(item('Chidi Okafor')).toBeFocused()
  await page.keyboard.press('End')
  await expect(item('Alice Nguyen')).toBeFocused()
  await page.keyboard.press('h')
  await expect(item('Harper Ross-Wu')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)
  await expect(patientButton(page)).toBeFocused()
  expect(await (await page.request.get('/api/auth/me')).json()).toEqual({ signed_in: false })

  await page.keyboard.press('Enter')
  await page.keyboard.press('s')
  await page.keyboard.press('Enter')
  await expect(page.getByText("Signed in as Sam O'Neil")).toBeVisible()
  await expect(page.getByRole('main')).toBeFocused()
})

test("a patient who opens another patient's address sees their own page", async ({ page }) => {
  await signIn(page, 'MRN1002')
  const asked = []
  page.on('request', (request) => asked.push(request.url()))
  for (const [address, shown] of [['patient/MRN1001', 'home'], ['home/MRN1001', 'home'], ['nonsense', 'home']]) {
    await page.goto(`/#${address}`)
    await expect(page).toHaveURL(new RegExp(`#${shown}$`))
    await expect(page.getByRole('heading', { name: 'Chidi Okafor' })).toBeVisible()
  }
  for (const [address, shown] of [['feed', 'labs'], ['labs/MRN1001?show=everyone', 'labs'], ['charts/outside', 'charts'], ['history', 'chat']]) {
    await page.goto(`/#${address}`)
    await expect(page).toHaveURL(new RegExp(`#${shown}$`))
    await expect(tab(page, new RegExp(shown, 'i'))).toHaveAttribute('aria-current', 'page')
  }
  expect(asked.filter((url) => url.includes('MRN1001') || url.includes('outside'))).toEqual([])
})

test('the admin starts on the first patient, and the dropdown choice carries over between tabs and a reload', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Sign in as admin' }).click()
  await expect(page.getByText('Signed in as admin')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
  await expect(page).toHaveURL(/#home\/MRN1001$/)
  await expect(picker(page)).toHaveAccessibleName('Patient: Mateo Rivera')
  await expect(page.getByRole('link', { name: 'Linh Nguyen' })).toHaveCount(0)

  await choose(page, /Linh Nguyen/)
  await expect(page.getByRole('heading', { name: 'Linh Nguyen' })).toBeVisible()
  await tab(page, 'Labs').click()
  await expect(page.getByText('HL7 v2 messages about Linh')).toBeVisible()
  await page.reload()
  await expect(page.getByText('HL7 v2 messages about Linh')).toBeVisible()
  await expect(picker(page)).toHaveAccessibleName('Patient: Linh Nguyen')

  // Everyone is a choice for Labs only, and is never the default
  await picker(page).click()
  await expect(page.getByRole('option', { name: /Everyone/ })).toHaveCount(1)
  await page.keyboard.press('Escape')
  await choose(page, /Everyone/)
  await expect(recentMessages(page).getByRole('link', { name: 'MRN1001' }).first()).toBeVisible()
  await tab(page, 'Charts').click()
  await expect(page).toHaveURL(/#charts\/MRN1003$/)
  await expect(picker(page)).toHaveAccessibleName('Patient: Linh Nguyen')
  await picker(page).click()
  await expect(page.getByRole('option', { name: /Everyone/ })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await tab(page, 'Chat').click()
  await expect(page.getByRole('heading', { name: 'Ask about Linh Nguyen' })).toBeVisible()
  await tab(page, 'Labs').click()
  await expect(page).toHaveURL(/#labs\/MRN1003\?show=everyone$/)
})

test('a page address that names a patient is kept, and the back button returns to the last choice', async ({ page }) => {
  await signIn(page, 'admin')
  await page.goto('/#charts/MRN1002')
  await expect(picker(page)).toHaveAccessibleName('Patient: Chidi Okafor')
  await page.goto('/#labs/MRN1004')
  await expect(picker(page)).toHaveAccessibleName('Patient: Harper Ross-Wu')
  await choose(page, /Chidi Okafor/)
  await expect(page).toHaveURL(/#labs\/MRN1002$/)
  await page.goBack()
  await expect(page).toHaveURL(/#labs\/MRN1004$/)
  await expect(picker(page)).toHaveAccessibleName('Patient: Harper Ross-Wu')
})

test('the patient dropdown works by keyboard, can be searched, and the tab bar fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, 'admin')
  await page.goto('/')
  await expect(picker(page)).toBeVisible()
  await expect(picker(page)).toBeInViewport({ ratio: 1 })
  await expect(tab(page, 'Charts')).toBeInViewport({ ratio: 1 })
  await picker(page).focus()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('combobox', { name: 'Search patients' })).toBeFocused()
  await page.keyboard.type('sam')
  await expect(page.getByRole('option')).toHaveCount(1)
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#home\/MRN1005$/)
  await expect(picker(page)).toBeFocused()
  await expect(picker(page)).toHaveAccessibleName("Patient: Sam O'Neil")
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('signing out clears the page, and the next person starts fresh', async ({ page }) => {
  await signIn(page, 'admin')
  await page.goto('/#home/MRN1003')
  await expect(page.getByRole('heading', { name: 'Linh Nguyen' })).toBeVisible()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(patientButton(page)).toBeVisible()
  await expect(page.getByText('Linh')).toHaveCount(0)
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(new URL(page.url()).hash).toBe('')

  await patientButton(page).click()
  await page.getByRole('menuitem', { name: 'Mateo Rivera' }).click()
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
  await page.goBack()
  await expect(page.getByText('Linh')).toHaveCount(0)
})

test('signing in as someone else in another tab changes this one too', async ({ page, context }) => {
  await signIn(page, 'MRN1001')
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
  const other = await context.newPage()
  await other.goto('/')
  await other.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByText('Your session has ended')).toBeVisible()
  await expect(page.getByText('Mateo')).toHaveCount(0)
  await patientButton(other).click()
  await other.getByRole('menuitem', { name: 'Sam' }).click()
  await expect(page.getByText("Signed in as Sam O'Neil")).toBeVisible()
})

test('nothing runs off a phone screen when signing in', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await patientButton(page).click()
  await expect(page.getByRole('menuitem', { name: 'Alice Nguyen' })).toBeInViewport()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  await page.getByRole('menuitem', { name: "Sam O'Neil" }).click()
  await expect(page.getByRole('heading', { name: "Sam O'Neil" })).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test.describe('when the server refuses', () => {
  test.use({ expectedErrors: /status of (401|429|503)/ })

  test('a session that ends returns to the sign-in page and says so', async ({ page }) => {
    await signIn(page, 'MRN1004')
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Harper Ross-Wu' })).toBeVisible()
    await page.request.post('/api/auth/logout')
    await expect(page.getByRole('alert')).toHaveText('Your session has ended. Please sign in again.')
    await expect(page.getByText('Harper')).toHaveCount(0)
  })

  test('problems with signing in are explained and can be tried again', async ({ page }) => {
    await page.route('**/auth/me', (route) => route.fulfill({ status: 503 }))
    await page.goto('/')
    await expect(page.getByRole('alert')).toHaveText('The app could not reach its server.')
    await page.unroute('**/auth/me')
    await page.getByRole('button', { name: 'Try again' }).click()

    await page.route('**/auth/login', (route) => route.fulfill({
      status: 429, json: { detail: 'Too many sign-ins. Please wait a minute and try again.' },
    }))
    await page.getByRole('button', { name: 'Sign in as admin' }).click()
    await expect(page.getByRole('alert')).toContainText('Too many sign-ins')
    await page.unroute('**/auth/login')
    await page.getByRole('button', { name: 'Sign in as admin' }).click()
    await expect(page.getByText('Signed in as admin')).toBeVisible()
  })
})
