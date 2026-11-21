// Full-stack browser tests (tests/e2e): starts the local sandbox through
// scripts/local.py (Redis in Docker, Celery worker, FastAPI, Nuxt, OAuth fixture).
// Run with: npm run test:e2e (or make test-e2e). Specs that mock the API live in
// tests/e2e-mocked and run with playwright.mocked.config.ts.
import { defineConfig, devices } from '@playwright/test'

const baseURL = process.env.KANCHI_E2E_BASE_URL || 'http://127.0.0.1:13010'
const useChrome = process.env.KANCHI_E2E_BROWSER === 'chrome'

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  use: { baseURL, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [{
    name: useChrome ? 'chrome' : 'chromium',
    use: { ...devices['Desktop Chrome'], ...(useChrome ? { channel: 'chrome' } : {}) },
  }],
  webServer: {
    command: 'python3 ../scripts/local.py serve --e2e --no-bootstrap',
    url: `${baseURL}/ui/login`,
    reuseExistingServer: false,
    timeout: 180_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 15_000 },
  },
})
