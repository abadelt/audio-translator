/** PROJ-4 QR page (desktop project): projected at 1920×1080 or printed on A4. */
import AxeBuilder from '@axe-core/playwright'
import { expect, type Locator, test } from '@playwright/test'
import jsQRModule from 'jsqr'
import { PNG } from 'pngjs'
import { Stack } from './support/stack.ts'

// jsqr is CommonJS: its default export is the function itself
const jsQR = (jsQRModule as unknown as { default: typeof jsQRModule.default }).default

const WIFI = { ssid: 'Gäste;WLAN "Saal 1"', password: 'p@ss:w,rd\\x;' }

async function readQr(image: Locator): Promise<string> {
  const png = PNG.sync.read(await image.screenshot())
  const code = jsQR(new Uint8ClampedArray(png.data), png.width, png.height)
  expect(code, 'QR code readable').not.toBeNull()
  return code!.data
}

function unescapeWifi(text: string): Record<string, string> {
  expect(text.startsWith('WIFI:') && text.endsWith(';;')).toBe(true)
  const fields: Record<string, string> = {}
  let key = ''
  let current = ''
  let escaped = false
  for (const char of text.slice(5, -1)) {
    if (escaped) {
      current += char
      escaped = false
    } else if (char === '\\') escaped = true
    else if (char === ':' && !key) {
      key = current
      current = ''
    } else if (char === ';') {
      fields[key] = current
      key = ''
      current = ''
    } else current += char
  }
  return fields
}

async function fitsWithoutScrolling(page: import('@playwright/test').Page): Promise<void> {
  const size = await page.evaluate(() => ({
    sh: document.documentElement.scrollHeight,
    sw: document.documentElement.scrollWidth,
    h: window.innerHeight,
    w: window.innerWidth,
  }))
  expect(size.sh).toBeLessThanOrEqual(size.h)
  expect(size.sw).toBeLessThanOrEqual(size.w)
}

function pdfPages(pdf: Buffer): number {
  return (pdf.toString('latin1').match(/\/Type\s*\/Page[^s]/g) ?? []).length
}

test.describe('with Wi-Fi', () => {
  let stack: Stack
  test.beforeAll(async () => {
    stack = await Stack.start({ wifi: WIFI })
  })
  test.afterAll(() => stack?.stop())

  test('AK-10, AK-11, AK-14: Wi-Fi first, then the page; both codes read correctly', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto(new URL('/qr', stack.url).href)
    const wifi = page.getByRole('region', { name: /WLAN verbinden/ })
    const listen = page.getByRole('region', { name: /Seite öffnen/ })
    await expect(wifi).toContainText('1')
    await expect(listen).toContainText('2')
    await expect(wifi).toContainText(WIFI.ssid)
    await expect(wifi).toContainText(WIFI.password)
    await expect(listen).toContainText(stack.url)
    await expect(page.getByText('Mit der Kamera den QR-Code scannen.')).toBeVisible()
    await expect(page.getByText('Scan the QR code with your camera.')).toBeVisible()

    expect(await readQr(listen.getByRole('img'))).toBe(stack.url)
    const fields = unescapeWifi(await readQr(wifi.getByRole('img')))
    expect(fields).toEqual({ T: 'WPA', S: WIFI.ssid, P: WIFI.password })

    const [wifiBox, listenBox] = [await wifi.boundingBox(), await listen.boundingBox()]
    expect(wifiBox!.x).toBeLessThan(listenBox!.x) // step 1 comes first
    const qrBox = await listen.getByRole('img').boundingBox()
    expect(qrBox!.width).toBeGreaterThanOrEqual(400) // large
    await page.screenshot({ path: test.info().outputPath('qr-1920.png') })
  })

  test('AK-13: fits 1920×1080 and one A4 page; dark codes on a light background', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto(new URL('/qr', stack.url).href)
    await expect(page.getByRole('img').first()).toBeVisible()
    await fitsWithoutScrolling(page)
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(bg).toBe('rgb(255, 255, 255)')
    const svg = await (await page.request.get(new URL('/api/qr/listener.svg', stack.url).href)).text()
    expect(svg).toContain('fill="#fff"')
    expect(svg).toContain('stroke="#000"')
    const pdf = await page.pdf({ format: 'A4', printBackground: true })
    expect(pdfPages(pdf)).toBe(1)
  })

  test('AK-22: QR page without WCAG 2.2 AA violations', async ({ page }) => {
    await page.goto(new URL('/qr', stack.url).href)
    await expect(page.getByRole('img').first()).toBeVisible()
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
    expect(axe.violations).toEqual([])
  })
})

test.describe('without Wi-Fi', () => {
  let stack: Stack
  test.beforeAll(async () => {
    stack = await Stack.start()
  })
  test.afterAll(() => stack?.stop())

  test('AK-12, AK-13: no Wi-Fi section; fits 1920×1080 and A4', async ({ page }) => {
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto(new URL('/qr', stack.url).href)
    const listen = page.getByRole('region', { name: /Seite öffnen/ })
    await expect(listen).toBeVisible()
    await expect(page.getByRole('region', { name: /WLAN/ })).toHaveCount(0)
    await expect(page.getByText('Passwort')).toHaveCount(0)
    expect(await readQr(listen.getByRole('img'))).toBe(stack.url)
    await fitsWithoutScrolling(page)
    expect(pdfPages(await page.pdf({ format: 'A4', printBackground: true }))).toBe(1)
    await page.screenshot({ path: test.info().outputPath('qr-nowifi-1920.png') })
  })
})
