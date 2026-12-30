/**
 * How the Listener page follows Sessions (PROJ-5, AK-44 to AK-47): what to show after the page
 * asked the app for the current Session. Pure, so it is tested without a browser.
 */
import type { Channel, SessionInfo } from '../lib/api'

export type View =
  | { kind: 'loading' }
  | { kind: 'unsupported' }
  | { kind: 'no-session' }
  | { kind: 'failed' }
  | { kind: 'list'; session: SessionInfo }
  | { kind: 'listening'; session: SessionInfo; channel: Channel }
  | { kind: 'ended' }

/** Ask again this often while nobody listens (AK-45, AK-46: at most 5 s). */
export const POLL_MS = 3000

/**
 * The next view, given the current one, the channel the Listener chose last (if any) and the
 * app's answer (`null`: no Session, e.g. 404 from the `session` command before it runs).
 */
export function follow(view: View, chosen: string | null, info: SessionInfo | null): View {
  const state = info?.state ?? 'waiting'
  if (state !== 'running' || !info) {
    if (view.kind === 'listening' || view.kind === 'list' || view.kind === 'ended') {
      return { kind: 'ended' }
    }
    return state === 'ended' ? { kind: 'ended' } : { kind: 'no-session' }
  }
  const same = (s: SessionInfo) => s.session_id === info.session_id
  if (view.kind === 'listening' && same(view.session)) return view
  if (view.kind === 'list' && same(view.session)) return view
  const channel = chosen ? info.channels.find((c) => c.id === chosen) : undefined
  // a new Session with the channel chosen before: the listening screen, sound only after a tap
  if (channel && (view.kind === 'ended' || view.kind === 'listening')) {
    return { kind: 'listening', session: info, channel }
  }
  return { kind: 'list', session: info }
}
