/** Helpers for the Listener page in e2e tests. */
import { expect, type Page } from '@playwright/test'

export async function status(page: Page): Promise<string | null> {
  return page.locator('[data-status]').getAttribute('data-status', { timeout: 200 }).catch(() => null)
}

/** Wait until the status pill shows `wanted`; returns the milliseconds it took. */
export async function waitForStatus(page: Page, wanted: string, timeoutMs: number): Promise<number> {
  const start = Date.now()
  await expect(page.locator(`[data-status="${wanted}"]`)).toBeVisible({ timeout: timeoutMs })
  return Date.now() - start
}

/** Peak level (0..1) of what the audio element plays, measured over `ms` in the page. */
export async function peakLevel(page: Page, ms = 600): Promise<number> {
  return page.evaluate(async (duration) => {
    const audio = document.querySelector('audio')
    const stream = audio?.srcObject
    if (!(stream instanceof MediaStream) || stream.getAudioTracks().length === 0) return 0
    const w = window as unknown as { __probe?: { ctx: AudioContext; an: AnalyserNode; stream: MediaStream } }
    if (!w.__probe || w.__probe.stream !== stream) {
      const ctx = new AudioContext()
      const an = ctx.createAnalyser()
      ctx.createMediaStreamSource(stream).connect(an)
      w.__probe = { ctx, an, stream }
    }
    const buffer = new Float32Array(2048)
    let peak = 0
    const end = performance.now() + duration
    while (performance.now() < end) {
      w.__probe.an.getFloatTimeDomainData(buffer)
      for (const v of buffer) peak = Math.max(peak, Math.abs(v))
      await new Promise((r) => setTimeout(r, 40))
    }
    return peak
  }, ms)
}

export async function openChannel(page: Page, url: string, channel = 'English'): Promise<void> {
  await page.goto(url)
  await page.getByRole('button', { name: new RegExp(channel) }).click()
}
