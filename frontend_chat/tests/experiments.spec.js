import { mockExperiments } from './experiments.fixtures'
import { expect, overflow, signIn, test } from './fixtures'

// The Experiments section of the Agents tab, against a made-up /experiments API.
async function open(page, address = 'agents/experiments', options) {
  await signIn(page)
  await mockExperiments(page, options)
  await page.goto(`/#${address}`)
}

const runList = (page) => page.getByRole('list', { name: 'Runs, newest first' }).getByRole('listitem')
const sessions = (page) => page.getByRole('list', { name: 'Sessions' }).getByRole('listitem')

test('all experiments show their question, last run and latest rates with counts and range', async ({ page }) => {
  await open(page, 'agents')
  await page.getByRole('navigation', { name: 'Agent pages' }).getByRole('link', { name: 'Experiments' }).click()
  await expect(page).toHaveURL(/#agents\/experiments$/)
  const card = page.getByRole('region', { name: 'Facts from the record' })
  await expect(card).toContainText('Does the chat give the right facts')
  await expect(card).toContainText('4 runs in all')
  await expect(card).toContainText('2 of 3 (67%, likely 21% to 94%)')
  await expect(card).toContainText('with demo-model (made-up data)')
  await expect(page.getByText('There is no button to start a run.')).toBeVisible()
  await expect(page.getByText('All questions and patients are synthetic.')).toBeVisible()
  await expect(page.getByRole('button', { name: /start|run/i })).toHaveCount(0)
})

test('one experiment lists its runs, newest first, and marks those that don’t count', async ({ page }) => {
  await open(page, 'agents/experiments/chat-facts')
  await expect(runList(page)).toHaveCount(4)
  await expect(runList(page).nth(0)).toContainText('prompt 2 (abc123), app demo-00002')
  await expect(runList(page).nth(0)).toContainText('$0.0007 (estimated), 5 s of work')
  await expect(runList(page).nth(1)).toContainText('Incomplete: 1 of 3 questions done')
  await expect(runList(page).nth(2)).toContainText('Not counted')
  await expect(runList(page).nth(2)).toContainText('1 question without an answer')
  await expect(runList(page).nth(2)).toContainText('This run doesn’t count: 1 of 3 questions got no answer')
  await expect(runList(page).nth(3)).toContainText('Mock run')
})

test('a run has totals and filters that keep their address, and a session shows the whole conversation', async ({ page }) => {
  await open(page, 'agents/experiment-runs/run-new')
  const totals = page.getByRole('table', { name: 'Totals for each measure' })
  await expect(totals.getByRole('row', { name: /Gives the fact/ })).toContainText('67%2 of 3')
  await expect(totals.getByRole('row', { name: /Gives the fact/ })).toContainText('21% to 94%')
  await expect(page.getByText('Real answers from demo-model (made-up data), asked on Dec 20, 2026 on the live site.')).toBeVisible()
  await expect(sessions(page)).toHaveCount(3)

  const filter = page.getByRole('navigation', { name: 'Which sessions to show' })
  await filter.getByRole('link', { name: 'Any failure (1)' }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#agents\/experiment-runs\/run-new\/show\/failures$/)
  await expect(sessions(page)).toHaveCount(1)
  await expect(sessions(page)).toContainText('Gives the fact: failed')
  await filter.getByRole('link', { name: 'Failed “Numbers are real” (0)' }).click()
  await expect(page.getByText('No session is like that.')).toBeVisible()
  await page.goBack()
  await page.reload()
  await expect(sessions(page)).toHaveCount(1)

  await sessions(page).getByRole('link', { name: /^2\./ }).click()
  await expect(page).toHaveURL(/#agents\/experiment-runs\/run-new\/2$/)
  await expect(page.getByRole('region', { name: 'The conversation' })).toContainText('Your hemoglobin looks fine.')
  const judged = page.getByRole('region', { name: 'How it was judged' })
  await expect(judged).toContainText('Expected: The latest value in the record')
  await expect(judged).toContainText('The record says 13.1')
  await page.getByText('The rules and the patient’s record').click()
  await expect(page.getByRole('region', { name: 'What the chat knew' })).toContainText('Potassium 4.1')
  await page.getByRole('link', { name: 'Next session' }).click()
  await expect(page.getByRole('heading', { name: 'Session 3 of 3' })).toBeVisible()
})

test('a session without an answer says why', async ({ page }) => {
  await open(page, 'agents/experiment-runs/run-failed/3')
  await expect(page.getByText('No answer was recorded.')).toBeVisible()
  await expect(page.getByText('No answer, so left out of the rates')).toBeVisible()
  await expect(page.getByText('The model was busy')).toBeVisible()
})

test('a run that is going on shows how far it is, until it is finished', async ({ page }) => {
  await open(page, 'agents/experiment-runs/run-going', { progress: true })
  await expect(page.getByText(/A run is going on, started .*: 1 of 3 questions done/)).toBeVisible()
  await expect(sessions(page)).toHaveCount(3, { timeout: 10000 })
  await expect(page.getByText(/A run is going on/)).toHaveCount(0)
})

test('it is useful when nothing has run, and in mock mode', async ({ page }) => {
  await open(page, 'agents/experiments', { runs: [], realModel: false })
  await expect(page.getByText('This copy is in mock mode')).toBeVisible()
  await expect(page.getByText('It hasn’t run yet.')).toBeVisible()
  await page.getByRole('link', { name: /^All runs/ }).click()
  await expect(page.getByText('It hasn’t run yet, so there are no numbers.')).toBeVisible()
})

test.describe('after an error', () => {
  test.use({ expectedErrors: /status of (404|500)/ })

  test('it says what happened and offers to try again', async ({ page }) => {
    await open(page, 'agents/experiments', { fail: true })
    await expect(page.getByRole('alert')).toBeVisible()
    await page.unroute('**/api/experiments**')
    await mockExperiments(page)
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(page.getByRole('region', { name: 'Facts from the record' })).toBeVisible()
    await page.goto('/#agents/experiment-runs/gone')
    await expect(page.getByRole('alert')).toContainText('There is no such run')
  })
})

test('it fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await open(page, 'agents/experiments', { longWords: true })
  for (const [address, heading] of [
    ['agents/experiments', 'Experiments'],
    ['agents/experiments/chat-facts', 'Facts from the record'],
    ['agents/experiment-runs/run-new', /^Run of/],
    ['agents/experiment-runs/run-new/show/failures', /^Run of/],
    ['agents/experiment-runs/run-new/2', 'Session 2 of 3'],
    ['agents/experiment-runs/run-failed/3', 'Session 3 of 3'],
  ]) {
    await page.goto(`/#${address}`)
    await expect(page.getByRole('heading', { name: heading, level: 3 }).first()).toBeVisible()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  }
})

// Without the mock: the real server's answers have the shape the page expects
test('with the real server, the experiments are listed', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents/experiments')
  await expect(page.getByRole('region', { name: 'Keeping to the record' })).toBeVisible()
  await page.getByRole('region', { name: 'Facts from the record' }).getByRole('link', { name: /^All runs/ }).click()
  await expect(page.getByRole('region', { name: 'What is measured' })).toContainText('Numbers are real')
})
