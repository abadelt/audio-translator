import { expect, test } from '@playwright/test'

test('the app serves the frontend and reports health', async ({ page, request }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Audio Translator' })).toBeVisible()
  // without a running Session (the `serve` command) the Listener page says so
  await expect(page.getByText(/No Session is running|Gerade läuft keine Session/)).toBeVisible()

  const health = await request.get('/health')
  expect(health.ok()).toBe(true)
  expect(await health.json()).toEqual({ status: 'ok' })
})
