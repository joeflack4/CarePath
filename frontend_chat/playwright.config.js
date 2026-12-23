import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.BASE_URL || 'http://localhost:8080'
const password = process.env.GATE_PASSWORD?.trim() // Set for staging, which asks for it. See docs/deploy-cloudrun.md

// Staging is across the internet, so give it more time. A test that passes only the second time is reported as flaky
const staging = password && {
  retries: 1,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  maxFailures: 5, // Something bigger is wrong then, and the deploys behind this one wait
}

export default defineConfig({
  testDir: './tests',
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? 'list' : undefined,
  ...staging,
  use: {
    ...devices['Desktop Chrome'],
    baseURL,
    trace: 'retain-on-failure',
    ...(password && {
      // Only for this address: the tests also load pages from elsewhere. For page.request; tests/fixtures.js does it for pages
      httpCredentials: { username: 'carepath', password, origin: new URL(baseURL).origin, send: 'always' },
      video: 'retain-on-failure',
      screenshot: 'only-on-failure',
    }),
  },
})
