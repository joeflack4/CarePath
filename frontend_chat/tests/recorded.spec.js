import { mockExperiments } from './experiments.fixtures'
import { expect, overflow, signIn, test } from './fixtures'

// The recorded tests, from the real server: their numbers are fixed, because they come from files in the repository.
async function open(page, address = 'agents/experiments') {
  await signIn(page)
  await page.goto(`/#${address}`)
}
const list = (page) => page.getByRole('list', { name: 'Recorded tests' }).getByRole('listitem')

// One sign-in for all of it: the whole suite is close to the app's limit of sign-ins in a minute
test('the recorded tests are listed, open with their real numbers, lead to Results and back, and fit a phone', async ({ page }) => {
  await open(page)
  await expect(list(page)).toHaveCount(7)
  await expect(list(page).first()).toContainText(/Recorded Dec 2[12], 2026/)
  await page.getByRole('link', { name: 'Lost lab results' }).click()
  await expect(page).toHaveURL(/#agents\/recorded\/lost-results$/)
  await expect(page.getByText('They aren’t runs of today’s experiments, so they are in no chart over time.')).toBeVisible()
  const versions = page.getByRole('list', { name: 'Both versions of the agent' })
  const second = versions.getByRole('listitem').filter({ hasText: 'Version 2' })
  await expect(second).toContainText('105 tries with 21 different cases')
  await expect(second).toContainText('105 of 105 (100%, likely 84% to 100%)')
  await expect(second).toContainText('Target reached')
  await expect(second).toContainText('Acts without a needed approvalNot recorded')
  await expect(versions).toContainText('Worse than acceptable')
  await expect(page.getByTestId('experiment-chart')).toHaveCount(0)

  await page.getByRole('link', { name: 'See each case, step by step, under Results' }).click()
  await expect(page.getByText('These are real runs of a real model, not sample data:')).toBeVisible()
  await page.getByRole('link', { name: 'See them against what is acceptable, under Experiments' }).click()
  await expect(page.getByRole('heading', { name: 'Lost lab results' })).toBeVisible()

  await page.setViewportSize({ width: 390, height: 844 })
  for (const id of ['lost-results', 'lab-review', 'routing', 'chat-answers', 'tool-calling', 'judge-check', 'rate-limits']) {
    await page.goto(`/#agents/recorded/${id}`)
    await expect(page.getByText('Recorded test', { exact: true })).toBeVisible()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  }
})

test.describe('after an error', () => {
  test.use({ expectedErrors: /status of 500/ })

  test('the experiments still show, and the recorded tests offer to try again', async ({ page }) => {
    await signIn(page)
    await mockExperiments(page)
    await page.route('**/api/experiments/recorded', (route) => route.fulfill({ status: 500, json: { detail: 'The files are away' } }))
    await page.goto('/#agents/experiments')
    await expect(page.getByRole('region', { name: 'Facts from the record' })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Recorded tests' }).getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
