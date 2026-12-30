import { expect, test } from '@playwright/test'

test('the app serves the frontend and reports health', async ({ page, request }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Audio Translator' })).toBeVisible()
  // without a Session (the web app just started) the Listener page says so (PROJ-5, AK-44)
  await expect(page.getByText(/The Session hasn't started yet|Die Session hat noch nicht begonnen/)).toBeVisible()

  const health = await request.get('/health')
  expect(health.ok()).toBe(true)
  expect(await health.json()).toEqual({ status: 'ok' })
})
