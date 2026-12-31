import { describe, expect, it } from 'vitest'
import type { SessionInfo } from '../lib/api'
import { follow, type View } from './follow'

const en = { id: 'en', name: 'English', code: 'EN' }
const de = { id: 'de', name: 'Deutsch', code: 'DE' }
const running = (id: string, channels = [en]): SessionInfo => ({
  state: 'running',
  channels,
  livekit_url: 'ws://x',
  session_id: id,
})

describe('follow (PROJ-5)', () => {
  it('says the Session has not started before the first one (AK-44)', () => {
    expect(follow({ kind: 'loading' }, null, { state: 'waiting', channels: [], livekit_url: '' })).toEqual({
      kind: 'no-session',
    })
    expect(follow({ kind: 'loading' }, null, null)).toEqual({ kind: 'no-session' })
  })

  it('shows the channel list once a Session starts (AK-45)', () => {
    expect(follow({ kind: 'no-session' }, null, running('a'))).toEqual({ kind: 'list', session: running('a') })
  })

  it('keeps the current screen while the same Session runs', () => {
    const view: View = { kind: 'listening', session: running('a'), channel: en }
    expect(follow(view, 'en', running('a'))).toBe(view)
  })

  it('shows "ended" after the Session, also on a fresh page', () => {
    const view: View = { kind: 'list', session: running('a') }
    expect(follow(view, null, { state: 'ended', channels: [], livekit_url: '' })).toEqual({ kind: 'ended' })
    expect(follow({ kind: 'loading' }, null, { state: 'ended', channels: [], livekit_url: '' })).toEqual({
      kind: 'ended',
    })
  })

  it('goes back to the chosen channel when a new Session has it (AK-46)', () => {
    expect(follow({ kind: 'ended' }, 'en', running('b'))).toEqual({
      kind: 'listening',
      session: running('b'),
      channel: en,
    })
  })

  it('shows the list when the chosen channel is gone (AK-46)', () => {
    expect(follow({ kind: 'ended' }, 'en', running('b', [de]))).toEqual({ kind: 'list', session: running('b', [de]) })
  })

  it('catches up after the phone was locked while the Session changed (AK-47)', () => {
    const view: View = { kind: 'listening', session: running('a'), channel: en }
    expect(follow(view, 'en', running('b'))).toEqual({ kind: 'listening', session: running('b'), channel: en })
  })
})
