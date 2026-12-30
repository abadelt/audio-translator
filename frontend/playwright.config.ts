import { defineConfig, devices } from '@playwright/test'

const port = Number(process.env.E2E_PORT ?? 8123)

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  // Listener tests start their own LiveKit server and Session (e2e/support/stack.ts)
  workers: process.env.CI ? 2 : undefined,
  use: { baseURL: `http://127.0.0.1:${port}` },
  projects: [
    { name: 'mobile', use: { ...devices['Pixel 7'] }, testMatch: ['smoke.spec.ts', 'listener*.spec.ts'] },
    {
      name: 'desktop',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
      testMatch: ['smoke.spec.ts', 'qr.spec.ts', 'operator*.spec.ts'],
    },
  ],
  webServer: {
    // Builds the frontend and starts the FastAPI app, which serves it.
    command: `npm run build && cd .. && PORT=${port} uv run audio-translator`,
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
})
