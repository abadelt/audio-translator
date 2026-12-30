<script lang="ts">
  import type { Messages } from '../lib/i18n'
  import type { Status } from './status'

  let { status, t }: { status: Status; t: Messages } = $props()

  const text = $derived(
    status === 'live'
      ? t.live
      : status === 'original' || status === 'same-language'
        ? t.original
        : status === 'lost'
          ? t.lost
          : status === 'connecting'
            ? t.connecting
            : '',
  )
  const tone = $derived(
    status === 'live'
      ? 'ok'
      : status === 'original'
        ? 'warn'
        : status === 'lost'
          ? 'error'
          : status === 'same-language'
            ? 'neutral'
            : 'muted',
  )
</script>

<span class="pill {tone}" data-status={status}>
  <svg class="icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
    {#if status === 'live'}
      <circle cx="12" cy="12" r="6" fill="currentColor" />
    {:else if status === 'original'}
      <path d="M12 3 2 21h20L12 3Z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" />
      <path d="M12 10v5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" />
      <circle cx="12" cy="18" r="1.3" fill="currentColor" />
    {:else if status === 'same-language'}
      <path d="M4 10v4h4l5 4V6L8 10H4Z" fill="currentColor" />
      <path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
    {:else if status === 'lost'}
      <path d="M5 5l14 14M19 5 5 19" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" />
    {:else}
      <circle cx="5" cy="12" r="2.2" fill="currentColor" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" />
      <circle cx="19" cy="12" r="2.2" fill="currentColor" />
    {/if}
  </svg>
  <span>{text}</span>
</span>

<style>
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 8px 18px;
    border: 2px solid currentColor;
    border-radius: 999px;
    font-size: 24px;
    font-weight: 600;
    line-height: 1.2;
  }
  .ok {
    color: var(--ok);
  }
  .warn {
    color: var(--warn);
  }
  .error {
    color: var(--error);
  }
  .muted {
    color: var(--text-muted);
  }
  .neutral {
    color: var(--text);
  }
  .icon {
    flex: none;
  }
</style>
