import { expect, test as base } from '@playwright/test'

// Signs in through the API, without the page. The page gets the cookie. No MRN means the admin
export async function signIn(page, mrn) {
  const answer = await page.request.post('/api/auth/login', { data: mrn ? { role: 'patient', mrn } : { role: 'admin' } })
  expect(answer.ok()).toBe(true)
}

// Every test starts signed in as the admin, and fails on any browser console error
export const test = base.extend({
  page: async ({ page }, run) => {
    const errors = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(String(error)))
    await signIn(page)
    await run(page)
    expect(errors).toEqual([])
  },
})

export { expect }

export const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
