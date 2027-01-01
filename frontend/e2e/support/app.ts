/**
 * The web app (PROJ-5) with a real LiveKit server, simulated recording devices and its own
 * config folder, for e2e tests. Every app uses its own free ports.
 */
import { type ChildProcess, spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { type APIRequestContext, request } from '@playwright/test'
import { freePort, LiveKit, REPO } from './stack.ts'

export const PASSWORD = 'e2e-operator-password'

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

function sessionConfig(name: string, records: string, extra = ''): string {
  return `# ${name}
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: ${JSON.stringify(join(REPO, 'samples/demo-de/audio.wav'))}}
timeouts: {stage_timeout_s: 4.0}
engines:
  recognition: {engine: fake, script: ${JSON.stringify(join(REPO, 'samples/demo-de/script.yaml'))}}
  translation: {engine: fake, wordlist: ${JSON.stringify(join(REPO, 'samples/wordlist-de-en.yaml'))}}
  synthesis: {engine: fake, chars_per_second: 14}
records: {dir: ${JSON.stringify(records)}}
${extra}
`
}

export class AppStack {
  livekit = new LiveKit()
  proc: ChildProcess | null = null
  url = ''
  dir = ''
  output = ''

  /** ``configs``: more Session configs (file name → YAML; ``{records}`` is the records folder). */
  static async start(env: Record<string, string> = {}, configs: Record<string, string> = {}): Promise<AppStack> {
    const app = new AppStack()
    await app.livekit.start()
    const port = await freePort()
    app.dir = mkdtempSync(join(tmpdir(), 'at-e2e-app-'))
    const configDir = join(app.dir, 'configs')
    const records = join(app.dir, 'records')
    mkdirSync(configDir)
    for (const [name, text] of Object.entries(configs)) {
      writeFileSync(join(configDir, name), text.replaceAll('{records}', JSON.stringify(records)))
    }
    const wav = JSON.stringify(join(REPO, 'samples/demo-de/audio.wav'))
    writeFileSync(join(configDir, 'talk.yaml'), sessionConfig('talk', records, 'listeners: {enabled: true}'))
    writeFileSync(
      join(configDir, 'microphone.yaml'),
      sessionConfig('microphone', records, 'listeners: {enabled: true}').replace(
        /input: .*/,
        'input: {type: device, device: Demo microphone}',
      ),
    )
    writeFileSync(
      join(configDir, 'mixer.yaml'),
      sessionConfig('mixer', records).replace(/input: .*/, 'input: {type: device, device: USB Mixer}'),
    )
    writeFileSync(join(configDir, 'broken.yaml'), 'session: {source_language: de, target_language: de}\n')
    writeFileSync(join(configDir, 'livekit.yaml'), 'port: 7880\n')
    const devices = join(app.dir, 'devices.yaml')
    writeFileSync(
      devices,
      `devices:
  - {name: Demo microphone, file: ${wav}}
  - {name: Silent input, signal: silence}
  - {name: Loud input, signal: tone, level_dbfs: 0}
`,
    )
    app.proc = spawn('uv', ['run', '--frozen', 'audio-translator'], {
      cwd: REPO,
      env: {
        ...process.env,
        ...app.livekit.env(),
        PORT: String(port),
        AT_ADDRESS: 'localhost',
        AT_CONFIG_DIR: configDir,
        AT_SIMULATED_DEVICES: devices,
        OPERATOR_PASSWORD: PASSWORD,
        SESSION_SECRET: 'e2e-secret-for-the-login-cookie',
        ...env,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
      detached: true, // own process group: stop() ends uv and the app together
    })
    app.proc.stdout?.setEncoding('utf8').on('data', (c: string) => (app.output += c))
    app.proc.stderr?.setEncoding('utf8').on('data', (c: string) => (app.output += c))
    app.url = `http://localhost:${port}`
    for (let i = 0; i < 300; i++) {
      try {
        if ((await fetch(`${app.url}/health`)).ok) return app
      } catch {
        // not yet
      }
      if (app.proc.exitCode !== null) throw new Error(`app ended: ${app.output}`)
      await sleep(100)
    }
    throw new Error(`app did not start: ${app.output}`)
  }

  /** An Operator logged in through the API (from this machine). */
  async operator(): Promise<APIRequestContext> {
    const ctx = await request.newContext({
      baseURL: this.url,
      extraHTTPHeaders: { 'X-Operator-Request': '1' },
    })
    const r = await ctx.post('/api/operator/login', { data: { password: PASSWORD } })
    if (!r.ok()) throw new Error(`login failed: ${r.status()}`)
    return ctx
  }

  /** Ctrl+C on the app (its process group, like a terminal); resolves with the exit code. */
  async interrupt(): Promise<number | null> {
    const proc = this.proc
    if (!proc || proc.exitCode !== null) return proc?.exitCode ?? null
    const exited = new Promise<number | null>((ok) => proc.once('exit', (code) => ok(code)))
    process.kill(-proc.pid!, 'SIGINT')
    return exited
  }

  stop(): void {
    const proc = this.proc
    if (proc && proc.exitCode === null && proc.pid) {
      try {
        process.kill(-proc.pid, 'SIGKILL')
      } catch {
        proc.kill('SIGKILL')
      }
    }
    this.livekit.kill()
  }
}
