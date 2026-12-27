import { expect, overflow, signIn, test } from './fixtures'
import { mockGuidelines } from './guidelines.fixtures'

// The admin's Guidelines page, against a made-up API. The sign-in is the real app's.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const question = (page) => page.getByRole('textbox', { name: 'Your question' })
const card = (page, title) => page.getByRole('listitem', { name: title })

async function open(page, address = 'guidelines', options) {
  await signIn(page)
  const service = await mockGuidelines(page, options)
  await page.goto(`/#${address}`)
  return service
}

test('a question is answered, and each number leads to its passage', async ({ page }) => {
  const service = await open(page)
  await expect(tabs(page).getByRole('button', { name: 'Guidelines' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByText('A demo, not medical advice.')).toBeVisible()
  await question(page).fill('Does Medicare cover CPAP?')
  await question(page).press('Enter')
  await expect(page.getByRole('status').filter({ hasText: 'half a minute' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Answer' })).toBeFocused()
  await expect(page.getByRole('status').filter({ hasText: 'The answer is ready.' })).toBeAttached()
  expect(service.sent.find((s) => s.path === '/ask').body).toEqual({ question: 'Does Medicare cover CPAP?' })
  await expect(page.getByText('Medicare covers CPAP for adults with sleep apnea.')).not.toContainText('[1]')

  await page.getByRole('button', { name: 'Show passage 2' }).click()
  const second = page.locator('li[data-chosen]')
  await expect(second).toContainText('Trial period')
  await expect(second).toBeFocused()
  await expect(second).toBeInViewport()
  await expect(second).toContainText('<img src=x onerror="alert(1)">') // As text
  await expect(second.locator('img')).toHaveCount(0)

  const first = page.locator('#guide-passage-1')
  await expect(first).toContainText('Medicare')
  await expect(first).toContainText('NCD 240.4')
  await expect(first).toContainText('Version 3 · dated Mar 13, 2008 · retrieved Dec 20, 2026')
  const link = first.getByRole('link', { name: 'Open at the source' })
  await expect(link).toHaveAttribute('target', '_blank')
  await expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  await first.getByRole('button', { name: 'Show the whole passage' }).click()
  await expect(first.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true')

  await page.getByText('How it found this').click()
  await expect(page.getByText('search_coverage')).toBeVisible()
  await expect(page.getByText('(score 0.82)')).toBeVisible()
  await expect(page.getByText('3 model calls to made-up-model · $0.0012')).toBeVisible()

  // The answer is still there after a look at another of these pages
  await page.getByRole('link', { name: 'Search' }).click()
  await page.getByRole('navigation', { name: 'Guidelines pages' }).getByRole('link', { name: 'Ask' }).click()
  await expect(page.getByRole('heading', { name: 'Answer' })).toBeVisible()
})

test('a question the documents can’t answer is said calmly', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: 'What does Medicare pay for a CPAP machine in dollars?' }).click()
  await expect(page.getByRole('heading', { name: 'The documents don’t answer this' })).toBeFocused()
  await expect(page.getByText('give no price')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test.describe('at the daily limit', () => {
  test.use({ expectedErrors: /status of 429/ })

  test('the reason is shown', async ({ page }) => {
    await open(page, 'guidelines', { limit: true })
    await question(page).fill('Does Medicare cover CPAP?')
    await page.getByRole('button', { name: 'Ask', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('No more questions today.')
    await expect(page.getByRole('button', { name: 'Ask', exact: true })).toBeEnabled()
  })
})

test('a search shows passages, from one kind of document or all', async ({ page }) => {
  const service = await open(page, 'guidelines/search')
  const words = page.getByRole('searchbox', { name: 'Words to search for' })
  await words.fill('sleep apnea')
  await page.getByRole('radio', { name: 'Coverage' }).check()
  await words.press('Enter')
  await expect(page.getByRole('list', { name: 'Passages found' }).getByRole('listitem')).toHaveCount(2)
  await expect(page.getByRole('status').filter({ hasText: '2 passages found.' })).toBeVisible()
  expect(service.sent.at(-1).query).toEqual({ q: 'sleep apnea', collection: 'coverage', limit: '8' })
  await page.getByRole('radio', { name: 'All' }).check()
  await words.fill('nothing')
  await words.press('Enter')
  await expect(page.getByRole('status').filter({ hasText: 'No passage was found' })).toBeVisible()
  expect(service.sent.at(-1).query).toEqual({ q: 'nothing', limit: '8' })
})

test('the documents are filtered and opened, and only the known sites become links', async ({ page }) => {
  await open(page, 'guidelines/documents')
  const list = page.getByRole('list', { name: 'Documents' })
  await expect(list.getByRole('listitem')).toHaveCount(3)
  await page.getByRole('searchbox', { name: 'Filter the documents' }).fill('medicare 240')
  await expect(list.getByRole('listitem')).toHaveCount(1)
  await list.getByRole('link', { name: 'CPAP Therapy for Obstructive Sleep Apnea' }).click()
  await expect(page).toHaveURL(/#guidelines\/documents\/ncd-240\.4$/)
  await expect(page.getByRole('heading', { name: 'Trial period' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open at the source' })).toHaveAttribute('href', /^https:\/\/www\.cms\.gov\//)
  await page.getByRole('link', { name: 'All documents' }).click()
  await expect(page.getByRole('searchbox', { name: 'Filter the documents' })).toHaveValue('medicare 240')

  await page.goto('/#guidelines/documents/elsewhere')
  await expect(page.getByText('No link to the source')).toBeVisible()
  await expect(card(page, 'A page with a bad address')).toHaveCount(0)
  await expect(page.getByRole('article').getByRole('link')).toHaveCount(0)
})

test('a key for another assistant is made, shown and copied', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await open(page, 'guidelines/connect')
  await expect(page.getByText('counts toward the daily limit')).toBeVisible()
  await page.getByRole('button', { name: 'Make a key' }).click()
  await expect(page.getByRole('textbox', { name: 'Your key' })).toHaveValue('gk_made-up-personal-key')
  await expect(page.getByText('Ends on')).toContainText('2027')
  const command = 'claude mcp add --transport http carepath-guidelines https://guidelines.example.com/mcp --header "Authorization: Bearer gk_made-up-personal-key"'
  await expect(page.getByLabel('The command')).toHaveText(command)
  await page.getByRole('button', { name: 'Copy the command' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Copied' })).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(command)
})

test('it fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page)
  await question(page).fill('Does Medicare cover CPAP?')
  await question(page).press('Enter')
  await expect(page.getByRole('heading', { name: 'Answer' })).toBeVisible()
  await page.getByText('How it found this').click()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
  const views = page.getByRole('navigation', { name: 'Guidelines pages' })
  for (const [name, ready] of [['Search', 'Where to search'], ['Documents', 'Filter the documents'], ['Connect', 'Connect your assistant']]) {
    await views.getByRole('link', { name }).click()
    await expect(page.getByText(ready).first()).toBeVisible()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  }
  await page.getByRole('button', { name: 'Make a key' }).click()
  await expect(page.getByLabel('The command')).toBeVisible()
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('without a guideline search there is no tab, and its address leads home', async ({ page }) => {
  await open(page, 'guidelines', { available: false })
  await expect(tabs(page).getByRole('button', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(tabs(page).getByRole('button', { name: 'Guidelines' })).toHaveCount(0)
})

test('a patient has no such tab, and the page doesn’t ask', async ({ page }) => {
  await signIn(page, 'MRN1001')
  const service = await mockGuidelines(page)
  await page.goto('/#guidelines')
  await expect(tabs(page).getByRole('button', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await expect(tabs(page).getByRole('button', { name: 'Guidelines' })).toHaveCount(0)
  expect(service.sent).toEqual([])
})
