/** Status of the listening screen, derived from what the page observes (AK-17 to AK-30). */
export type Status = 'idle' | 'connecting' | 'live' | 'original' | 'lost' | 'ended'

export interface Snapshot {
  /** The Listener tapped "Start listening" and has not stopped. */
  listening: boolean
  /** The Session told the page that it ended. */
  ended: boolean
  /** Connected to LiveKit (not reconnecting). */
  connected: boolean
  /** The channel's audio track is subscribed. */
  hasTrack: boolean
  /** Audio packets keep arriving (the Session sends silence in pauses, too). */
  flowing: boolean
  /** The audio element is playing (not paused by the browser). */
  playing: boolean
  /** The Language Channel is in Passthrough. */
  passthrough: boolean
  /** The connection broke or a connection attempt failed since the last start. */
  failed: boolean
}

export function deriveStatus(s: Snapshot): Status {
  if (s.ended) return 'ended'
  if (!s.listening) return 'idle'
  const receiving = s.connected && s.hasTrack && s.flowing
  if (!receiving) return s.failed ? 'lost' : 'connecting'
  // never "Live" while the playback is paused (AK-26)
  if (!s.playing) return 'connecting'
  return s.passthrough ? 'original' : 'live'
}

export const initialSnapshot: Snapshot = {
  listening: false,
  ended: false,
  connected: false,
  hasTrack: false,
  flowing: false,
  playing: false,
  passthrough: false,
  failed: false,
}
