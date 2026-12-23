import { expect, test as base } from '@playwright/test'

// Every test fails on any browser console error, except the ones it says to expect
export const test = base.extend({
  // Staging and UAT ask for a password. Pages send it with every request to that address, and nowhere else, instead of waiting
  // to be asked: on Cloud Run, Chromium under Playwright sometimes never answers when it's asked. A test's own stubs still go first
  context: async ({ context, httpCredentials, baseURL }, run) => {
    if (httpCredentials) {
      const authorization = `Basic ${btoa(`${httpCredentials.username}:${httpCredentials.password}`)}`
      await context.route(`${new URL(baseURL).origin}/**`, (route) =>
        route.continue({ headers: { ...route.request().headers(), authorization } }))
    }
    await run(context)
  },
  expectedErrors: [null, { option: true }],
  page: async ({ page, expectedErrors }, run) => {
    const errors = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(String(error)))
    await run(page)
    expect(errors.filter((text) => !expectedErrors?.test(text))).toEqual([])
  },
})

export { expect }

/** Come in without the sign-in page, as "admin" or as the patient with this record number */
export async function signIn(page, who = 'admin') {
  const ask = () => page.request.post('/api/auth/login', {
    data: who === 'admin' ? { role: 'admin' } : { role: 'patient', mrn: who },
  })
  let response = await ask()
  // The whole suite signs in more often in a minute than the app allows. Wait for it, rather than raise the limit
  if (response.status() === 429) {
    test.setTimeout(120_000)
    await new Promise((done) => setTimeout(done, (Number(response.headers()['retry-after']) || 60) * 1000))
    response = await ask()
  }
  expect(response.ok()).toBe(true)
}

export const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
