/** PROJ-4: Passthrough, LiveKit outage and the end of the Session as seen on the page. */
import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { openChannel, status, waitForStatus } from './support/page.ts'
import { Stack } from './support/stack.ts'

test.use({ locale: 'de-DE' })

test('AK-24: Passthrough shows "Originalton" within 2 s and returns to Live within 2 s', async ({ page }) => {
  test.setTimeout(90_000)
  const stack = await Stack.start({ outage: [4, 12] })
  try {
    await openChannel(page, stack.url)
    await page.getByRole('button', { name: 'Übersetzung hören' }).click()
    await waitForStatus(page, 'live', 3000)
    await waitForStatus(page, 'original', 40_000)
    const shown = Date.now()
    const started = stack.session.logAt('passthrough started')
    expect(started).toBeDefined()
    expect(shown - started!).toBeLessThanOrEqual(2000)
    await expect(page.getByText('Die Übersetzung ist unterbrochen. Es läuft der Originalton.', { exact: true })).toBeVisible()
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
    expect(axe.violations).toEqual([])
    await waitForStatus(page, 'live', 40_000)
    const back = Date.now()
    const returned = stack.session.logAt('translation back')
    expect(returned).toBeDefined()
    expect(back - returned!).toBeLessThanOrEqual(2000)
  } finally {
    stack.stop()
  }
})

test('AK-25: a Listener who joins during Passthrough sees "Originalton" from the start', async ({ page }) => {
  const stack = await Stack.start({ extra: 'passthrough: {simulated_triggers: [{at_s: 0.2, reason: test}]}' })
  try {
    await expect.poll(() => stack.session.logAt('passthrough started'), { timeout: 10_000 }).toBeDefined()
    await openChannel(page, stack.url)
    const seen = new Set<string>()
    await page.getByRole('button', { name: 'Übersetzung hören' }).click()
    const end = Date.now() + 4000
    while (Date.now() < end) {
      const s = await status(page)
      if (s) seen.add(s)
      await page.waitForTimeout(25)
    }
    expect(seen.has('original')).toBe(true)
    expect(seen.has('live')).toBe(false)
  } finally {
    stack.stop()
  }
})

test('AK-27, AK-29: LiveKit fails → "Verbindung verloren", back → Live without a tap', async ({ page }) => {
  test.setTimeout(60_000)
  const stack = await Stack.start()
  try {
    await openChannel(page, stack.url)
    await page.getByRole('button', { name: 'Übersetzung hören' }).click()
    await waitForStatus(page, 'live', 3000)
    stack.livekit.kill()
    expect(await waitForStatus(page, 'lost', 5000)).toBeLessThanOrEqual(5000)
    await page.waitForTimeout(2000)
    await stack.livekit.start()
    expect(await waitForStatus(page, 'live', 15_000)).toBeLessThanOrEqual(15_000)
    await expect(page.getByRole('button', { name: 'Übersetzung stoppen' })).toBeVisible()
  } finally {
    stack.stop()
  }
})

test('EC-4: stopping during a lost connection stops the retries; nothing starts by itself', async ({ page }) => {
  test.setTimeout(60_000)
  const stack = await Stack.start()
  try {
    await openChannel(page, stack.url)
    await page.getByRole('button', { name: 'Übersetzung hören' }).click()
    await waitForStatus(page, 'live', 3000)
    stack.livekit.kill()
    await waitForStatus(page, 'lost', 5000)
    await page.getByRole('button', { name: 'Übersetzung stoppen' }).click()
    await stack.livekit.start()
    await page.waitForTimeout(8000)
    expect(await status(page)).toBeNull()
    await expect(page.getByRole('button', { name: 'Übersetzung hören' })).toBeVisible()
    expect(await page.evaluate(() => document.querySelector('audio')!.paused)).toBe(true)
  } finally {
    stack.stop()
  }
})

test('AK-30: Ctrl+C → "Die Session ist beendet" within 5 s', async ({ page }) => {
  const stack = await Stack.start()
  try {
    await openChannel(page, stack.url)
    await page.getByRole('button', { name: 'Übersetzung hören' }).click()
    await waitForStatus(page, 'live', 3000)
    const stopped = Date.now()
    stack.session.interrupt()
    await expect(page.getByRole('heading', { name: 'Die Session ist beendet' })).toBeVisible({ timeout: 5000 })
    expect(Date.now() - stopped).toBeLessThanOrEqual(5000)
    await expect(page.getByText('Verbindung verloren')).toHaveCount(0)
    expect(await stack.session.exited).toBe(0)
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
    expect(axe.violations).toEqual([])
  } finally {
    stack.stop()
  }
})
