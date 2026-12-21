import { expect, test as base } from '@playwright/test'

export { expect }

// A page that fails the test on any browser console error
export const test = base.extend({
  page: async ({ page }, provide) => {
    const errors = []
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    page.on('pageerror', (error) => errors.push(String(error)))
    await provide(page)
    expect(errors).toEqual([])
  },
})

/** How far the page runs off the side of the screen, in pixels */
export const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
