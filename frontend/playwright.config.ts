import { defineConfig, devices } from '@playwright/test'

const port = Number(process.env.E2E_PORT ?? 8123)

export default defineConfig({
  testDir: './e2e',
  use: { baseURL: `http://127.0.0.1:${port}` },
  projects: [
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
  ],
  webServer: {
    // Builds the frontend and starts the FastAPI app, which serves it.
    command: `npm run build && cd .. && PORT=${port} uv run audio-translator`,
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
})
