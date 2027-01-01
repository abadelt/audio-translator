/** HTTP API of the Operator view (PROJ-5). Every change carries the header the app requires (AK-13). */

export interface Issue {
  field: string
  reason: string
}

export interface ConfigItem {
  id: string
  name: string
  source_language: string | null
  target_language: string | null
  input: { kind: string | null; label: string | null; device: string | null }
  delivery: boolean
  cloud: boolean
  budget_eur: number | null
  valid: boolean
  issues: Issue[]
  notes: string[]
}

export interface ConfigListing {
  folder: string
  problem: string | null
  configs: ConfigItem[]
}

export interface Inputs {
  selected: string
  config_input: { kind: string | null; label: string | null; connected: boolean } | null
  devices: string[]
  problem: string | null
  simulated: boolean
}

export interface Level {
  source: 'session' | 'preview' | 'file' | 'none'
  file?: string
  device?: string | null
  name?: string
  connected?: boolean
  problem?: string | null
  dbfs?: number | null
  no_signal?: boolean
  too_loud?: boolean
}

export interface StageState {
  state: 'OK' | 'Degraded' | 'Failed'
  reason: string | null
  calls: number
}

export interface Period {
  stage: string
  reason: string
  reasons: { stage: string; reason: string }[]
  start_s: number
  duration_s: number
  returning: boolean
  streak: number
  needed: number
}

export interface ChannelState {
  mode: 'live' | 'passthrough' | 'original'
  operator_hold: boolean
  source_language: string
  same_language: boolean
  period?: Period
  last_s: number | null
  level: 'normal' | 'warning' | 'critical' | null
  median_s: number | null
  p95_s: number | null
  history: [number, number][]
  window_s: number
  language: string
}

export interface CostState {
  total_eur: number
  cap_eur: number
  step_eur: number
  share: number
  level: 'normal' | 'warning' | 'reached'
  stages: Record<string, number>
  extensions: number
}

export interface CostRecord {
  estimated_total_eur: number
  stages_eur: Record<string, number>
  cap_eur: number
  initial_cap_eur: number
  cap_extensions: { at_s: number; at: string; amount_eur: number; cap_eur: number; spent_eur: number }[]
}

export interface ServiceProblem {
  stage: string
  service: string
  cause: string
  remedy: string
  kind: 'setup' | 'unreachable'
}

export interface RunningSession {
  id: string
  config: string
  config_id: string
  source_language: string
  target_language: string
  languages: string[]
  current_language: string
  duration_s: number
  records: string
  input: { name: string; dbfs: number | null; no_signal: boolean; too_loud: boolean }
  stages: Record<'vad' | 'recognition' | 'translation' | 'synthesis', StageState>
  delivery: { state: 'OK' | 'Failed' | 'Off' | 'Starting'; listeners: number | null; reason: string | null }
  channel: ChannelState
  costs: CostState | null
}

export interface Summary {
  session_id: string
  config: string
  input: string
  status: string
  kind: string
  error: string | null
  input_lost: boolean
  ended_at: string
  duration_s: number
  segments: number
  spoken: number
  failed: number
  passthrough: number
  passthrough_s: number
  lag_median_s: number | null
  lag_p95_s: number | null
  records: string
  costs: CostRecord | null
}

export type Phase = 'idle' | 'starting' | 'running' | 'stopping' | 'ended'

export interface OperatorState {
  version: number
  phase: Phase
  selection: { config_id: string | null; input: string; language: string | null }
  selected: {
    name: string
    languages: string[]
    source_language: string
    target_language: string
    cloud: boolean
    budget_eur: number | null
  } | null
  start_error: { message: string; issues: Issue[]; problems: ServiceProblem[]; offline: boolean } | null
  checking: boolean
  summary: Summary | null
  listener_url: string | null
  qr_url: string | null
  address_problem: string | null
  session: RunningSession | null
}

export interface AuthStatus {
  locked: string[]
  logged_in: boolean
  retry_after_s: number
  remote: boolean
}

export class HttpError extends Error {
  status: number
  body: unknown
  constructor(status: number, body: unknown, message: string) {
    super(message)
    this.status = status
    this.body = body
  }
}

const TIMEOUT_MS = 4000

async function call<T>(method: string, path: string, body?: unknown, timeoutMs = TIMEOUT_MS): Promise<T> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetch(`/api/operator/${path}`, {
      method,
      cache: 'no-store',
      credentials: 'same-origin',
      signal: controller.signal,
      headers: {
        'X-Operator-Request': '1',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
    const text = await response.text()
    let data: unknown = null
    try {
      data = text ? JSON.parse(text) : null
    } catch {
      data = text
    }
    if (!response.ok) {
      const detail = (data as { detail?: unknown } | null)?.detail
      const message = typeof detail === 'string' ? detail : `HTTP ${response.status}`
      throw new HttpError(response.status, data, message)
    }
    return data as T
  } finally {
    clearTimeout(timer)
  }
}

export const api = {
  status: () => call<AuthStatus>('GET', 'status'),
  login: (password: string) => call<{ ok: boolean }>('POST', 'login', { password }),
  logout: () => call<{ ok: boolean }>('POST', 'logout', {}),
  state: () => call<OperatorState>('GET', 'state'),
  configs: () => call<ConfigListing>('GET', 'configs'),
  inputs: () => call<Inputs>('GET', 'inputs'),
  level: () => call<Level>('GET', 'level', undefined, 1500),
  select: (config_id: string) => call<OperatorState>('POST', 'select', { config_id }),
  input: (input: string) => call<OperatorState>('POST', 'input', { input }),
  language: (language: string) => call<OperatorState>('POST', 'language', { language }),
  start: (original = false) => call<OperatorState>('POST', 'start', { original }, 45000),
  budget: (cap_eur: number) => call<OperatorState>('POST', 'budget', { cap_eur }),
  stop: () => call<OperatorState>('POST', 'stop', {}),
  original: (on: boolean) => call<OperatorState>('POST', 'original', { on }),
}
