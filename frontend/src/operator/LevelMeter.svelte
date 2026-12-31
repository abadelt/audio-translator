<script lang="ts">
  import { dbfs, meterFraction } from './format'

  let {
    value,
    noSignal,
    tooLoud,
    label = 'Input level',
  }: { value: number | null | undefined; noSignal: boolean; tooLoud: boolean; label?: string } = $props()

  const fraction = $derived(meterFraction(value))
</script>

<div class="level">
  <div
    class="bar"
    role="meter"
    aria-label={label}
    aria-valuemin={-60}
    aria-valuemax={0}
    aria-valuenow={value ?? -60}
    aria-valuetext={dbfs(value)}
  >
    <div class="fill" class:loud={tooLoud} style="width: {(fraction * 100).toFixed(1)}%"></div>
  </div>
  <span class="num value">{dbfs(value)}</span>
  {#if tooLoud}
    <span class="flag loud-text" data-testid="too-loud">▲ Too loud</span>
  {:else if noSignal}
    <span class="flag quiet-text" data-testid="no-signal">○ No signal</span>
  {/if}
</div>

<style>
  .level {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .bar {
    position: relative;
    flex: 1 1 120px;
    height: 12px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: var(--surface);
    overflow: hidden;
  }
  .fill {
    height: 100%;
    background: var(--ok);
    transition: width 80ms linear;
  }
  .fill.loud {
    background: var(--error);
  }
  .value {
    min-width: 72px;
    font-size: 14px;
  }
  .flag {
    font-size: 14px;
    font-weight: 700;
  }
  .loud-text {
    color: var(--error);
  }
  .quiet-text {
    color: var(--warn);
  }
</style>
