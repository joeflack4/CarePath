import { expect, test as base } from '@playwright/test'

// Every test fails on any browser console error
export const test = base.extend({
  page: async ({ page }, run) => {
    const errors = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(String(error)))
    await run(page)
    expect(errors).toEqual([])
  },
})

export { expect }

export const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
