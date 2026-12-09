import { execFileSync } from 'node:child_process'
import { defineConfig, devices } from '@playwright/test'

// Browser tests with the API mocked: each spec in tests/e2e-mocked answers
// every /api request with page.route, so no backend, broker or Docker is
// needed. Playwright starts its own Nuxt dev server on a free port with its
// own build directory, so it does not collide with `npm run dev` or `make local`.
// Run with: npm run test:e2e:mocked

function freePort(): string {
  const script = 'const s = require("node:net").createServer();'
    + 's.listen(0, "127.0.0.1", () => { process.stdout.write(String(s.address().port)); s.close() })'
  return execFileSync(process.execPath, ['-e', script]).toString().trim()
}

// Playwright evaluates this file again in every worker; workers inherit the
// port the first evaluation picked through the environment.
process.env.KANCHI_E2E_MOCKED_PORT ||= freePort()
const port = process.env.KANCHI_E2E_MOCKED_PORT
const baseURL = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: './tests/e2e-mocked',
  outputDir: './test-results/e2e-mocked',
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  use: { baseURL, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `npx nuxt dev --host 127.0.0.1 --port ${port}`,
    url: `${baseURL}/`,
    env: {
      KANCHI_LOCAL_BUILD_DIR: '.nuxt-local/e2e-mocked',
      // Without a backend URL there is no dev proxy; the specs answer /api themselves.
      KANCHI_LOCAL_BACKEND_URL: '',
      NUXT_APP_BASE_URL: '/',
    },
    reuseExistingServer: false,
    timeout: 120_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 10_000 },
  },
})
