/** HTTP API of the running Session (served by the `session` command, PROJ-4). */
export interface Channel {
  id: string
  name: string
  code: string
}

export interface SessionInfo {
  state: string
  channels: Channel[]
  livekit_url: string
}

export interface TokenInfo {
  token: string
  livekit_url: string
}

export interface Wifi {
  ssid: string
  password: string | null
  security: string
}

export interface QrInfo {
  listener_url: string
  wifi: Wifi | null
}

export class NoSessionError extends Error {}

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: 'no-store', credentials: 'omit', ...init })
  if (response.status === 404) throw new NoSessionError(url)
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`)
  return (await response.json()) as T
}

export function fetchSession(): Promise<SessionInfo> {
  return getJson<SessionInfo>('/api/session')
}

export function fetchToken(channel: string): Promise<TokenInfo> {
  return getJson<TokenInfo>('/api/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ channel }),
  })
}

export function fetchQr(): Promise<QrInfo> {
  return getJson<QrInfo>('/api/qr')
}
