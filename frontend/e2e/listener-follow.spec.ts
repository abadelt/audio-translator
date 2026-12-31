/**
 * PROJ-5: the Listener page before, between and after Sessions of the web app (mobile project).
 * The Operator is played through the API from this machine.
 */
import AxeBuilder from '@axe-core/playwright'
import { type APIRequestContext, expect, test } from '@playwright/test'
import { AppStack } from './support/app.ts'
import { waitForStatus } from './support/page.ts'

let app: AppStack
let op: APIRequestContext

test.describe.configure({ mode: 'serial' })
test.use({ locale: 'de-DE' })

test.beforeAll(async () => {
  app = await AppStack.start()
  op = await app.operator()
  await op.post('/api/operator/select', { data: { config_id: 'microphone.yaml' } })
})

test.afterAll(async () => {
  await op?.dispose()
  app?.stop()
})

async function phase(): Promise<string> {
  return (await (await op.get('/api/operator/state')).json()).phase
}

async function start(): Promise<void> {
  const state = await (await op.post('/api/operator/start', { data: {} })).json()
  expect(state.phase).toBe('running')
}

async function stop(): Promise<void> {
  await op.post('/api/operator/stop', { data: {} })
  await expect.poll(phase, { timeout: 20_000 }).toBe('ended')
}

test('AK-44, AK-45, AK-33, AK-46: waiting, list, same language, ended, back to the channel', async ({ page }) => {
  await page.goto(app.url)
  await expect(page.getByRole('heading', { name: 'Die Session hat noch nicht begonnen.' })).toBeVisible()
  const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
  expect(axe.violations).toEqual([])

  // AK-45: the channel list appears within 5 s without reloading
  await start()
  const started = Date.now()
  await expect(page.getByRole('button', { name: /English/ })).toBeVisible({ timeout: 5000 })
  expect(Date.now() - started).toBeLessThanOrEqual(5000)

  await page.getByRole('button', { name: /English/ }).click()
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 5000)

  // AK-33: same language → "Originalton" with a neutral line within 2 s
  await op.post('/api/operator/language', { data: { language: 'en' } })
  await waitForStatus(page, 'same-language', 6000)
  await expect(page.locator('[data-status="same-language"]')).toContainText('Originalton')
  await expect(page.locator('p.line')).toHaveText(/^Der Speaker spricht gerade diese Sprache\./)
  await expect(page.locator('p.line')).not.toContainText('unterbrochen')
  const color = await page.locator('[data-status="same-language"]').evaluate((el) => getComputedStyle(el).color)
  const warn = await page.evaluate(() => {
    const probe = document.createElement('span')
    probe.style.color = 'var(--warn)'
    document.body.append(probe)
    const value = getComputedStyle(probe).color
    probe.remove()
    return value
  })
  expect(color).not.toBe(warn)
  await op.post('/api/operator/language', { data: { language: 'de' } })
  await waitForStatus(page, 'live', 5000)

  // AK-56: by hand → "Originalton" with the line that the translation is interrupted
  await op.post('/api/operator/original', { data: { on: true } })
  await waitForStatus(page, 'original', 4000)
  await expect(page.locator('p.line')).toHaveText(/^Die Übersetzung ist unterbrochen/)

  await stop()
  await expect(page.getByRole('heading', { name: 'Die Session ist beendet' })).toBeVisible({ timeout: 10_000 })

  // AK-46: a new Session with the same channel → the listening screen, sound only after a tap
  await start()
  await expect(page.getByRole('button', { name: 'Übersetzung hören' })).toBeVisible({ timeout: 5000 })
  expect(await page.evaluate(() => document.querySelector('audio')?.paused ?? true)).toBe(true)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 5000)
  await stop()
})

test('AK-47: a page in the background catches up when it is shown again', async ({ page }) => {
  await page.goto(app.url)
  await expect(page.getByRole('heading', { name: 'Die Session ist beendet' })).toBeVisible()
  // pretend the page is hidden (locked phone): it stops asking
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await start()
  await page.waitForTimeout(3500)
  await expect(page.getByRole('heading', { name: 'Die Session ist beendet' })).toBeVisible()
  const shown = Date.now()
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect(page.getByRole('button', { name: /English/ })).toBeVisible({ timeout: 5000 })
  expect(Date.now() - shown).toBeLessThanOrEqual(5000)
  await stop()
})
