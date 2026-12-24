import { mockAgents, scenarios } from './agents.fixtures'
import { expect, overflow, signIn, test } from './fixtures'

// The Agents tab, against a made-up /agents API. The sign-in and the patient pages are the real app's.
const tabs = (page) => page.getByRole('navigation', { name: 'Pages' })
const sections = (page) => page.getByRole('navigation', { name: 'Agent pages' })
const version = (page, n) => page.getByRole('region', { name: `Version ${n}`, exact: true })

async function open(page, address = 'agents', options) {
  await signIn(page)
  const api = await mockAgents(page, options)
  await page.goto(`/#${address}`)
  return api
}

test('the results show the gap between what the agent said and what the record confirms', async ({ page }) => {
  await open(page)
  await expect(tabs(page).getByRole('button', { name: 'Agents' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('button', { name: /^Patient:/ })).toHaveCount(0)
  await expect(version(page, 1)).toContainText('The agent said it fixed 24.Of those, the record confirms 17.')
  await expect(version(page, 1)).toContainText('7 false successes')
  await expect(version(page, 2)).toContainText('The agent said it fixed 23.Of those, the record confirms 19.')
  await expect(version(page, 2)).toContainText('No false successes')
  await expect(version(page, 2)).toContainText('The server refused 4 claims')
  await expect(page.getByText('These are recorded runs, not live ones. A script played the person approving')).toBeVisible()
  await expect(page.getByText('Version 1: 40 runs, recorded Dec 21, 2026 with Qwen3-30B-A3B:nebius.')).toBeVisible()
  const compare = page.getByRole('table', { name: 'Versions compared' })
  await expect(compare.getByRole('row', { name: /Cost for each confirmed fix/ })).toContainText('$0.0013')
  await expect(compare.getByRole('row', { name: /Cost for each confirmed fix/ })).toContainText('$0.00098')
  await expect(page.getByRole('table', { name: 'Test cases by version' })).toContainText('Planted fault: The replay says ok and does nothing')
})

test('a false success opens, with the step that went wrong, and the address survives a reload and back', async ({ page }) => {
  await open(page)
  await version(page, 1).getByRole('link', { name: /^A replay that did nothing/ }).click()
  await expect(page).toHaveURL(/#agents\/run\/run-false$/)
  await expect(page.getByText('False success: it said fixed, but the record doesn’t have it')).toBeVisible()
  await expect(page.getByRole('region', { name: 'What the agent said' })).toContainText('I fixed it.')
  await expect(page.getByRole('region', { name: 'What the record shows' })).toContainText('The result is not there')
  const steps = page.getByRole('list', { name: 'Every step, in order' }).getByRole('listitem').filter({ hasText: /^Step \d/ })
  await expect(steps).toHaveCount(6)
  await expect(steps.nth(2)).toContainText('Approved by the script')
  await expect(steps.nth(3)).toContainText('This is where it went wrong')
  await expect(steps.nth(3)).toContainText('Planted fault')
  await expect(steps.nth(4)).toContainText('Refused by the server')
  await expect(steps.nth(0).locator('pre')).toBeHidden()
  await steps.nth(0).getByText('What came back').click()
  await expect(steps.nth(0).locator('pre')).toContainText('Unknown code HGB')

  await page.reload()
  await expect(page.getByRole('heading', { name: 'A replay that did nothing' })).toBeVisible()
  await page.goBack()
  await expect(page).toHaveURL(/#agents$/)
  await expect(version(page, 1)).toBeVisible()
})

test('Back is not undone when the patient list arrives at the same moment', async ({ page }) => {
  await signIn(page)
  await mockAgents(page)
  let answer
  const held = new Promise((resolve) => { answer = resolve })
  await page.route('**/api/patient-record/patients', async (route) => {
    await held
    await route.continue()
  })
  // Lets the test hold back the news of a new address from the app
  await page.addInitScript(() => {
    const add = window.addEventListener.bind(window)
    window.addEventListener = (type, listener, options) =>
      add(type, type === 'hashchange' ? (event) => window.deaf || listener(event) : listener, options)
  })
  await page.goto('/#agents/run/run-false')
  await expect(page.getByRole('heading', { name: 'A replay that did nothing' })).toBeVisible()
  // The moment in between: the address has changed, and the app hasn't heard of it yet
  await page.evaluate(() => {
    window.deaf = true
    window.location.hash = 'agents'
  })
  const arrived = page.waitForResponse('**/api/patient-record/patients')
  answer()
  await arrived
  await page.waitForTimeout(300)
  await expect(page).toHaveURL(/#agents$/)
})

test('live cases are counted for each version', async ({ page }) => {
  await open(page)
  const live = page.getByRole('region', { name: 'Live cases, by version' })
  await expect(live.getByRole('row', { name: /^Version 2 2-aaaaaaaaaaaa.* 8 of 9 1 more cut short 0 7.5 s/ })).toBeVisible()
  await expect(live.getByRole('row', { name: /^Version 1 exact version not recorded.* 1 of 3 2 6 s/ })).toBeVisible()
  await expect(live).toContainText('New cases get version 2')
})

test('the version that the server names is chosen, and it can be the older one', async ({ page }) => {
  await open(page)
  await page.route('**/agents/scenarios', async (route) => route.fulfill({ json: { ...scenarios, default_version: 1 } }))
  await sections(page).getByRole('link', { name: 'Try it' }).click()
  await expect(page.getByRole('radio', { name: /Version 1/ })).toBeChecked()
})

test('a test case opens its runs on one version', async ({ page }) => {
  await open(page)
  await page.getByRole('link', { name: /0 of 5 runs right, A replay that did nothing, version 1/ }).click()
  await expect(page).toHaveURL(/#agents\/runs\/silent-replay\/1$/)
  await expect(page.getByRole('heading', { name: 'A replay that did nothing' })).toBeVisible()
  await page.getByRole('link', { name: /^Run 1/ }).click()
  await expect(page).toHaveURL(/#agents\/run\/run-false$/)
})

async function start(page) {
  await sections(page).getByRole('link', { name: 'Try it' }).click()
  await expect(page.getByText('Your cases are kept only while the app runs')).toBeVisible()
  await expect(page.getByText('You haven’t started a case yet.')).toBeVisible()
  await page.getByLabel('Test case').selectOption('own-code')
  await page.getByRole('button', { name: 'Start the case' }).click()
  // The start hasn't been answered, so the page finds the new case in the list and follows it
  await expect(page).toHaveURL(/#agents\/case\/case-new$/)
  await expect(page.getByRole('heading', { name: 'Your approval is needed' })).toBeFocused()
  const card = page.getByRole('region', { name: 'Your approval is needed' })
  await expect(card).toContainText('718-7')
  await expect(card).toContainText('The unit fits')
  await expect(card).toContainText('in your cases only')
  return card
}

test('start a case, approve the change, and see it confirmed', async ({ page }) => {
  const api = await open(page)
  const card = await start(page)
  await card.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('Approved. The agent is carrying on…')).toBeVisible()
  await expect(page.getByText('The case has ended, and the record confirms the result.')).toBeVisible()
  await expect(page.getByText('Fixed, and the record confirms it')).toBeVisible()
  await expect(page.getByText('Approved by you')).toBeVisible()
  expect(api.sent).toEqual([
    { method: 'POST', path: '/cases', body: { scenario: 'own-code', version: 2 } },
    { method: 'POST', path: '/cases/case-new/decision', body: { action_id: 'action-1', approve: true } },
  ])
  await page.getByRole('link', { name: 'See it on Mateo Rivera’s page' }).click()
  await expect(page).toHaveURL(/#home\/MRN1001$/)
  await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()
})

test('refuse the change, and the case goes to a person', async ({ page }) => {
  const api = await open(page)
  const card = await start(page)
  await card.getByRole('button', { name: 'Refuse' }).click()
  await expect(page.getByText('The case has ended.')).toBeVisible()
  await expect(page.getByText('Handed to a person', { exact: true })).toBeVisible()
  await expect(page.getByText('Refused by you')).toBeVisible()
  await expect(page.getByRole('link', { name: /^See it on/ })).toHaveCount(0)
  expect(api.sent.at(-1).body).toEqual({ action_id: 'action-1', approve: false })
  await sections(page).getByRole('link', { name: 'Try it' }).click()
  await expect(page.getByRole('list', { name: 'Your earlier cases' }).getByRole('listitem')).toHaveCount(1)
})

test('a tool can be switched off, the agent paused, and everything put back', async ({ page }) => {
  const api = await open(page, 'agents/controls')
  await expect(page.getByText('These switches affect only your own cases')).toBeVisible()
  const replay = page.getByRole('group', { name: 'Run a lab message again' })
  await expect(replay.getByRole('radio', { name: 'On' })).toBeChecked()
  await replay.getByText('Off').click()
  await expect(replay.getByRole('radio', { name: 'Off' })).toBeChecked()
  await expect(page.getByRole('status').filter({ hasText: 'Replay a rejected message: off.' })).toBeVisible()
  await page.getByRole('button', { name: 'Pause my cases' }).click()
  await expect(page.getByRole('button', { name: 'Resume' })).toBeVisible()
  await page.getByRole('button', { name: 'Back to normal' }).click()
  await expect(replay.getByRole('radio', { name: 'On' })).toBeChecked()
  await expect(page.getByRole('button', { name: 'Pause my cases' })).toBeVisible()
  expect(api.sent.map((s) => s.body)).toEqual([
    { tools: { replay_message: 'off' } },
    { paused: true },
    { paused: false, tools: { read_message: 'on', replay_message: 'on', add_code_match: 'ask' } },
  ])
})

test.describe('when the server says no', () => {
  test.use({ expectedErrors: /status of (404|409|429)/ })

  for (const [status, detail, words] of [
    [409, 'Your agent is paused', 'This can’t start now (Your agent is paused)'],
    [429, 'At most 5 cases a minute', 'The limit has been reached (At most 5 cases a minute)'],
  ]) {
    test(`a start refused with ${status} is explained`, async ({ page }) => {
      await open(page, 'agents/try', { fail: { 'POST /cases': { status, detail } } })
      await page.getByRole('button', { name: 'Start the case' }).click()
      await expect(page.getByRole('alert')).toContainText(words)
      await expect(page.getByRole('button', { name: 'Start the case' })).toBeEnabled()
    })
  }

  test('a case that is not there is explained', async ({ page }) => {
    await open(page, 'agents/case/someone-elses')
    await expect(page.getByRole('alert')).toContainText('Not found. It may belong to another visitor')
  })
})

test('a patient has no Agents tab and can’t reach it by its address', async ({ page }) => {
  await signIn(page, 'MRN1002')
  const api = await mockAgents(page)
  for (const address of ['agents', 'agents/try', 'agents/run/run-false', 'agents/controls']) {
    await page.goto(`/#${address}`)
    await expect(page).toHaveURL(/#home$/)
    await expect(page.getByRole('heading', { name: 'Chidi Okafor' })).toBeVisible()
    await expect(tabs(page).getByRole('button', { name: 'Agents' })).toHaveCount(0)
  }
  expect(api.asked).toEqual([])
})

test('the chosen patient is still chosen after a visit to Agents', async ({ page }) => {
  await signIn(page)
  await mockAgents(page)
  await page.goto('/#labs/MRN1002')
  await expect(page.getByRole('button', { name: 'Patient: Chidi Okafor' })).toBeVisible()
  await tabs(page).getByRole('button', { name: 'Agents' }).click()
  await sections(page).getByRole('link', { name: 'Controls' }).click()
  await tabs(page).getByRole('button', { name: 'Home' }).click()
  await expect(page).toHaveURL(/#home\/MRN1002$/)
  await expect(page.getByRole('button', { name: 'Patient: Chidi Okafor' })).toBeVisible()
})

test('every page fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 })
  await open(page)
  const fits = async () => expect(await overflow(page)).toBeLessThanOrEqual(0)
  await expect(version(page, 1)).toBeVisible()
  await fits()
  for (const [address, heading] of [
    ['agents/runs/silent-replay/1', 'A replay that did nothing'],
    ['agents/run/run-false', 'A replay that did nothing'],
    ['agents/try', 'Try it'],
    ['agents/controls', 'Controls'],
  ]) {
    await page.goto(`/#${address}`)
    await expect(page.getByRole('heading', { name: heading, level: 3 })).toBeVisible()
    await fits()
  }
  await page.goto('/#agents/try')
  await page.getByRole('button', { name: 'Start the case' }).click()
  await expect(page.getByRole('heading', { name: 'Your approval is needed' })).toBeVisible()
  await fits()
})

// Without the mock: the real server, with a script in place of a model
test('with the real server, a case is approved and its result reaches the patient’s page', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents/try')
  await expect(page.getByText('a script stands in for it')).toBeVisible()
  await page.getByLabel('Test case').selectOption('hemoglobin-code')
  await page.getByRole('button', { name: 'Start the case' }).click()
  const card = page.getByRole('region', { name: 'Your approval is needed' })
  await expect(card).toContainText('718-7')
  await expect(card.getByText('Passed')).toHaveCount(5)
  await card.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('Fixed, and the record confirms it')).toBeVisible()
  await expect(page.getByRole('table', { name: 'Results checked in the record' })).toContainText('13.1 g/dL')
  await page.getByRole('link', { name: /See it on Mateo Rivera’s page/ }).click()
  await expect(page).toHaveURL(/#home\/MRN1001$/)
  // In its history: another test may have sent a newer one meanwhile
  const labs = page.getByRole('region', { name: 'Lab results' })
  await labs.getByRole('button', { name: /^Hemoglobin/ }).click()
  await expect(labs).toContainText('13.1 g/dL')
})

test('with the real server, the audit trail names the person and the agent', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents/try')
  await page.getByLabel('Test case').selectOption('glucose-code')
  await page.getByRole('button', { name: 'Start the case' }).click()
  await page.getByRole('button', { name: 'Approve' }).click()
  const audit = page.getByRole('region', { name: 'Audit trail' })
  await audit.getByRole('button', { name: 'Show the audit trail' }).click()
  const rows = audit.getByRole('table', { name: 'Audit trail' }).getByRole('row')
  await expect(rows).toHaveCount(5)
  await expect(rows.nth(1)).toContainText('Approved')
  await expect(rows.nth(1)).toContainText('The admin of the demo')
  await expect(rows.nth(1)).toContainText('Clinic service agent')
  await expect(rows.nth(4)).toContainText('Provenance')
  await audit.getByText('As a FHIR Bundle').click()
  await expect(audit.locator('pre')).toContainText('"resourceType": "Bundle"')
  await page.setViewportSize({ width: 375, height: 812 })
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('with the real server, a code match is undone, and its result leaves the patient’s page', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents/try')
  await page.getByLabel('Test case').selectOption('platelet-code')
  await page.getByRole('button', { name: 'Start the case' }).click()
  await page.getByRole('button', { name: 'Approve' }).click()
  const matches = page.getByRole('region', { name: 'Code matches in this case' })
  await expect(matches).toContainText('PLTS stands for Platelets (777-3)')
  await expect(matches).toContainText('Approved by you')
  await expect(matches.getByRole('table', { name: 'Results read with PLTS' })).toContainText('260 10*3/uL')
  await matches.getByText('The evidence').click()
  await expect(matches).toContainText('The unit fits')
  await matches.getByRole('button', { name: 'Undo this match' }).click()
  await matches.getByRole('button', { name: 'Keep it' }).click()
  await matches.getByRole('button', { name: 'Undo this match' }).click()
  await expect(matches).toContainText('This takes back 1 result')
  await matches.getByRole('button', { name: 'Yes, undo it' }).click()
  await expect(matches).toContainText('Undone by you')
  await expect(matches.getByRole('table', { name: 'Results taken back with PLTS' })).toContainText('Out of the record')
  await expect(page.getByRole('region', { name: 'What the record shows' })).toContainText('That was so when the case ended.')
  await expect(matches.getByRole('button', { name: 'Undo this match' })).toHaveCount(0)
  expect(await overflow(page)).toBeLessThanOrEqual(0)
})

test('with the real server, the recorded results load and a false success opens', async ({ page }) => {
  await signIn(page)
  await page.goto('/#agents')
  await expect(version(page, 1)).toContainText('false success')
  await version(page, 1).getByRole('link', { name: /false success 1$/ }).click()
  await expect(page.getByText('False success: it said fixed, but the record doesn’t have it')).toBeVisible()
  await expect(page.getByText('This is where it went wrong').first()).toBeVisible()
  await expect(page.getByText('Planted fault').first()).toBeVisible()
})

test('a second opinion stands beside the approval, and the results show how the trial goes', async ({ page }) => {
  await open(page)
  const panel = page.getByRole('region', { name: 'A second opinion', exact: true })
  await expect(panel).toContainText('For a code match it’s on trial, and changes nothing.')
  await expect(panel.getByRole('table', { name: /^Code matches/ }).getByRole('row', { name: /^Fixed rules/ })).toHaveText(/17\s*32$/)
  await expect(panel.getByRole('table', { name: /^Second opinions in the app/ }).getByRole('row', { name: /^Only Jev/ })).toHaveText(/5\s*4$/)
  await expect(panel).toContainText('240 made-up items')
  await expect(panel.getByRole('table', { name: /^Ordinary results/ }).getByRole('row', { name: /^Jev/ })).toHaveText(/Jev\s*1$/)
  expect(await overflow(page)).toBeLessThanOrEqual(0)

  await page.goto('/#agents/try')
  await page.getByRole('button', { name: 'Start the case' }).click()
  const card = page.getByRole('region', { name: 'Your approval is needed' })
  await expect(card).toContainText('sees a chance of 88% that these aren’t the same test. It’s on trial here, so this changes nothing.')
  await expect(card).toContainText('The fixed rules disagree')
  await expect(card.getByRole('button', { name: 'Approve' })).toBeEnabled()
})

test.describe('a case that went wrong becomes a test case', () => {
  // With nothing stubbed. Version 1 believes a replay that did nothing, and version 2 doesn't
  async function wrongCase(page) {
    await signIn(page)
    const model = (await (await page.request.get('/api/agents/scenarios')).json()).model
    test.skip(model !== 'scripted', 'A real model may do better')
    const headers = { Origin: new URL(page.url()).origin }
    let found = await (await page.request.post('/api/agents/cases', { data: { scenario: 'silent-replay', version: 1 }, headers })).json()
    while (found.state === 'waiting') {
      const data = { action_id: found.pending.id, approve: true }
      found = await (await page.request.post(`/api/agents/cases/${found.id}/decision`, { data, headers })).json()
    }
    await page.goto(`/#agents/case/${found.id}`)
  }

  test('it runs on both versions, and the endings stand side by side', async ({ page }) => {
    await wrongCase(page)
    await page.getByRole('button', { name: 'Make a test case of it' }).click()
    await expect(page).toHaveURL(/#agents\/test\//)
    await expect(page.getByText('Not run yet. It counts as two cases.')).toBeVisible()
    await page.getByRole('button', { name: 'Run on both versions' }).click()
    await expect(page.getByRole('row', { name: /^Right ending\? No No Yes$/ })).toBeVisible({ timeout: 30_000 })
    const headings = page.getByRole('table', { name: 'The endings side by side' }).getByRole('columnheader')
    await expect(headings).toHaveText(['Measure', 'Your case, version 1', 'Version 1 now', 'Version 2 now'])
    await expect(page.getByRole('row', { name: /^How it ended False success.* Handed to a person$/ })).toBeVisible()
    await page.getByRole('link', { name: 'Try it', exact: true }).first().click()
    await expect(page.getByRole('list', { name: 'Your test cases' })).toContainText('Version 1: wrongVersion 2: right')
  })

  test('it fits a phone', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await wrongCase(page)
    await page.getByRole('button', { name: 'Make a test case of it' }).click()
    await page.getByRole('button', { name: 'Run on both versions' }).click()
    await expect(page.getByRole('button', { name: 'Run on both versions again' })).toBeVisible({ timeout: 30_000 })
    expect(await overflow(page)).toBeLessThanOrEqual(0)
  })
})
