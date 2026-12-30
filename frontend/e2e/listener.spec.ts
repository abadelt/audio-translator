/**
 * PROJ-4 Listener page against a real Session and LiveKit server (mobile project).
 * One Session for the whole file; tests that break things live in listener-outage.spec.ts.
 */
import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { openChannel, peakLevel, status, waitForStatus } from './support/page.ts'
import { Stack } from './support/stack.ts'

let stack: Stack

test.describe.configure({ mode: 'serial' })
test.use({ locale: 'de-DE' })

test.beforeAll(async () => {
  stack = await Stack.start()
})

test.afterAll(() => stack?.stop())

test('AK-15: channel list without login, name in its own language and code', async ({ page }) => {
  await page.goto(stack.url)
  await expect(page.getByRole('heading', { name: 'Sprache wählen' })).toBeVisible()
  const item = page.getByRole('button', { name: /English/ })
  await expect(item).toBeVisible()
  await expect(item).toContainText('EN')
  await expect(page.getByRole('button')).toHaveCount(1)
})

test('AK-16, AK-19: listening screen with headphone hint, no sound yet, no language switch', async ({ page }) => {
  await openChannel(page, stack.url)
  await expect(page.getByRole('heading', { name: 'English' })).toBeVisible()
  await expect(page.getByText('Bitte Kopfhörer benutzen.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Übersetzung hören' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Sprache wechseln' })).toHaveCount(0)
  expect(await status(page)).toBeNull()
  expect(await page.evaluate(() => document.querySelector('audio')?.paused ?? true)).toBe(true)
})

test('AK-17, AK-18: start → Live within 3 s with sound, stop → silent within 0.5 s, restart live', async ({ page }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  expect(await waitForStatus(page, 'live', 3000)).toBeLessThanOrEqual(3000)
  await expect(page.getByRole('button', { name: 'Übersetzung stoppen' })).toBeVisible()
  let peak = 0
  for (let i = 0; i < 15 && peak < 0.05; i++) peak = Math.max(peak, await peakLevel(page))
  expect(peak).toBeGreaterThan(0.05)

  const stopped = Date.now()
  await page.getByRole('button', { name: 'Übersetzung stoppen' }).click()
  await expect
    .poll(() => page.evaluate(() => {
      const a = document.querySelector('audio')
      return !!a && a.paused && a.srcObject === null
    }), { timeout: 500, intervals: [25] })
    .toBe(true)
  expect(Date.now() - stopped).toBeLessThanOrEqual(600)
  await expect(page.getByRole('button', { name: 'Übersetzung hören' })).toBeVisible()
  expect(await status(page)).toBeNull()

  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
})

test('AK-21: usable on 360×640 without scrolling, buttons at least 56 px high', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 640 })
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  for (const locator of [
    page.getByRole('heading', { name: 'English' }),
    page.locator('[data-status]'),
    page.getByRole('button', { name: 'Übersetzung stoppen' }),
  ]) {
    await expect(locator).toBeInViewport({ ratio: 1 })
  }
  const heights = await page.getByRole('button').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height))
  for (const h of heights) expect(h).toBeGreaterThanOrEqual(56)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await page.screenshot({ path: test.info().outputPath('listening-360.png') })
})

test('AK-22: no WCAG 2.2 AA violations; status has icon and text and is announced', async ({ page }) => {
  const axe = () =>
    new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
  await page.goto(stack.url)
  await expect(page.getByRole('button', { name: /English/ })).toBeVisible()
  expect((await axe()).violations).toEqual([])

  await page.getByRole('button', { name: /English/ }).click()
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  expect((await axe()).violations).toEqual([])

  const region = page.getByRole('status')
  await expect(region).toHaveAttribute('aria-live', 'polite')
  await expect(region).toContainText('Status: Live')
  const pill = page.locator('[data-status="live"]')
  await expect(pill.locator('svg')).toHaveCount(1)
  await expect(pill).toHaveText('Live')
})

test('AK-23, EC-2: in Speaker pauses the status stays Live', async ({ page }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  let quiet = 0
  for (let i = 0; i < 40 && quiet < 2; i++) {
    const level = await peakLevel(page, 300)
    expect(await status(page)).toBe('live')
    if (level < 0.01) quiet += 1
  }
  expect(quiet).toBeGreaterThanOrEqual(2) // heard silence (a pause) while Live
})

test('AK-26: never Live while the browser pauses the audio; it plays on by itself', async ({ page }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  // a phone call or another app pauses the audio element
  const samples = await page.evaluate(async () => {
    const audio = document.querySelector('audio')!
    const seen: Array<[boolean, string | null]> = []
    const look = () => seen.push([audio.paused, document.querySelector('[data-status]')?.getAttribute('data-status') ?? null])
    audio.pause()
    // what the Listener sees: the state at every rendered frame
    const end = performance.now() + 2000
    while (performance.now() < end) {
      await new Promise((r) => requestAnimationFrame(r))
      look()
    }
    return seen
  })
  for (const [paused, shown] of samples) if (paused) expect(shown).not.toBe('live')
  await waitForStatus(page, 'live', 3000)
})

test('AK-26: if the browser refuses to play on, the page offers "Übersetzung hören" again', async ({ page }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  await page.evaluate(() => {
    HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('blocked', 'NotAllowedError'))
    document.querySelector('audio')!.pause()
  })
  await expect(page.getByRole('button', { name: 'Übersetzung hören' })).toBeVisible({ timeout: 2000 })
  expect(await status(page)).toBeNull()
})

test('AK-27: network gone → "Verbindung verloren" within 5 s, back to Live without a tap', async ({ page, context }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  await context.setOffline(true)
  expect(await waitForStatus(page, 'lost', 5000)).toBeLessThanOrEqual(5000)
  await expect(page.getByText('Verbindung verloren', { exact: true })).toBeVisible()
  await context.setOffline(false)
  expect(await waitForStatus(page, 'live', 10000)).toBeLessThanOrEqual(10000)
})

test('EC-3: reloading lands in the channel list; a tap is needed to start', async ({ page }) => {
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Sprache wählen' })).toBeVisible()
  expect(await page.evaluate(() => document.querySelector('audio'))).toBeNull()
})

test('AK-35: no cookies, nothing loaded from the internet', async ({ page, context }) => {
  const hosts = new Set<string>()
  page.on('request', (r) => hosts.add(new URL(r.url()).hostname))
  page.on('websocket', (ws) => hosts.add(new URL(ws.url()).hostname))
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  expect([...hosts]).toEqual(['localhost'])
  expect(await context.cookies()).toEqual([])
  expect(await page.evaluate(() => document.cookie)).toBe('')
})

test('AK-35: the browser uses no STUN or TURN servers outside the venue network', async ({ page }) => {
  // Record every ICE configuration the page hands to the browser's WebRTC stack.
  await page.addInitScript(() => {
    const seen: unknown[] = []
    ;(window as unknown as { __iceConfigs: unknown[] }).__iceConfigs = seen
    const Native = window.RTCPeerConnection
    class Recording extends Native {
      constructor(config?: RTCConfiguration) {
        seen.push(config?.iceServers ?? null)
        super(config)
        seen.push(this.getConfiguration().iceServers ?? null)
      }
      setConfiguration(config?: RTCConfiguration): void {
        seen.push(config?.iceServers ?? null)
        super.setConfiguration(config)
      }
    }
    window.RTCPeerConnection = Recording
  })
  await openChannel(page, stack.url)
  await page.getByRole('button', { name: 'Übersetzung hören' }).click()
  await waitForStatus(page, 'live', 3000)
  const configs = await page.evaluate(() => (window as unknown as { __iceConfigs: unknown[] }).__iceConfigs)
  expect(configs.length).toBeGreaterThan(0)
  // null means "not given": the browser then uses no ICE servers at all
  for (const servers of configs) expect(servers ?? []).toEqual([])
})

test.describe('language of the page (AK-20)', () => {
  for (const [locale, heading, start] of [
    ['de-DE', 'Sprache wählen', 'Übersetzung hören'],
    ['en-US', 'Choose your language', 'Start listening'],
    ['fr-FR', 'Choose your language', 'Start listening'],
  ]) {
    test.describe(locale, () => {
      test.use({ locale })
      test(`${locale} → ${heading}`, async ({ page }) => {
        await page.goto(stack.url)
        await expect(page.getByRole('heading', { name: heading })).toBeVisible()
        await expect(page.locator('html')).toHaveAttribute('lang', locale.slice(0, 2) === 'de' ? 'de' : 'en')
        await page.getByRole('button', { name: /English/ }).click()
        await expect(page.getByRole('button', { name: start })).toBeVisible()
      })
    })
  }
})

test('AK-19: with several channels "Sprache wechseln" is a second, less prominent button', async ({ page }) => {
  await page.route('**/api/session', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    body.channels.push({ id: 'de', name: 'Deutsch', code: 'DE' })
    await route.fulfill({ response, json: body })
  })
  await page.goto(stack.url)
  await expect(page.getByRole('button', { name: /Deutsch/ })).toBeVisible()
  await page.getByRole('button', { name: /English/ }).click()
  const change = page.getByRole('button', { name: 'Sprache wechseln' })
  const main = page.getByRole('button', { name: 'Übersetzung hören' })
  await expect(change).toBeVisible()
  const [mainBox, changeBox] = [await main.boundingBox(), await change.boundingBox()]
  expect(changeBox!.y).toBeGreaterThan(mainBox!.y)
  const bg = await change.evaluate((e) => getComputedStyle(e).backgroundColor)
  expect(bg).toBe('rgba(0, 0, 0, 0)')
  await change.click()
  await expect(page.getByRole('heading', { name: 'Sprache wählen' })).toBeVisible()
})

test('EC-6: a browser without the audio technology gets a clear message', async ({ page }) => {
  await page.addInitScript(() => {
    // simulate a browser without WebRTC
    for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) {
      Object.defineProperty(window, name, { value: undefined, configurable: true, writable: true })
    }
  })
  await page.goto(stack.url)
  await expect(page.getByRole('alert')).toContainText('Dieser Browser kann den Ton nicht abspielen')
})
