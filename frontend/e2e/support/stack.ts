/**
 * Real LiveKit server + `audio-translator session` with Listener delivery, for e2e tests (PROJ-4).
 * Every stack uses its own free ports, so tests can run in parallel.
 */
import { type ChildProcess, spawn } from 'node:child_process'
import { existsSync, mkdtempSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { delimiter, join, resolve } from 'node:path'

export const REPO = resolve(import.meta.dirname, '..', '..', '..')

/** `livekit-server` from the PATH (macOS: Homebrew), like scripts/fetch-livekit-server.sh. */
function onPath(): string | undefined {
  return (process.env.PATH ?? '')
    .split(delimiter)
    .filter((dir) => !!dir)
    .map((dir) => join(dir, 'livekit-server'))
    .find((p) => existsSync(p))
}

export function livekitBinary(): string {
  const candidates = [
    process.env.LIVEKIT_SERVER_BIN,
    join(REPO, '.cache', 'livekit-server', '1.14.1', 'livekit-server'),
    onPath(),
  ].filter((p): p is string => !!p)
  const found = candidates.find((p) => existsSync(p))
  if (!found) {
    const hint =
      process.platform === 'darwin'
        ? 'install it with: brew install livekit'
        : 'run scripts/fetch-livekit-server.sh'
    throw new Error(`LiveKit server binary missing: ${hint}`)
  }
  return found
}

export async function freePort(): Promise<number> {
  return new Promise((ok, fail) => {
    const server = createServer()
    server.once('error', fail)
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      const port = typeof address === 'object' && address ? address.port : 0
      server.close(() => ok(port))
    })
  })
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export class LiveKit {
  port = 0
  private tcpPort = 0
  private udpStart = 40000 + Math.floor(Math.random() * 380) * 50
  private proc: ChildProcess | null = null

  async start(): Promise<void> {
    if (!this.port) {
      this.port = await freePort()
      this.tcpPort = await freePort()
    }
    this.proc = spawn(
      livekitBinary(),
      [
        '--dev',
        '--bind',
        '127.0.0.1',
        '--port',
        String(this.port),
        '--rtc.tcp_port',
        String(this.tcpPort),
        '--rtc.port_range_start',
        String(this.udpStart),
        '--rtc.port_range_end',
        String(this.udpStart + 40),
      ],
      { stdio: 'ignore' },
    )
    for (let i = 0; i < 150; i++) {
      try {
        if ((await fetch(`http://127.0.0.1:${this.port}/`)).ok) return
      } catch {
        // not yet
      }
      await sleep(100)
    }
    throw new Error('LiveKit did not start')
  }

  /** A crash (SIGKILL), not a graceful drain. */
  kill(): void {
    this.proc?.kill('SIGKILL')
    this.proc = null
  }

  env(): Record<string, string> {
    return {
      LIVEKIT_URL: `ws://localhost:${this.port}`,
      LIVEKIT_API_KEY: 'devkey',
      LIVEKIT_API_SECRET: 'secret',
    }
  }
}

export interface LogLine {
  at: number
  entry: Record<string, unknown>
}

export class SessionProcess {
  proc: ChildProcess
  stdout = ''
  logs: LogLine[] = []
  exited: Promise<number | null>

  constructor(config: string, env: Record<string, string>) {
    this.proc = spawn('uv', ['run', '--frozen', 'audio-translator', 'session', '--config', config], {
      cwd: REPO,
      env: { ...process.env, ...env },
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    this.proc.stdout?.setEncoding('utf8').on('data', (chunk: string) => (this.stdout += chunk))
    let rest = ''
    this.proc.stderr?.setEncoding('utf8').on('data', (chunk: string) => {
      rest += chunk
      const lines = rest.split('\n')
      rest = lines.pop() ?? ''
      for (const line of lines) {
        if (!line.startsWith('{')) continue
        try {
          this.logs.push({ at: Date.now(), entry: JSON.parse(line) })
        } catch {
          // not a log line
        }
      }
    })
    this.exited = new Promise((ok) => this.proc.once('exit', (code) => ok(code)))
  }

  async ready(): Promise<string> {
    for (let i = 0; i < 400; i++) {
      const m = this.stdout.match(/Listener page: (http:\/\/\S+)/)
      if (m) return m[1]
      if (this.proc.exitCode !== null) throw new Error(`session ended: ${this.stdout}`)
      await sleep(50)
    }
    throw new Error(`session did not start: ${this.stdout}`)
  }

  logAt(msg: string): number | undefined {
    return this.logs.find((l) => l.entry.msg === msg)?.at
  }

  /** Ctrl+C */
  interrupt(): void {
    this.proc.kill('SIGINT')
  }

  kill(): void {
    if (this.proc.exitCode === null) this.proc.kill('SIGKILL')
  }
}

export interface StackOptions {
  /** Extra YAML lines appended to the Session config (e.g. passthrough, wifi). */
  extra?: string
  /** Translation outage in this Session time window (seconds): Passthrough and return. */
  outage?: [number, number]
  wifi?: { ssid: string; password: string }
}

export class Stack {
  livekit = new LiveKit()
  session!: SessionProcess
  url = ''

  static async start(options: StackOptions = {}): Promise<Stack> {
    const stack = new Stack()
    await stack.livekit.start()
    const port = await freePort()
    const dir = mkdtempSync(join(tmpdir(), 'at-e2e-'))
    const outage = options.outage
      ? `, fail_from_s: ${options.outage[0]}, fail_until_s: ${options.outage[1]}`
      : ''
    const wifi = options.wifi
      ? `\n  wifi: {ssid: ${JSON.stringify(options.wifi.ssid)}, password: ${JSON.stringify(options.wifi.password)}}`
      : ''
    const config = `
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: ${JSON.stringify(join(REPO, 'samples/demo-de/audio.wav'))}}
timeouts: {stage_timeout_s: 4.0}
engines:
  recognition: {engine: fake, script: ${JSON.stringify(join(REPO, 'samples/demo-de/script.yaml'))}}
  translation: {engine: fake, wordlist: ${JSON.stringify(join(REPO, 'samples/wordlist-de-en.yaml'))}${outage}}
  synthesis: {engine: fake, chars_per_second: 14}
records: {dir: ${JSON.stringify(join(dir, 'records'))}}
listeners:
  enabled: true
  address: localhost
  port: ${port}${wifi}
${options.extra ?? ''}
`
    const file = join(dir, 'session.yaml')
    writeFileSync(file, config)
    stack.session = new SessionProcess(file, stack.livekit.env())
    stack.url = await stack.session.ready()
    return stack
  }

  stop(): void {
    this.session?.kill()
    this.livekit.kill()
  }
}
