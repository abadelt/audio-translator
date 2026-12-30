<script lang="ts">
  /** Status pill: icon + text, color only as a third signal (docs/design-system.md). */
  type Tone = 'ok' | 'warn' | 'error' | 'muted' | 'neutral'
  let { label, tone, testid = undefined }: { label: string; tone: Tone; testid?: string } = $props()
</script>

<span class="pill {tone}" data-state={label} data-testid={testid}>
  <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
    {#if tone === 'ok'}
      <path d="M5 12.5 10 17 19 7" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
    {:else if tone === 'warn'}
      <path d="M12 3 2 21h20L12 3Z" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linejoin="round" />
      <path d="M12 10v5" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
    {:else if tone === 'error'}
      <path d="M6 6l12 12M18 6 6 18" stroke="currentColor" stroke-width="3" stroke-linecap="round" />
    {:else if tone === 'neutral'}
      <path d="M4 10v4h4l5 4V6L8 10H4Z" fill="currentColor" />
      <path d="M16 9a4 4 0 0 1 0 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
    {:else}
      <path d="M6 12h12" stroke="currentColor" stroke-width="3" stroke-linecap="round" />
    {/if}
  </svg>
  <span>{label}</span>
</span>

<style>
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 2px 10px;
    border: 2px solid currentColor;
    border-radius: 999px;
    font-size: 14px;
    font-weight: 700;
    line-height: 1.4;
    white-space: nowrap;
    background: var(--bg);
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
    color: var(--accent);
  }
  svg {
    flex: none;
  }
</style>
