<script lang="ts">
  import { isBrowserSupported } from 'livekit-client'
  import { onDestroy, onMount } from 'svelte'
  import { fetchSession, NoSessionError, type Channel, type SessionInfo } from '../lib/api'
  import { APP_NAME } from '../lib/appInfo'
  import { messages, pickLanguage } from '../lib/i18n'
  import { follow, POLL_MS, type View } from './follow'
  import ListeningView from './ListeningView.svelte'

  const lang = pickLanguage(navigator.languages ?? [navigator.language])
  const t = messages[lang]
  document.documentElement.lang = lang

  let view: View = $state({ kind: 'loading' })
  /** The channel the Listener chose last: a new Session opens it again (AK-46). */
  let chosen: string | null = null
  /** While the Listener listens, LiveKit tells the page about the end; no asking needed. */
  let listening = false
  let timer: ReturnType<typeof setTimeout> | null = null
  let busy = false

  async function check() {
    if (busy) return
    busy = true
    try {
      let info: SessionInfo | null
      try {
        info = await fetchSession()
      } catch (error) {
        if (!(error instanceof NoSessionError)) {
          if (view.kind === 'loading') view = { kind: 'failed' }
          return
        }
        info = null
      }
      const next = follow(view.kind === 'failed' ? { kind: 'loading' } : view, chosen, info)
      if (next !== view) view = next
    } finally {
      busy = false
    }
  }

  function schedule() {
    if (timer !== null) clearTimeout(timer)
    timer = setTimeout(async () => {
      timer = null
      if (!listening && document.visibilityState !== 'hidden') await check()
      schedule()
    }, POLL_MS)
  }

  /** Back from the lock screen or another app: show the current state at once (AK-47). */
  function onVisible() {
    if (document.visibilityState === 'visible') void check()
  }

  async function load() {
    view = { kind: 'loading' }
    await check()
  }

  onMount(() => {
    if (!isBrowserSupported() || typeof RTCPeerConnection === 'undefined') {
      view = { kind: 'unsupported' }
      return
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('pageshow', onVisible)
    void load()
    schedule()
  })

  onDestroy(() => {
    if (timer !== null) clearTimeout(timer)
    document.removeEventListener('visibilitychange', onVisible)
    window.removeEventListener('pageshow', onVisible)
  })

  function choose(session: SessionInfo, channel: Channel) {
    chosen = channel.id
    view = { kind: 'listening', session, channel }
  }
</script>

<main>
  <h1 class="app">{APP_NAME}</h1>

  {#if view.kind === 'loading'}
    <p role="status">{t.loading}</p>
  {:else if view.kind === 'unsupported'}
    <p class="notice" role="alert">{t.unsupported}</p>
  {:else if view.kind === 'no-session'}
    <section class="waiting" role="status" aria-live="polite">
      <h2>{t.noSession}</h2>
      <p>{t.noSessionLine}</p>
    </section>
  {:else if view.kind === 'failed'}
    <p class="notice" role="alert">{t.loadFailed}</p>
    <button class="secondary" type="button" onclick={load}>{t.retry}</button>
  {:else if view.kind === 'list'}
    {@const session = view.session}
    <h2>{t.chooseLanguage}</h2>
    <ul class="channels">
      {#each session.channels as channel (channel.id)}
        <li>
          <button type="button" class="channel" onclick={() => choose(session, channel)}>
            <span lang={channel.id}>{channel.name}</span>
            <span class="code" aria-hidden="true">{channel.code}</span>
          </button>
        </li>
      {/each}
    </ul>
  {:else if view.kind === 'listening'}
    {@const session = view.session}
    {#key session.session_id}
      <ListeningView
        channel={view.channel}
        canChange={session.channels.length > 1}
        {t}
        onChange={() => (view = { kind: 'list', session })}
        onEnded={() => {
          listening = false
          view = { kind: 'ended' }
        }}
        onListening={(on) => (listening = on)}
      />
    {/key}
  {:else if view.kind === 'ended'}
    <section class="ended" role="status" aria-live="polite">
      <h2>{t.ended}</h2>
      <p>{t.endedLine}</p>
    </section>
  {/if}
</main>

<style>
  main {
    max-width: 560px;
    margin: 0 auto;
    padding: 16px 16px 32px;
  }
  .app {
    margin: 0 0 16px;
    font-size: 16px;
    font-weight: 600;
    color: var(--text-muted);
    letter-spacing: 0.02em;
  }
  h2 {
    margin: 0 0 16px;
    font-size: 32px;
    line-height: 1.2;
  }
  .notice {
    font-size: 20px;
  }
  .channels {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  button {
    width: 100%;
    min-height: 56px;
    border-radius: 8px;
    cursor: pointer;
    font-weight: 600;
  }
  .channel {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 64px;
    padding: 12px 16px;
    border: 2px solid var(--border);
    background: var(--surface);
    color: var(--text);
    font-size: 24px;
    text-align: left;
  }
  .channel .code {
    color: var(--text-muted);
    font-size: 18px;
    letter-spacing: 0.08em;
  }
  .secondary {
    border: 2px solid var(--border);
    background: transparent;
    color: var(--text);
  }
  .ended h2 {
    font-size: 32px;
  }
</style>
