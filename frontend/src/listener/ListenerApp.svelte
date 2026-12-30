<script lang="ts">
  import { isBrowserSupported } from 'livekit-client'
  import { onMount } from 'svelte'
  import { fetchSession, NoSessionError, type Channel, type SessionInfo } from '../lib/api'
  import { APP_NAME } from '../lib/appInfo'
  import { messages, pickLanguage } from '../lib/i18n'
  import ListeningView from './ListeningView.svelte'

  const lang = pickLanguage(navigator.languages ?? [navigator.language])
  const t = messages[lang]
  document.documentElement.lang = lang

  type View =
    | { kind: 'loading' }
    | { kind: 'unsupported' }
    | { kind: 'no-session' }
    | { kind: 'failed' }
    | { kind: 'list'; session: SessionInfo }
    | { kind: 'listening'; session: SessionInfo; channel: Channel }
    | { kind: 'ended' }

  let view: View = $state({ kind: 'loading' })

  async function load() {
    view = { kind: 'loading' }
    try {
      const session = await fetchSession()
      view = { kind: 'list', session }
    } catch (error) {
      view = error instanceof NoSessionError ? { kind: 'no-session' } : { kind: 'failed' }
    }
  }

  onMount(() => {
    if (!isBrowserSupported() || typeof RTCPeerConnection === 'undefined') {
      view = { kind: 'unsupported' }
      return
    }
    void load()
  })

  function choose(session: SessionInfo, channel: Channel) {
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
    <p class="notice">{t.noSession}</p>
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
    <ListeningView
      channel={view.channel}
      canChange={session.channels.length > 1}
      {t}
      onChange={() => (view = { kind: 'list', session })}
      onEnded={() => (view = { kind: 'ended' })}
    />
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
