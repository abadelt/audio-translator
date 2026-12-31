import { describe, expect, it } from 'vitest'
import { deriveStatus, initialSnapshot, type Snapshot } from './status'

const receiving: Snapshot = {
  ...initialSnapshot,
  listening: true,
  connected: true,
  hasTrack: true,
  flowing: true,
  playing: true,
}

describe('deriveStatus', () => {
  it('is idle before the Listener starts', () => {
    expect(deriveStatus(initialSnapshot)).toBe('idle')
  })

  it('connects first, then is Live', () => {
    expect(deriveStatus({ ...initialSnapshot, listening: true })).toBe('connecting')
    expect(deriveStatus(receiving)).toBe('live')
  })

  it('shows Original audio during Passthrough, also right after joining (AK-24, AK-25)', () => {
    expect(deriveStatus({ ...receiving, passthrough: true })).toBe('original')
  })

  it('shows the original without a warning while the Speaker speaks the Target Language (PROJ-5 AK-33)', () => {
    expect(deriveStatus({ ...receiving, sameLanguage: true })).toBe('same-language')
    expect(deriveStatus({ ...receiving, sameLanguage: true, playing: false })).toBe('connecting')
  })

  it('stays Live in pauses as long as packets arrive (AK-23)', () => {
    expect(deriveStatus({ ...receiving })).toBe('live')
  })

  it('never shows Live while the playback is paused (AK-26)', () => {
    expect(deriveStatus({ ...receiving, playing: false })).toBe('connecting')
    expect(deriveStatus({ ...receiving, playing: false, passthrough: true })).toBe('connecting')
  })

  it('shows Connection lost when packets stop or the connection breaks (AK-27)', () => {
    expect(deriveStatus({ ...receiving, flowing: false, failed: true })).toBe('lost')
    expect(deriveStatus({ ...receiving, connected: false, failed: true })).toBe('lost')
    expect(deriveStatus({ ...receiving, hasTrack: false, failed: true })).toBe('lost')
  })

  it('is back to Live when audio flows again', () => {
    expect(deriveStatus({ ...receiving, failed: true })).toBe('live')
  })

  it('shows the end of the Session instead of a lost connection (AK-30)', () => {
    expect(deriveStatus({ ...receiving, ended: true, connected: false, failed: true })).toBe('ended')
    expect(deriveStatus({ ...initialSnapshot, ended: true })).toBe('ended')
  })

  it('is idle after stopping, even while the connection is lost (EC-4)', () => {
    expect(deriveStatus({ ...receiving, listening: false, failed: true, connected: false })).toBe('idle')
  })
})
