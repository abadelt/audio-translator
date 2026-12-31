<script lang="ts">
  import { onDestroy, onMount } from 'svelte'
  import type { Channel } from '../lib/api'
  import type { Messages } from '../lib/i18n'
  import { ListenerConnection } from './connection'
  import { deriveStatus, initialSnapshot, type Snapshot } from './status'
  import StatusPill from './StatusPill.svelte'

  let {
    channel,
    canChange,
    t,
    onChange,
    onEnded,
    onListening = () => {},
  }: {
    channel: Channel
    canChange: boolean
    t: Messages
    onChange: () => void
    onEnded: () => void
    /** Told whether the Listener is listening (the page stops asking for the Session then). */
    onListening?: (listening: boolean) => void
  } = $props()

  let audio: HTMLAudioElement
  let connection: ListenerConnection | null = null
  let snap: Snapshot = $state({ ...initialSnapshot })
  const status = $derived(deriveStatus(snap))
  const listening = $derived(snap.listening)

  onMount(() => {
    connection = new ListenerConnection(channel.id, audio, (s) => {
      snap = s
      onListening(s.listening)
      if (s.ended) onEnded()
    })
  })

  onDestroy(() => connection?.dispose())

  function toggle() {
    if (!connection) return
    if (connection.snapshot.listening) connection.stop()
    else connection.start()
  }

  function change() {
    connection?.stop()
    onChange()
  }

  const announcement = $derived(
    status === 'live'
      ? t.live
      : status === 'original'
        ? `${t.original}. ${t.originalLine}`
        : status === 'same-language'
          ? `${t.original}. ${t.sameLanguageLine}`
        : status === 'lost'
          ? `${t.lost}. ${t.lostLine}`
          : status === 'connecting'
            ? t.connecting
            : '',
  )
</script>

<section class="listening" aria-labelledby="channel-name">
  <h2 id="channel-name" class="channel" lang={channel.id}>{channel.name}</h2>
  <p class="code">{channel.code}</p>

  <div class="status" role="status" aria-live="polite" aria-atomic="true">
    {#if status !== 'idle'}
      <span class="visually-hidden">{t.statusLabel}: {announcement}</span>
      <div aria-hidden="true">
        <StatusPill {status} {t} />
        {#if status === 'original'}
          <p class="line">{t.originalLine}</p>
        {:else if status === 'same-language'}
          <p class="line">{t.sameLanguageLine}</p>
        {:else if status === 'lost'}
          <p class="line">{t.lostLine}</p>
        {/if}
      </div>
    {/if}
  </div>

  <p class="hint">
    <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false">
      <path
        d="M4 14v-2a8 8 0 0 1 16 0v2M4 14h3v6H5a1 1 0 0 1-1-1v-5Zm16 0h-3v6h2a1 1 0 0 0 1-1v-5Z"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linejoin="round"
      />
    </svg>
    {t.headphones}
  </p>

  <button class="primary" type="button" onclick={toggle} aria-pressed={listening}>
    {listening ? t.stop : t.start}
  </button>
  {#if canChange}
    <button class="secondary" type="button" onclick={change}>{t.changeLanguage}</button>
  {/if}

  <audio bind:this={audio} playsinline></audio>
</section>

<style>
  .listening {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .channel {
    margin: 0;
    font-size: 48px;
    line-height: 1.2;
  }
  .code {
    margin: -12px 0 0;
    color: var(--text-muted);
    font-size: 18px;
    letter-spacing: 0.08em;
  }
  .status {
    min-height: 48px;
  }
  .line {
    margin: 8px 0 0;
    font-size: 18px;
  }
  .hint {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0;
    color: var(--text-muted);
  }
  .hint svg {
    flex: none;
  }
  button {
    width: 100%;
    min-height: 56px;
    border-radius: 8px;
    cursor: pointer;
    font-weight: 600;
  }
  .primary {
    border: 0;
    background: var(--accent);
    color: var(--on-accent);
    font-size: 24px;
    min-height: 64px;
  }
  .secondary {
    border: 2px solid var(--border);
    background: transparent;
    color: var(--text);
  }
  audio {
    display: none;
  }
  .visually-hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
  }
</style>
