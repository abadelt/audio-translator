/**
 * The Listener's connection to the Language Channel over LiveKit.
 *
 * Listen only: the page subscribes to the channel's audio track of the Session's publisher and
 * never sends anything. The publisher's attributes carry the state (`session`: running/ended,
 * `channel.<id>`: live/passthrough). After a break the page tries again on its own every 2 s
 * until the Listener stops (AK-27, AK-29, EC-4).
 */
import {
  DisconnectReason,
  type Participant,
  type RemoteParticipant,
  type RemoteTrack,
  type RemoteTrackPublication,
  Room,
  RoomEvent,
  Track,
} from 'livekit-client'
import { fetchToken, NoSessionError } from '../lib/api'
import { initialSnapshot, type Snapshot } from './status'

export const PUBLISHER = 'audio-translator'
const RETRY_MS = 2000
const WATCH_MS = 1000
/** No packets for this long: the connection counts as lost (AK-27: at most 5 s). */
const STALL_MS = 2000
/** No packets for this long although LiveKit reports "connected": connect anew. */
const RECONNECT_AFTER_MS = 8000
/**
 * No STUN or TURN servers (AK-35): LiveKit offers public ones (Google, Twilio) by default, which
 * would show a Listener's public IP address to third parties. In the venue network the phone
 * reaches the server directly over its host candidate, so none are needed.
 */
const RTC_CONFIG: RTCConfiguration = { iceServers: [] }

export class ListenerConnection {
  private snap: Snapshot = { ...initialSnapshot }
  private room: Room | null = null
  private track: RemoteTrack | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private watchTimer: ReturnType<typeof setInterval> | null = null
  private lastPackets = -1
  private lastPacketAt = 0
  private generation = 0
  private readonly channel: string
  private readonly audio: HTMLAudioElement
  private readonly onChange: (snap: Snapshot) => void

  constructor(channel: string, audio: HTMLAudioElement, onChange: (snap: Snapshot) => void) {
    this.channel = channel
    this.audio = audio
    this.onChange = onChange
    audio.addEventListener('playing', this.onPlaying)
    audio.addEventListener('play', this.onPlaying)
    audio.addEventListener('pause', this.onPause)
    window.addEventListener('offline', this.onOffline)
  }

  get snapshot(): Snapshot {
    return this.snap
  }

  private update(patch: Partial<Snapshot>): void {
    const next = { ...this.snap, ...patch }
    // "playing" is what the audio element says, never a guess (AK-26)
    next.playing = next.listening && !this.audio.paused && this.audio.srcObject !== null
    this.snap = next
    this.onChange(this.snap)
  }

  /** Must run inside the tap on "Start listening": browsers allow audio only then. */
  start(): void {
    if (this.snap.ended) return
    this.generation += 1
    this.update({ ...initialSnapshot, listening: true })
    try {
      this.audio.srcObject = new MediaStream()
      this.audio.muted = false
      this.audio.play().catch(() => {})
    } catch {
      // unlocking is best effort; attaching the track plays it later
    }
    void this.connect(this.generation)
  }

  /** Silence at once, then leave (AK-18). A new start begins at the live position. */
  stop(): void {
    this.generation += 1
    this.clearTimers()
    this.audio.pause()
    this.audio.srcObject = null
    this.track = null
    const room = this.room
    this.room = null
    if (room) void room.disconnect()
    this.update({ ...initialSnapshot, ended: this.snap.ended })
  }

  dispose(): void {
    this.stop()
    this.audio.removeEventListener('playing', this.onPlaying)
    this.audio.removeEventListener('play', this.onPlaying)
    this.audio.removeEventListener('pause', this.onPause)
    window.removeEventListener('offline', this.onOffline)
  }

  private clearTimers(): void {
    if (this.retryTimer !== null) clearTimeout(this.retryTimer)
    if (this.watchTimer !== null) clearInterval(this.watchTimer)
    this.retryTimer = null
    this.watchTimer = null
  }

  private retryLater(generation: number): void {
    if (generation !== this.generation || !this.snap.listening || this.snap.ended) return
    if (this.retryTimer !== null) clearTimeout(this.retryTimer)
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null
      void this.connect(generation)
    }, RETRY_MS)
  }

  private async connect(generation: number): Promise<void> {
    const stale = () => generation !== this.generation || !this.snap.listening
    let room: Room | null = null
    try {
      const { token, livekit_url } = await fetchToken(this.channel)
      if (stale()) return
      room = new Room({ adaptiveStream: false, dynacast: false, webAudioMix: false })
      this.room = room
      this.wire(room, generation)
      await room.connect(livekit_url, token, { autoSubscribe: false, rtcConfig: RTC_CONFIG })
      if (stale()) {
        void room.disconnect()
        return
      }
      void room.startAudio().catch(() => {})
      this.update({ connected: true })
      for (const participant of room.remoteParticipants.values()) this.onParticipant(participant)
      this.startWatch(generation)
    } catch (error) {
      if (room) void room.disconnect()
      if (stale()) return
      if (this.room === room) this.room = null
      if (error instanceof NoSessionError) {
        // the page outlived its Session (rare: the end attribute was missed)
      }
      this.update({ connected: false, hasTrack: false, failed: true })
      this.retryLater(generation)
    }
  }

  private wire(room: Room, generation: number): void {
    const current = () => generation === this.generation && this.room === room
    room
      .on(RoomEvent.Reconnecting, () => {
        if (current()) this.update({ connected: false, failed: true })
      })
      .on(RoomEvent.Reconnected, () => {
        if (current()) this.update({ connected: true })
      })
      .on(RoomEvent.Disconnected, (reason?: DisconnectReason) => {
        if (!current()) return
        this.room = null
        this.track = null
        if (reason === DisconnectReason.ROOM_DELETED) {
          this.end()
          return
        }
        this.update({ connected: false, hasTrack: false, failed: true })
        this.retryLater(generation)
      })
      .on(RoomEvent.ParticipantConnected, (p: RemoteParticipant) => {
        if (current()) this.onParticipant(p)
      })
      .on(RoomEvent.ParticipantAttributesChanged, (_changed: Record<string, string>, p: Participant) => {
        if (current() && p.identity === PUBLISHER) this.readAttributes(p.attributes)
      })
      .on(RoomEvent.ParticipantDisconnected, (p: RemoteParticipant) => {
        if (!current() || p.identity !== PUBLISHER) return
        if (p.attributes.session === 'ended') this.end()
        else this.update({ hasTrack: false, failed: true })
      })
      .on(RoomEvent.TrackPublished, (pub: RemoteTrackPublication, p: RemoteParticipant) => {
        if (current()) this.subscribe(pub, p)
      })
      .on(RoomEvent.TrackSubscribed, (track: RemoteTrack, pub: RemoteTrackPublication) => {
        if (current() && pub.trackName === this.channel && track.kind === Track.Kind.Audio) {
          this.attach(track)
        }
      })
      .on(RoomEvent.TrackUnsubscribed, (_track: RemoteTrack, pub: RemoteTrackPublication) => {
        if (current() && pub.trackName === this.channel) {
          this.track = null
          this.update({ hasTrack: false })
        }
      })
  }

  private onParticipant(p: RemoteParticipant): void {
    if (p.identity !== PUBLISHER) return
    this.readAttributes(p.attributes)
    for (const pub of p.trackPublications.values()) this.subscribe(pub, p)
  }

  private subscribe(pub: RemoteTrackPublication, p: RemoteParticipant): void {
    if (p.identity === PUBLISHER && pub.trackName === this.channel && !pub.isSubscribed) {
      pub.setSubscribed(true)
    }
  }

  private readAttributes(attributes: Readonly<Record<string, string>>): void {
    if (attributes.session === 'ended') {
      this.end()
      return
    }
    const mode = attributes[`channel.${this.channel}`]
    this.update({ passthrough: mode === 'passthrough', sameLanguage: mode === 'original' })
  }

  private attach(track: RemoteTrack): void {
    this.track = track
    this.lastPackets = -1
    this.lastPacketAt = Date.now()
    track.attach(this.audio)
    this.audio.play().catch(() => {})
    this.update({ hasTrack: true, flowing: true })
  }

  private end(): void {
    this.generation += 1
    this.clearTimers()
    this.audio.pause()
    this.audio.srcObject = null
    this.track = null
    const room = this.room
    this.room = null
    if (room) void room.disconnect()
    this.update({ ...initialSnapshot, ended: true })
  }

  private startWatch(generation: number): void {
    if (this.watchTimer !== null) clearInterval(this.watchTimer)
    this.watchTimer = setInterval(() => void this.watch(generation), WATCH_MS)
  }

  /** Packets must keep arriving; the Session sends silence in pauses (AK-23, AK-27). */
  private async watch(generation: number): Promise<void> {
    const track = this.track
    if (generation !== this.generation || !track) return
    let packets = this.lastPackets
    try {
      const report = await track.getRTCStatsReport()
      report?.forEach((stat: { type?: string; kind?: string; packetsReceived?: number }) => {
        if (stat.type === 'inbound-rtp' && stat.kind === 'audio' && stat.packetsReceived !== undefined) {
          packets = stat.packetsReceived
        }
      })
    } catch {
      // no stats this round
    }
    if (generation !== this.generation) return
    const now = Date.now()
    if (packets !== this.lastPackets && navigator.onLine !== false) {
      this.lastPackets = packets
      this.lastPacketAt = now
      if (!this.snap.flowing) this.update({ flowing: true })
      return
    }
    const silentFor = now - this.lastPacketAt
    if (silentFor >= STALL_MS && this.snap.flowing) this.update({ flowing: false, failed: true })
    if (silentFor >= RECONNECT_AFTER_MS && this.room) {
      const room = this.room
      this.room = null
      this.track = null
      if (this.watchTimer !== null) clearInterval(this.watchTimer)
      this.watchTimer = null
      void room.disconnect()
      this.update({ connected: false, hasTrack: false, failed: true })
      this.retryLater(generation)
    }
  }

  private readonly onPlaying = (): void => {
    if (this.snap.listening) this.update({})
  }

  /** The browser paused the audio (call, other app): play on, or offer the start again (AK-26). */
  private readonly onPause = (): void => {
    if (!this.snap.listening) return
    this.update({})
    const generation = this.generation
    this.audio.play().catch(() => {
      if (generation === this.generation && this.snap.listening) this.stop()
    })
  }

  private readonly onOffline = (): void => {
    if (this.snap.listening && this.snap.hasTrack) this.update({ flowing: false, failed: true })
  }
}
