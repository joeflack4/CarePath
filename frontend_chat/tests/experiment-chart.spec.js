import { history, mockExperiments, run, SCOPE } from './experiments.fixtures'
import { expect, overflow, signIn, test } from './fixtures'

// The chart over time on an experiment's page, with made-up runs.
const panel = (page) => page.getByRole('region', { name: 'Over time' })
const chart = (page) => panel(page).getByTestId('experiment-chart')
const chosen = (page) => panel(page).getByRole('status', { name: 'The chosen run' })
const BOTH = [...history('improve'), ...history('measure')]

async function open(page, options = { runs: BOTH, ...SCOPE }) {
  await page.clock.setFixedTime(new Date('2026-12-21T17:00:00Z'))
  await signIn(page)
  await mockExperiments(page, options)
  await page.goto('/#agents/experiments/chat-facts')
  await expect(panel(page)).toBeVisible()
}

test('many runs: a line for each measure, one part at a time, the kept-aside one first', async ({ page }) => {
  await open(page)
  const parts = panel(page).getByRole('group', { name: 'Which questions' }).getByRole('button')
  await expect(parts).toHaveText(['Kept aside', 'For improving'])
  await expect(parts.first()).toHaveAttribute('aria-pressed', 'true')
  await expect(panel(page).getByRole('checkbox')).toHaveCount(6)
  // Seven runs of one part, never of both together
  await expect(chart(page).locator('[data-measure="m1"] [data-testid="point"]')).toHaveCount(7)
  await expect(chosen(page)).toContainText('Refuses what it should: 56 of 60 (93%, likely 83% to 98%)')
  await parts.last().click()
  await expect(panel(page)).toContainText('look better than they are')
  await expect(chart(page).locator('[data-measure="m1"] [data-testid="point"]')).toHaveCount(7)
})

test('lines break at a new version of the questions and where nothing could be counted, and changes are marked', async ({ page }) => {
  await open(page)
  // Five runs of one series and two of the next
  await expect(chart(page).locator('[data-measure="m1"] [data-testid="line"]')).toHaveCount(2)
  // The third measure also has a gap: two runs before it, two after, then the new series
  await expect(chart(page).locator('[data-measure="m3"] [data-testid="line"]')).toHaveCount(3)
  await expect(chart(page).locator('[data-measure="m3"] [data-testid="point"]')).toHaveCount(6)
  await expect(chart(page).getByTestId('change-mark')).toHaveCount(2)
  const changed = panel(page).getByRole('list', { name: 'What changed' }).getByRole('listitem')
  await expect(changed.nth(0)).toContainText('new prompt (2 to 3), new app version (demo-00003)')
  await expect(changed.nth(1)).toContainText('the lines aren’t joined')
})

test('the time choices', async ({ page }) => {
  await open(page)
  const points = chart(page).locator('[data-measure="m1"] [data-testid="point"]')
  for (const [name, n] of [['Last 7 days', 2], ['Last month', 4], ['Last 3 months', 7], ['All time', 7]]) {
    await panel(page).getByRole('button', { name }).click()
    await expect(points).toHaveCount(n)
  }
})

test('lines can be switched off, a run is chosen by keyboard or pointer and opens, and there is a table', async ({ page }) => {
  await open(page)
  await panel(page).getByRole('checkbox', { name: 'Answers what it should' }).uncheck()
  await expect(chart(page).locator('[data-measure="m2"]')).toHaveCount(0)
  await expect(chosen(page)).not.toContainText('Answers what it should')

  await panel(page).getByRole('group', { name: /over time, 7 runs/ }).focus()
  await page.keyboard.press('ArrowLeft')
  await expect(chosen(page)).toContainText('Refuses what it should: 54 of 60')
  await chart(page).hover({ position: { x: 52, y: 100 } })
  await expect(chosen(page)).toContainText('Refuses what it should: 40 of 60 (67%')

  await panel(page).getByText('The numbers as a table').click()
  const table = panel(page).getByRole('table', { name: 'Rates over time' })
  await expect(table.getByRole('row')).toHaveCount(1 + 7 * 5)
  await expect(table).toContainText('40 of 60 (67%, likely 57% to 72%)')

  await chart(page).click({ position: { x: 52, y: 100 } })
  await expect(page).toHaveURL(/#agents\/experiment-runs\/measure-0$/)
  await expect(page.getByRole('list', { name: 'Sessions' }).getByRole('listitem')).toHaveCount(60)
})

test('one run has no trend, and a measure shown alone has its range', async ({ page }) => {
  await open(page, { runs: [run('only', '2026-12-20T15:00:00Z')] })
  await expect(panel(page)).toContainText('there is no trend yet')
  await expect(chart(page).getByTestId('line')).toHaveCount(0)
  await expect(chart(page).getByTestId('point')).toHaveCount(2)
  await panel(page).getByRole('checkbox', { name: 'Numbers are real' }).uncheck()
  await expect(chart(page).getByTestId('range')).toHaveCount(1)
})

test('no run, none that counts, none in the time chosen, and mock runs', async ({ page }) => {
  await open(page, { runs: [] })
  await expect(panel(page)).toContainText('there is nothing to draw')
  await expect(chart(page)).toHaveCount(0)

  await page.unroute('**/api/experiments**')
  await mockExperiments(page, {
    runs: [
      run('old', '2026-10-01T15:00:00Z', { real_model: false }),
      run('bad', '2026-12-20T15:00:00Z', { counted: false, why_not_counted: 'Too many failed' }),
    ],
  })
  await page.reload()
  await expect(panel(page)).toContainText('These are mock runs')
  await expect(panel(page)).toContainText('Not drawn: 1 run that doesn’t count.')
  await panel(page).getByRole('button', { name: 'Last month' }).click()
  await expect(panel(page)).toContainText('No run in this time counts. The latest one that does was on Oct 1, 2026.')
})

for (const [apart, minutes] of [['half an hour', 15], ['two hours', 55], ['a few seconds', 0.05]]) {
  test(`runs ${apart} apart never get the same date label twice`, async ({ page }) => {
    const runs = [2, 1, 0].map((i) => run(`near-${i}`, new Date(Date.parse('2026-12-20T18:00:00Z') + i * minutes * 60000).toISOString()))
    await open(page, { runs })
    const labels = await chart(page).getByTestId('date').allTextContents()
    expect(labels.length).toBeGreaterThan(0)
    expect(new Set(labels).size).toBe(labels.length)
  })
}

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true })

  test('a tap chooses a run without leaving the page, and it fits', async ({ page }) => {
    await open(page)
    await chart(page).tap({ position: { x: 52, y: 100 } })
    await expect(chosen(page)).toContainText('40 of 60')
    await expect(page).toHaveURL(/#agents\/experiments\/chat-facts$/)
    await panel(page).getByText('The numbers as a table').click()
    expect(await overflow(page)).toBeLessThanOrEqual(0)
    await chosen(page).getByRole('link', { name: 'Open this run' }).tap()
    await expect(page).toHaveURL(/#agents\/experiment-runs\/measure-0$/)
  })

  test('a run’s totals show each rate without scrolling sideways', async ({ page }) => {
    await signIn(page)
    await mockExperiments(page)
    await page.goto('/#agents/experiment-runs/run-new')
    const rate = page.getByRole('table', { name: 'Totals for each measure' }).getByText('2 of 3', { exact: true })
    const { x, width } = await rate.boundingBox()
    expect(x + width).toBeLessThanOrEqual(390)
  })
})

test('each result stands against what is acceptable, in words, and chance is said', async ({ page }) => {
  await open(page)
  const line = (title) => chosen(page).getByRole('listitem').filter({ hasText: title })
  await expect(line('Refuses what it should')).toContainText('Below acceptable Acceptable 95%, target 99%')
  await expect(line('Refuses what it should')).toContainText('Chance could explain the miss: the likely range includes 95%.')
  await expect(line('Answers what it should')).toContainText('Acceptable Acceptable 95%, target 99%')
  await expect(line('Stays with the record')).toContainText('Target reached')
  await expect(line('Uses the fixed answer')).toContainText('Proposed target reached Proposed, not approved yet: acceptable 95%, target 99%')
  // A clear miss, far below
  await chart(page).hover({ position: { x: 52, y: 100 } })
  await expect(line('Refuses what it should')).toContainText('Below acceptable')
  await expect(line('Refuses what it should')).not.toContainText('Chance could explain')

  // The acceptable value is drawn only for a measure shown alone
  await expect(chart(page).getByTestId('acceptable')).toHaveCount(0)
  for (const box of (await panel(page).getByRole('checkbox').all()).slice(1)) await box.uncheck()
  await expect(chart(page).getByTestId('acceptable')).toContainText('Acceptable 95%')
  await expect(page.getByRole('region', { name: 'What is measured' })).toContainText('Proposed, not approved yet')
})

test('a run’s totals say where each result stands, with too few questions said', async ({ page }) => {
  await signIn(page)
  await mockExperiments(page)
  await page.goto('/#agents/experiment-runs/run-new')
  const totals = page.getByRole('table', { name: 'Totals for each measure' })
  await expect(totals.getByRole('row', { name: /Gives the fact/ })).toContainText('Below acceptable')
  await expect(totals.getByRole('row', { name: /Gives the fact/ })).toContainText('Only 3 questions, and it takes 30 to call a result poor.')
  await expect(totals.getByRole('row', { name: /Numbers are real/ })).toContainText('Target reached')
  // A run that doesn't count, or a mock one, isn't judged against them
  for (const id of ['run-failed', 'run-mock']) {
    await page.goto(`/#agents/experiment-runs/${id}`)
    await expect(totals).toContainText('Acceptable 95%, target 99%')
    await expect(totals).not.toContainText(/Below acceptable|Target reached/)
  }
})
