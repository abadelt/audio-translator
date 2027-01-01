/**
 * PROJ-6 Operator view with the Mistral engines against the simulated Mistral service
 * (desktop project): cloud notice, start check, original audio, cost tile and budget cap.
 */
import AxeBuilder from '@axe-core/playwright'
import { type ChildProcess, spawn } from 'node:child_process'
import { join } from 'node:path'
import { expect, type Page, test } from '@playwright/test'
import { AppStack, PASSWORD } from './support/app.ts'
import { freePort, REPO } from './support/stack.ts'

let app: AppStack
let sim: ChildProcess | null = null
let control = ''

test.describe.configure({ mode: 'serial' })
test.use({ viewport: { width: 1280, height: 720 } })

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

function mistralConfig(name: string, cap: number): string {
  return `# ${name}
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: ${JSON.stringify(join(REPO, 'samples/mistral-de/speech-de.wav'))}}
timeouts: {stage_timeout_s: 4.0}
budget: {cap_eur: ${cap}}
engines:
  vad: {engine: silero}
  recognition: {engine: mistral}
  translation: {engine: mistral}
  synthesis: {engine: mistral}
records: {dir: {records}}
`
}

async function fault(path: string, body: unknown, method = 'POST'): Promise<void> {
  const r = await fetch(`${control}${path}`, { method, body: JSON.stringify(body ?? {}) })
  if (!r.ok) throw new Error(`sim control ${path}: ${r.status}`)
}

test.beforeAll(async () => {
  const port = await freePort()
  const controlPort = await freePort()
  sim = spawn('uv', ['run', '--frozen', 'audio-translator', 'mistral-sim', '--port', String(port), '--control-port', String(controlPort)], {
    cwd: REPO,
    stdio: 'ignore',
    detached: true,
  })
  control = `http://127.0.0.1:${controlPort}`
  for (let i = 0; i < 300; i++) {
    try {
      if ((await fetch(`${control}/_sim/state`)).ok) break
    } catch {
      // not yet
    }
    await sleep(100)
  }
  app = await AppStack.start(
    { AT_MISTRAL_ENDPOINT: `http://127.0.0.1:${port}`, MISTRAL_API_KEY: 'sim-key' },
    { 'mistral.yaml': mistralConfig('mistral', 10), 'mistral-budget.yaml': mistralConfig('mistral-budget', 0.0003) },
  )
})

test.afterAll(() => {
  app?.stop()
  if (sim?.pid && sim.exitCode === null) {
    try {
      process.kill(-sim.pid, 'SIGKILL')
    } catch {
      sim.kill('SIGKILL')
    }
  }
})

test.afterEach(async () => {
  await fault('/_sim/faults', {}, 'DELETE')
  const op = await app.operator()
  const state = await (await op.get('/api/operator/state')).json()
  if (state.phase === 'running') {
    await op.post('/api/operator/stop', { data: {} })
    await expect.poll(async () => (await (await op.get('/api/operator/state')).json()).phase, { timeout: 30_000 }).toBe('ended')
  }
  await op.dispose()
})

async function login(page: Page): Promise<void> {
  await page.goto(`${app.url}/operator`)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByRole('button', { name: 'Log out' })).toBeVisible()
}

async function axe(page: Page): Promise<void> {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
  expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([])
}

test('AK-13: a cloud config says that audio and text go to Mistral (EU); a fake config does not', async ({ page }) => {
  await login(page)
  await page.getByRole('radio', { name: /talk/ }).check()
  await expect(page.getByTestId('cloud-notice')).toHaveCount(0)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await expect(page.getByTestId('cloud-notice')).toContainText('Audio and text are sent to Mistral (EU) for processing')
  await expect(page.getByTestId('cloud-notice')).toContainText('€10.00')
  await axe(page)
})

test('AK-15, AK-25: start check, then the Session runs with the cost tile', async ({ page }) => {
  await login(page)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running', { timeout: 15_000 })
  await expect(page.getByTestId('cost-total')).toContainText('of €10.00')
  await expect(page.getByTestId('cost-level')).toContainText('✓')
  await expect.poll(async () => (await page.getByTestId('cost-total').textContent()) ?? '', { timeout: 10_000 }).not.toMatch(/^\s*€0\.00 /)
  await axe(page)
})

test('AK-16: a refused key stops the start and names service, cause and remedy', async ({ page }) => {
  await fault('/_sim/faults', { service: 'all', mode: 'bad_key' })
  await login(page)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  const problems = page.getByTestId('start-problems')
  await expect(problems).toContainText('invalid API key', { timeout: 15_000 })
  await expect(problems).toContainText('Mistral translation')
  await expect(problems).toContainText('MISTRAL_API_KEY')
  await expect(page.getByTestId('try-again')).toHaveCount(0)
  await expect(page.getByTestId('phase')).not.toHaveText('Running')
  expect(await page.content()).not.toContain('sim-key')
  await axe(page)
})

test('AK-17, AK-18, AK-19: offline → Try again / Start with original audio → back to translation', async ({ page }) => {
  await fault('/_sim/offline', { offline: true })
  await login(page)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('try-again')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByTestId('start-original')).toBeVisible()
  await expect(page.getByTestId('start-error')).toContainText('No connection to Mistral')
  await axe(page)
  await page.getByTestId('start-original').click()
  await expect(page.getByTestId('phase')).toHaveText('Running', { timeout: 15_000 })
  await expect(page.getByTestId('passthrough-info')).toBeVisible({ timeout: 5000 })
  await fault('/_sim/offline', { offline: false })
  await expect(page.getByTestId('passthrough-info')).toHaveCount(0, { timeout: 20_000 })
})

test('EC-11: Stop during the start check cancels the start at once; a new start works', async ({ page }) => {
  await fault('/_sim/faults', { service: 'all', mode: 'hang' })
  await login(page)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('checking')).toBeVisible({ timeout: 5000 })
  const stop = page.getByTestId('cancel-start')
  await expect(stop).toBeEnabled()
  await axe(page)
  await stop.click()
  await expect(page.getByTestId('checking')).toHaveCount(0, { timeout: 2000 })
  await expect(page.getByTestId('start-error')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Start session' })).toBeEnabled({ timeout: 2000 })
  await fault('/_sim/faults', {}, 'DELETE')
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running', { timeout: 15_000 })
})

test('AK-17: a Mistral service that does not answer counts as no connection', async ({ page }) => {
  await fault('/_sim/faults', { service: 'all', mode: 'hang' })
  await login(page)
  await page.getByRole('radio', { name: /^mistral German/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('try-again')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByTestId('start-original')).toBeVisible()
  await expect(page.getByTestId('start-error')).toContainText('No connection to Mistral')
  await expect(page.getByTestId('start-problems')).not.toContainText('Error')
})

test('AK-28, AK-29, AK-30: budget cap reached → Passthrough; continue raises the cap', async ({ page }) => {
  await login(page)
  await page.getByRole('radio', { name: /mistral-budget/ }).check()
  await page.getByRole('button', { name: 'Start session' }).click()
  await expect(page.getByTestId('phase')).toHaveText('Running', { timeout: 15_000 })
  await expect(page.getByTestId('cost-level')).toContainText('Budget cap reached', { timeout: 20_000 })
  await expect(page.getByTestId('passthrough-info')).toContainText('Budget cap reached')
  const button = page.getByTestId('extend-budget')
  await expect(button).toHaveText('Continue for another €0.0003')
  await button.click()
  await expect(page.getByTestId('cost-total')).toContainText('of €0.0006', { timeout: 5000 })
  await axe(page)
})
