<script lang="ts">
  import { sparkPoints } from './format'

  let {
    history,
    end,
    window,
    label,
  }: { history: [number, number][]; end: number; window: number; label: string } = $props()

  const W = 300
  const H = 44
  const spark = $derived(sparkPoints(history, end, window, W, H))
  const y3 = $derived(H - (3 / spark.max) * H)
  const y5 = $derived(H - (5 / spark.max) * H)
</script>

<svg class="spark" viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" aria-label={label}>
  <line x1="0" x2={W} y1={y3} y2={y3} class="ref warn" />
  <line x1="0" x2={W} y1={y5} y2={y5} class="ref crit" />
  {#if spark.points}
    <polyline points={spark.points} class="line" />
  {/if}
</svg>

<style>
  .spark {
    display: block;
    width: 100%;
    height: 44px;
    border-bottom: 1px solid var(--border);
  }
  .line {
    fill: none;
    stroke: var(--accent);
    stroke-width: 2;
    vector-effect: non-scaling-stroke;
  }
  .ref {
    stroke-width: 1;
    stroke-dasharray: 4 4;
    vector-effect: non-scaling-stroke;
  }
  .warn {
    stroke: var(--warn);
  }
  .crit {
    stroke: var(--error);
  }
</style>
