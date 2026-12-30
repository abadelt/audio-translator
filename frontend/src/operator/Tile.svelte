<script lang="ts">
  import type { Snippet } from 'svelte'
  import HealthPill from './HealthPill.svelte'

  type Tone = 'ok' | 'warn' | 'error' | 'muted' | 'neutral'
  let {
    title,
    state,
    tone,
    reason = null,
    stale = false,
    id,
    wide = false,
    children,
  }: {
    title: string
    state: string
    tone: Tone
    reason?: string | null
    stale?: boolean
    id: string
    wide?: boolean
    children?: Snippet
  } = $props()
</script>

<section class="tile" class:wide class:stale aria-labelledby="{id}-title" data-tile={id}>
  <header>
    <h3 id="{id}-title">{title}</h3>
    <HealthPill label={state} {tone} testid="{id}-state" />
  </header>
  {#if reason}
    <p class="reason">{reason}</p>
  {/if}
  {#if children}
    {@render children()}
  {/if}
  {#if stale}
    <p class="stale-note">Values may be out of date</p>
  {/if}
</section>

<style>
  .tile {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
  }
  .wide {
    grid-column: span 2;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  h3 {
    margin: 0;
    font-size: 16px;
    line-height: 1.2;
  }
  .reason {
    margin: 0;
    font-size: 14px;
    overflow-wrap: anywhere;
  }
  .stale {
    border-style: dashed;
  }
  .stale-note {
    margin: 0;
    font-size: 14px;
    color: var(--text-muted);
  }
</style>
