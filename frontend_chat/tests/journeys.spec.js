import { expect, overflow, signIn, test } from './fixtures.js'

// Whole visits, as a person makes them, with nothing stubbed. They run on each pull request and on staging after each deploy

const tab = (page, name) => page.getByRole('navigation', { name: 'Pages' }).getByRole('button', { name })

for (const [screen, viewport] of [['a computer', { width: 1280, height: 720 }], ['a phone', { width: 390, height: 844 }]]) {
  test.describe(`on ${screen}`, () => {
    test.use({ viewport })

    test('a patient signs in, sees every page, and gets an answer', async ({ page }) => {
      await page.goto('/')
      await page.getByRole('button', { name: 'Sign in as a patient' }).click()
      await page.getByRole('menuitem', { name: /Mateo Rivera/ }).click()
      await expect(page.getByRole('heading', { name: 'Mateo Rivera' })).toBeVisible()

      await tab(page, 'Labs').click()
      await expect(page.getByRole('heading', { name: 'Lab feed' })).toBeVisible()
      expect(await overflow(page)).toBeLessThanOrEqual(0)

      await tab(page, 'Charts').click()
      await expect(page.getByRole('img', { name: /^Height by age, with \d+ measurements/ })).toBeVisible()
      expect(await overflow(page)).toBeLessThanOrEqual(0)

      await tab(page, /^Inbox/).click()
      await expect(page.getByRole('heading', { name: /Inbox/ }).first()).toBeVisible()
      await expect(tab(page, 'Agents')).toHaveCount(0)

      await tab(page, 'Chat').click()
      await page.getByRole('textbox', { name: 'Your Question' }).fill('What were my latest lab results?')
      await page.getByRole('button', { name: 'Submit' }).click()
      await expect(page.getByTestId('answer')).toBeVisible()
      await expect(page.getByTestId('answer')).not.toBeEmpty()
      expect(await overflow(page)).toBeLessThanOrEqual(0)

      await page.getByRole('button', { name: 'Sign out' }).click()
      await expect(page.getByRole('button', { name: 'Sign in as admin' })).toBeVisible()
    })
  })
}

test('the admin signs in and opens every page', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Sign in as admin' }).click()
  await expect(page.getByText('Signed in as admin')).toBeVisible()
  for (const name of ['Chat', 'Labs', 'Charts', /^Inbox/, /^Agents/, 'Home']) {
    await tab(page, name).click()
    await expect(page.getByRole('main').getByRole('heading').first()).toBeVisible()
    await expect(page.getByText('Loading…')).toHaveCount(0)
    await expect(page.getByRole('alert')).toHaveCount(0)
  }
})

test("one patient's session gets nothing about another patient from any API", async ({ page }) => {
  await signIn(page, 'MRN1001')
  const other = 'MRN1002'
  for (const path of [`patients/${other}`, `patients/${other}/summary`, `patient-record/patients/${other}`,
    `growth-chart/data?patient=${other}`, 'patient-record/patients']) {
    expect((await page.request.get(`/api/${path}`)).status(), path).toBe(403)
  }
  // These two always answer with one's own, whoever is named
  const report = await (await page.request.get(`/api/lab-feed/report?patient=${other}`)).text()
  expect(report).toContain('MRN1001')
  expect(report).not.toContain(other)
  const logs = await (await page.request.get(`/api/chat-logs?patient_mrn=${other}`)).json()
  expect(logs.items.filter((log) => log.patient_mrn !== 'MRN1001')).toEqual([])
  const asked = await page.request.post('/api/triage', { data: { patient_mrn: other, query: 'What are the lab results?' } })
  expect(asked.status()).toBe(403)
  expect((await page.request.get('/api/patients/MRN1001/summary')).status()).toBe(200)
})
