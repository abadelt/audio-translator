/**
 * PROJ-5 Operator view (desktop project, 1280×720) against the web app with a real LiveKit
 * server, simulated recording devices and fake engines. One app for the whole file.
 */
import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, test } from '@playwright/test'
import { AppStack, PASSWORD } from './support/app.ts'

let app: AppStack

test.describe.configure({ mode: 'serial' })
test.use({ viewport: { width: 1280, height: 720 } })

test.beforeAll(async () => {
  app = await AppStack.start()
})

test.afterAll(() => app?.stop())

async function login(page: Page): Promise<void> {
  await page.goto(`${app.url}/operator`)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByRole('button', { name: 'Log out' })).toBeVisible()
  await expect(page.getByTestId('phase')).toBeVisible()
}

async function axe(page: Page): Promise<void> {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([])
}

async function stopIfRunning(): Promise<void> {
  const op = await app.operator()
  const state = await (await op.get('/api/operator/state')).json()
  if (state.phase === 'running') {
    await op.post('/api/operator/stop', { data: {} })
    await expect.poll(async () => (await (await op.get('/api/operator/state')).json()).phase, { timeout: 20_000 }).toBe('ended')
  }
  await op.dispose()
}

test('AK-9, AK-49, AK-50: login page first, accessible, English, nothing from the internet', async ({ page }) => {
  const foreign: string[] = []
  page.on('request', (r) => {
    if (!r.url().startsWith(app.url)) foreign.push(r.url())
  })
  await page.goto(`${app.url}/operator`)
  await expect(page.getByRole('heading', { name: 'Audio Translator · Operator' })).toBeVisible()
  await expect(page.getByLabel('Password')).toBeVisible()
  await expect(page.getByText('Session configs')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.lang)).toBe('en')
  await axe(page)
  expect(foreign).toEqual([])
})

test('AK-11: wrong password gives a message without hints', async ({ page }) => {
  await page.goto(`${app.url}/operator`)
  await page.getByLabel('Password').fill('not-the-password')
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByRole('alert')).toHaveText('Wrong password.')
})

test('AK-10, AK-15, AK-16, AK-18: login, config list with reasons, other YAML hidden', async ({ page }) => {
  await login(page)
  await expect(page.getByRole('heading', { name: 'Session configs' })).toBeVisible()
  const configs = page.getByRole('radio')
  await expect(page.getByRole('radio', { name: /talk/ })).toBeVisible()
  await expect(page.getByRole('radio', { name: /microphone/ })).toBeVisible()
  await expect(page.getByRole('radio', { name: /broken/ })).toBeDisabled()
  await expect(page.getByText('Cannot start:')).toBeVisible()
  await expect(page.getByText(/session.target_language/)).toBeVisible()
  await expect(page.getByText('livekit', { exact: true })).toHaveCount(0)
  expect(await configs.count()).toBeGreaterThanOrEqual(4)
  await page.reload() // the login stays (cookie)
  await expect(page.getByRole('heading', { name: 'Session configs' })).toBeVisible()
  await axe(page)
})

test('AK-19, AK-20, AK-21, AK-22, AK-23: input choice, not connected, level, file name', async ({ page }) => {
  await login(page)
  await page.getByRole('radio', { name: /talk/ }).check()
  await expect(page.getByTestId('input-file')).toHaveText('audio.wav')
  await page.getByRole('radio', { name: /mixer/ }).check()
  await expect(page.getByTestId('not-connected')).toBeVisible()
  await expect(page.getByRole('combobox', { name: 'Input for the next Session' })).toHaveValue('config')
  await expect(page.getByRole('option', { name: /USB Mixer \(not connected\)/ })).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Start session' })).toBeDisabled()
  await page.getByRole('combobox', { name: 'Input for the next Session' }).selectOption('Loud input')
  await expect(page.getByRole('meter', { name: /Level of Loud input/ })).toBeVisible()
  await expect(page.getByTestId('too-loud')).toBeVisible({ timeout: 2000 })
  await expect(page.getByRole('button', { name: 'Start session' })).toBeEnabled()
  await page.getByRole('combobox', { name: 'Input for the next Session' }).selectOption('Silent input')
  await expect(page.getByTestId('no-signal')).toBeVisible({ timeout: 8000 })
  await axe(page)
})

test('AK-24, AK-36, AK-48, AK-49: start, tiles, all visible at 1280×720 without scrolling', async ({ page }) => {
  await login(page)
  await page.getByRole('radio', { name: /microphone/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running', { timeout: 10_000 })
  const header = page.getByTestId('session-state')
  await expect(header).toContainText('microphone')
  await expect(header).toContainText('German → English')
  for (const tile of ['input', 'vad', 'recognition', 'translation', 'synthesis', 'delivery', 'channel']) {
    await expect(page.locator(`[data-tile="${tile}"]`)).toBeInViewport({ ratio: 1 })
  }
  await expect(page.getByRole('button', { name: 'Stop session' })).toBeInViewport({ ratio: 1 })
  await expect(page.getByRole('radio', { name: /English/ })).toBeAttached()
  await expect(page.locator('fieldset.switch')).toBeInViewport({ ratio: 1 })
  const size = await page.evaluate(() => [document.documentElement.scrollHeight, window.innerHeight])
  expect(size[0]).toBeLessThanOrEqual(size[1])
  await expect(page.getByTestId('delivery-state')).toHaveText('OK', { timeout: 6000 })
  await expect(page.getByTestId('lag-last')).toContainText(' s', { timeout: 15_000 })
  await axe(page)
})

test('AK-27, AK-30: a second view follows the language switch within 2 s', async ({ page, browser }) => {
  await login(page)
  const other = await browser.newPage({ viewport: { width: 1280, height: 720 } })
  await login(other)
  await expect(other.getByTestId('phase')).toHaveText('Running')
  await page.getByRole('radio', { name: /English/ }).check()
  await expect(other.locator('.segment.active')).toContainText('English', { timeout: 2500 })
  await expect(other.getByTestId('channel-state')).toHaveText('Original audio', { timeout: 10_000 })
  await expect(page.getByTestId('original-button')).toBeDisabled() // EC-16
  await other.getByRole('radio', { name: /German/ }).check()
  await expect(page.locator('.segment.active')).toContainText('German', { timeout: 2500 })
  await expect(page.getByTestId('channel-state')).toHaveText('Live', { timeout: 3000 })
  await other.close()
})

test('AK-53, AK-55: play original audio by hand, then resume', async ({ page }) => {
  await login(page)
  await page.getByRole('button', { name: 'Play original audio' }).click()
  await expect(page.getByTestId('channel-state')).toHaveText('Passthrough', { timeout: 2000 })
  await expect(page.getByTestId('passthrough-info')).toContainText('operator: Operator')
  await expect(page.getByRole('button', { name: 'Resume translation' })).toBeVisible()
  await page.getByRole('button', { name: 'Resume translation' }).click()
  await expect(page.getByTestId('passthrough-info')).toContainText('Returning to translation', { timeout: 2000 })
  await expect(page.getByRole('button', { name: 'Play original audio' })).toBeVisible()
})

test('AK-43: the view shows a lost connection, locks the buttons and recovers', async ({ page }) => {
  await login(page)
  await expect(page.getByTestId('phase')).toHaveText('Running')
  await page.route('**/api/operator/**', (route) => route.abort())
  await expect(page.getByTestId('connection-lost')).toBeVisible({ timeout: 7000 })
  await expect(page.getByRole('button', { name: 'Stop session' })).toBeDisabled()
  await expect(page.getByText('Values may be out of date').first()).toBeVisible()
  await page.unroute('**/api/operator/**')
  await expect(page.getByTestId('connection-lost')).toHaveCount(0, { timeout: 4000 })
  await expect(page.getByRole('button', { name: 'Stop session' })).toBeEnabled()
})

test('EC-3: the login ends during a Session; the Session runs on and the view asks again', async ({ page, context }) => {
  await login(page)
  await expect(page.getByTestId('phase')).toHaveText('Running')
  await context.clearCookies() // as if the 12 hours were over
  await expect(page.getByLabel('Password')).toBeVisible({ timeout: 5000 })
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running')
})

test('AK-26, AK-28: stop asks in the page; Cancel keeps it; confirm ends with a summary', async ({ page }) => {
  page.on('dialog', () => {
    throw new Error('no browser dialog expected')
  })
  await login(page)
  await page.getByRole('button', { name: 'Stop session' }).click()
  await expect(page.getByText('Stop the Session for all Listeners?')).toBeVisible()
  await page.getByRole('button', { name: 'Cancel' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running')
  await page.getByRole('button', { name: 'Stop session' }).click()
  await page.getByRole('group').getByRole('button', { name: 'Stop session' }).click()
  const summary = page.getByTestId('summary')
  await expect(summary).toBeVisible({ timeout: 20_000 })
  await expect(summary).toContainText('Stopped by the Operator')
  for (const label of ['Duration', 'Segments', 'Spoken', 'Failed', 'Passthrough', 'Time in Passthrough', 'Lag median', 'Lag 95th percentile', 'Records']) {
    await expect(summary.getByText(label, { exact: true })).toBeVisible()
  }
  await page.reload()
  await expect(page.getByTestId('summary')).toBeVisible() // stays until the next start
  await axe(page)
})

test('AK-50: follows the dark mode of the system', async ({ browser }) => {
  const ctx = await browser.newContext({ colorScheme: 'dark', viewport: { width: 1280, height: 720 } })
  const page = await ctx.newPage()
  await page.goto(`${app.url}/operator`)
  const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
  expect(bg).toBe('rgb(26, 29, 36)')
  await ctx.close()
})

test('AK-11: five wrong passwords lock the login for 30 s and show the wait', async ({ page }) => {
  await stopIfRunning()
  await page.goto(`${app.url}/operator`)
  // logged out page: the cookie of this context is fresh
  for (let i = 0; i < 5; i++) {
    await page.getByLabel('Password').fill(`wrong-${i}`)
    await page.getByRole('button', { name: 'Log in' }).click()
    await expect(page.getByRole('alert')).not.toHaveText('')
  }
  await expect(page.getByRole('alert')).toContainText(/Please wait (29|30) s/)
  await expect(page.getByLabel('Password')).toBeDisabled()
})
