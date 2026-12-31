<script lang="ts">
  import { onDestroy, onMount } from 'svelte'
  import {
    api,
    HttpError,
    type ConfigListing,
    type Inputs,
    type Level,
    type OperatorState,
    type RunningSession,
  } from './api'
  import {
    costFraction,
    costLabel,
    duration,
    euro,
    euroStep,
    isStale,
    lagLabel,
    languageName,
    seconds,
    STAGE_TITLES,
  } from './format'
  import HealthPill from './HealthPill.svelte'
  import LevelMeter from './LevelMeter.svelte'
  import Sparkline from './Sparkline.svelte'
  import Tile from './Tile.svelte'

  let { onLoggedOut }: { onLoggedOut: () => void } = $props()

  const STATE_MS = 1000
  const LEVEL_MS = 100

  let op = $state<OperatorState | null>(null)
  let configs = $state<ConfigListing | null>(null)
  let inputs = $state<Inputs | null>(null)
  let level = $state<Level | null>(null)
  let lastOk = $state(Date.now())
  let now = $state(Date.now())
  let confirmStop = $state(false)
  let busy = $state(false)
  let actionError = $state('')
  let stopButton: HTMLButtonElement | undefined = $state()
  let confirmButton: HTMLButtonElement | undefined = $state()
  let stateTimer: ReturnType<typeof setTimeout> | null = null
  let levelTimer: ReturnType<typeof setTimeout> | null = null
  let clock: ReturnType<typeof setInterval> | null = null
  let destroyed = false
  let lastConfig: string | null = null
  let lastPhase = ''

  const stale = $derived(isStale(lastOk, now))
  const phase = $derived(op?.phase ?? 'idle')
  const session: RunningSession | null = $derived(op?.session ?? null)
  const active = $derived(phase === 'running' || phase === 'stopping')
  const prepared = $derived(phase === 'idle' || phase === 'ended' || phase === 'starting')
  const locked = $derived(stale || busy)
  const languages = $derived(session?.languages ?? op?.selected?.languages ?? [])
  const currentLanguage = $derived(session?.current_language ?? op?.selection.language ?? null)
  const selectedConfig = $derived(configs?.configs.find((c) => c.id === op?.selection.config_id) ?? null)

  function handle(error: unknown): boolean {
    if (error instanceof HttpError && (error.status === 401 || error.status === 503)) {
      onLoggedOut() // EC-3: the login expired, the Session runs on
      return true
    }
    return false
  }

  async function pollState() {
    try {
      const next = await api.state()
      if (destroyed) return
      lastOk = Date.now()
      op = next
      if (next.phase !== lastPhase) {
        const wasActive = lastPhase === 'running' || lastPhase === 'stopping' || lastPhase === 'starting'
        lastPhase = next.phase
        if (wasActive && (next.phase === 'ended' || next.phase === 'idle')) void loadConfigs()
        if (next.phase !== 'running') confirmStop = false
      }
      if (next.selection.config_id !== lastConfig) {
        lastConfig = next.selection.config_id
        void loadInputs()
      }
    } catch (error) {
      if (handle(error)) return
    } finally {
      if (!destroyed) stateTimer = setTimeout(pollState, STATE_MS)
    }
  }

  async function pollLevel() {
    try {
      if (!stale && (active || (prepared && op?.selection.config_id))) {
        level = await api.level()
      } else if (!active && !op?.selection.config_id) {
        level = null
      }
    } catch (error) {
      if (handle(error)) return
    } finally {
      if (!destroyed) levelTimer = setTimeout(pollLevel, LEVEL_MS)
    }
  }

  async function loadConfigs() {
    try {
      configs = await api.configs()
    } catch (error) {
      handle(error)
    }
  }

  async function loadInputs() {
    if (!op?.selection.config_id) {
      inputs = null
      return
    }
    try {
      inputs = await api.inputs()
    } catch (error) {
      handle(error)
    }
  }

  async function act(action: () => Promise<OperatorState>) {
    if (locked) return
    busy = true
    actionError = ''
    try {
      op = await action()
      lastOk = Date.now()
    } catch (error) {
      if (handle(error)) return
      actionError = error instanceof Error ? error.message : String(error)
    } finally {
      busy = false
    }
  }

  async function choose(id: string) {
    await act(() => api.select(id))
    await loadInputs()
  }

  async function chooseInput(event: Event) {
    const value = (event.currentTarget as HTMLSelectElement).value
    await act(() => api.input(value))
    await loadInputs()
  }

  function start() {
    void act(() => api.start())
  }

  /** PROJ-6, AK-18: Passthrough from the start, the translation follows by itself. */
  function startOriginal() {
    void act(() => api.start(true))
  }

  /** PROJ-6, AK-30: the cap the Operator sees goes along, so a double click counts once (EC-10). */
  function extendBudget(cap: number) {
    void act(() => api.budget(cap))
  }

  async function askStop() {
    confirmStop = true
    await Promise.resolve()
    confirmButton?.focus()
  }

  function cancelStop() {
    confirmStop = false
    stopButton?.focus()
  }

  function stop() {
    confirmStop = false
    void act(() => api.stop())
  }

  /** EC-11: the start request is still open while Mistral is checked, so this bypasses `act`. */
  async function cancelStart() {
    actionError = ''
    try {
      op = await api.stop()
      lastOk = Date.now()
    } catch (error) {
      if (handle(error)) return
      actionError = error instanceof Error ? error.message : String(error)
    }
  }

  function onKey(event: KeyboardEvent) {
    if (confirmStop && event.key === 'Escape') cancelStop()
  }

  async function logout() {
    try {
      await api.logout()
    } finally {
      onLoggedOut()
    }
  }

  onMount(() => {
    clock = setInterval(() => (now = Date.now()), 250)
    void loadConfigs()
    void pollState()
    void pollLevel()
  })

  onDestroy(() => {
    destroyed = true
    if (stateTimer !== null) clearTimeout(stateTimer)
    if (levelTimer !== null) clearTimeout(levelTimer)
    if (clock !== null) clearInterval(clock)
  })

  const phaseLabel = $derived(
    phase === 'running'
      ? 'Running'
      : phase === 'starting'
        ? op?.checking
          ? 'Checking Mistral…'
          : 'Starting…'
        : phase === 'stopping'
          ? 'Stopping…'
          : phase === 'ended'
            ? 'Ended'
            : 'No Session',
  )
  const phaseTone = $derived(phase === 'running' ? 'ok' : phase === 'ended' || phase === 'idle' ? 'muted' : 'neutral')

  type Tone = 'ok' | 'warn' | 'error' | 'muted' | 'neutral'
  const stageTone = (s: string): Tone => (s === 'OK' ? 'ok' : s === 'Degraded' ? 'warn' : s === 'Failed' ? 'error' : 'muted')

  const channelLabel = $derived(
    !session
      ? ''
      : session.channel.mode === 'original'
        ? 'Original audio'
        : session.channel.mode === 'passthrough'
          ? 'Passthrough'
          : 'Live',
  )
  const channelTone: Tone = $derived(
    !session ? 'muted' : session.channel.mode === 'original' ? 'neutral' : session.channel.mode === 'passthrough' ? 'warn' : 'ok',
  )

  const inputLevel = $derived(level?.source === 'session' ? level : session?.input)
  const inputTone: Tone = $derived(inputLevel?.too_loud ? 'error' : inputLevel?.no_signal ? 'warn' : 'ok')
  const inputLabel = $derived(inputLevel?.too_loud ? 'Too loud' : inputLevel?.no_signal ? 'No signal' : 'OK')

  const configInputMissing = $derived(
    !!inputs && inputs.selected === 'config' && !!inputs.config_input && !inputs.config_input.connected,
  )
  const canStart = $derived(
    !locked && (phase === 'idle' || phase === 'ended') && !!selectedConfig?.valid && !configInputMissing,
  )

  /** Screen readers hear every change of the Session and the channel (AK-49). */
  const announcement = $derived(
    [
      `Session: ${phaseLabel}.`,
      session ? `Language Channel: ${channelLabel}.` : '',
      session?.channel.operator_hold ? 'Original audio switched on by hand.' : '',
      op?.start_error ? `Start failed: ${op.start_error.message}` : '',
      session?.costs && session.costs.level !== 'normal' ? `${costLabel(session.costs.level)}.` : '',
      stale ? 'Connection to the app lost.' : '',
    ]
      .filter(Boolean)
      .join(' '),
  )

  const stageNames: [keyof RunningSession['stages'], string][] = [
    ['vad', 'VAD'],
    ['recognition', 'Recognition'],
    ['translation', 'Translation'],
    ['synthesis', 'Speech synthesis'],
  ]
</script>

<svelte:window onkeydown={onKey} />

<div class="page">
  <header class="top">
    <h1>Audio Translator <span class="muted">· Operator</span></h1>
    <div class="state" data-testid="session-state">
      <HealthPill label={phaseLabel} tone={phaseTone} testid="phase" />
      {#if session}
        <span class="cfg">{session.config}</span>
        <span>{languageName(session.source_language)} → {languageName(session.target_language)}</span>
        <span class="num" aria-label="Running for {duration(session.duration_s)}">{duration(session.duration_s)}</span>
      {:else if op?.selected}
        <span class="cfg">{op.selected.name}</span>
      {/if}
    </div>
    <div class="actions">
      {#if active}
        {#if confirmStop}
          <div class="confirm" role="group" aria-labelledby="confirm-text">
            <span id="confirm-text">Stop the Session for all Listeners?</span>
            <button class="btn danger" type="button" bind:this={confirmButton} onclick={stop} disabled={locked}>
              Stop session
            </button>
            <button class="btn" type="button" onclick={cancelStop}>Cancel</button>
          </div>
        {:else}
          <button
            class="btn danger"
            type="button"
            bind:this={stopButton}
            onclick={askStop}
            disabled={locked || phase !== 'running'}
          >
            {phase === 'stopping' ? 'Stopping…' : 'Stop session'}
          </button>
        {/if}
      {:else}
        <button class="btn primary" type="button" onclick={start} disabled={!canStart}>
          {phase === 'starting' ? (op?.checking ? 'Checking Mistral…' : 'Starting…') : 'Start session'}
        </button>
        {#if phase === 'starting'}
          <!-- EC-11: no Session runs yet, so Stop cancels the start without a confirmation -->
          <button class="btn danger" type="button" onclick={cancelStart} disabled={stale} data-testid="cancel-start">Stop</button>
        {/if}
      {/if}
      <button class="btn" type="button" onclick={logout}>Log out</button>
    </div>
  </header>

  <div class="visually-hidden" role="status" aria-live="polite" aria-atomic="true">{announcement}</div>

  {#if stale}
    <div class="banner" role="alert" data-testid="connection-lost">
      <strong>Connection to the app lost.</strong> The values below are out of date and the buttons are locked.
      Reconnecting…
    </div>
  {/if}
  {#if actionError}
    <p class="action-error" role="alert">{actionError}</p>
  {/if}

  {#if !op}
    <p role="status">Loading…</p>
  {:else}
  <section class="controls" aria-label="Language and original audio">
    <fieldset class="switch" disabled={locked || languages.length < 2 || phase === 'stopping'}>
      <legend>Source Language: what the Speaker speaks now</legend>
      <div class="segments">
        {#each languages as code (code)}
          <label class="segment" class:active={currentLanguage === code}>
            <input
              type="radio"
              name="source-language"
              value={code}
              checked={currentLanguage === code}
              onchange={() => act(() => api.language(code))}
            />
            <span>{languageName(code)}</span>
            {#if code === (session?.target_language ?? op?.selected?.target_language)}
              <span class="hint">original audio</span>
            {/if}
          </label>
        {/each}
        {#if languages.length < 2}
          <span class="muted">Choose a config first.</span>
        {/if}
      </div>
    </fieldset>
    <div class="original">
      <button
        class="btn"
        type="button"
        data-testid="original-button"
        disabled={locked || phase !== 'running' || !!session?.channel.same_language}
        onclick={() => act(() => api.original(!session?.channel.operator_hold))}
      >
        {session?.channel.operator_hold ? 'Resume translation' : 'Play original audio'}
      </button>
      {#if session?.channel.same_language}
        <span class="muted small">The Speaker speaks the Target Language: the original plays anyway.</span>
      {/if}
    </div>
    {#if op?.listener_url}
      <p class="links small">
        Listener page <a href={op.listener_url}>{op.listener_url}</a> · <a href="/qr">QR page</a>
      </p>
    {/if}
  </section>

  {#if active && session}
    <section class="tiles" aria-label="State of the Session">
      <Tile id="input" title="Input" state={inputLabel} tone={inputTone} {stale}>
        <p class="small name">{session.input.name}</p>
        <LevelMeter
          value={inputLevel?.dbfs}
          noSignal={!!inputLevel?.no_signal}
          tooLoud={!!inputLevel?.too_loud}
          label="Level of {session.input.name}"
        />
      </Tile>
      {#each stageNames as [key, title] (key)}
        {@const st = session.stages[key]}
        <Tile id={key} {title} state={st.state} tone={stageTone(st.state)} reason={st.reason} {stale} />
      {/each}
      <Tile
        id="delivery"
        title="Listener delivery"
        state={session.delivery.state}
        tone={session.delivery.state === 'Off' || session.delivery.state === 'Starting'
          ? 'muted'
          : stageTone(session.delivery.state)}
        reason={session.delivery.reason}
        {stale}
      >
        {#if session.delivery.state === 'Off'}
          <p class="small">This config does not deliver to Listeners.</p>
        {:else}
          <p class="big num" data-testid="listener-count">
            {session.delivery.listeners ?? '–'}
            <span class="unit">{session.delivery.listeners === 1 ? 'Listener' : 'Listeners'} connected</span>
          </p>
        {/if}
      </Tile>
      {#if session.costs}
        {@const c = session.costs}
        <Tile
          id="costs"
          title="Cost (estimate)"
          state={c.level === 'reached' ? 'Cap reached' : c.level === 'warning' ? 'Warning' : 'OK'}
          tone={c.level === 'reached' ? 'error' : c.level === 'warning' ? 'warn' : 'ok'}
          {stale}
        >
          <p class="big num" data-testid="cost-total">
            {euro(c.total_eur)} <span class="unit">of {euro(c.cap_eur)}</span>
          </p>
          <div
            class="cost-bar cost-{c.level}"
            role="meter"
            aria-label="Estimated cost of this Session"
            aria-valuemin="0"
            aria-valuemax={c.cap_eur}
            aria-valuenow={c.total_eur}
            aria-valuetext="{euro(c.total_eur)} of {euro(c.cap_eur)}"
          >
            <span style="width: {(costFraction(c.total_eur, c.cap_eur) * 100).toFixed(1)}%"></span>
          </div>
          <p class="small cost-text cost-{c.level}" data-testid="cost-level">
            {#if c.level === 'reached'}✖{:else if c.level === 'warning'}▲{:else}✓{/if}
            {costLabel(c.level)}
          </p>
          {#if c.level === 'reached'}
            <p class="small">Listeners hear the original audio. No paid requests are sent.</p>
            <button class="btn primary" type="button" data-testid="extend-budget" disabled={locked} onclick={() => extendBudget(c.cap_eur)}>
              Continue for another {euroStep(c.step_eur)}
            </button>
          {/if}
          <p class="small muted">
            {Object.entries(c.stages)
              .map(([k, v]) => `${STAGE_TITLES[k] ?? k} ${euro(v)}`)
              .join(' · ')}
          </p>
        </Tile>
      {/if}
      <Tile id="channel" title="Language Channel {languageName(session.channel.language)}" state={channelLabel} tone={channelTone} wide {stale}>
        {@const ch = session.channel}
        {#if ch.mode === 'passthrough' && ch.period}
          <p class="small" data-testid="passthrough-info">
            Triggered by <strong>{ch.period.reasons.map((r) => `${r.stage}: ${r.reason}`).join('; ')}</strong>
            · for <span class="num">{duration(ch.period.duration_s)}</span>
            {#if ch.operator_hold}
              <br />Switched on by the Operator: returns only after “Resume translation”.
            {:else if ch.period.returning}
              <br />Returning to translation: {ch.period.streak} of {ch.period.needed} successful Segments.
            {:else}
              <br />No automatic return.
            {/if}
          </p>
        {:else if ch.mode === 'original'}
          <p class="small">The Speaker speaks {languageName(ch.language)}: Listeners hear the original at normal volume.</p>
        {/if}
        <div class="lag">
          <div class="lag-now lag-{ch.level ?? 'none'}" data-testid="lag-last">
            <span class="small muted">Lag, last Segment</span>
            <span class="big num">{seconds(ch.last_s)}</span>
            <span class="small level-text">
              {#if ch.level === 'critical'}✖{:else if ch.level === 'warning'}▲{:else if ch.level === 'normal'}✓{/if}
              {lagLabel(ch.level)}
            </span>
          </div>
          <dl class="stats">
            <div><dt>Median (5 min)</dt><dd class="num" data-testid="lag-median">{seconds(ch.median_s)}</dd></div>
            <div><dt>95th percentile</dt><dd class="num" data-testid="lag-p95">{seconds(ch.p95_s)}</dd></div>
          </dl>
        </div>
        {#if ch.history.length}
          <Sparkline
            history={ch.history}
            end={ch.history[ch.history.length - 1][0]}
            window={ch.window_s}
            label="Lag over the last 5 minutes: {ch.history.length} Segments, median {seconds(ch.median_s)}, 95th percentile {seconds(ch.p95_s)}"
          />
        {:else}
          <p class="small muted">Lag history: –</p>
        {/if}
      </Tile>
    </section>
    <p class="small muted records">Records: <span class="num">{session.records}</span></p>
  {:else}
    <div class="prep">
      <div class="col">
        {#if phase === 'starting' && op?.checking}
          <section class="panel" role="status" data-testid="checking">
            <h2>Checking Mistral…</h2>
            <p class="small">Every Mistral service of this config gets a small request (at most 10 s).</p>
          </section>
        {/if}
        {#if op?.start_error}
          <section class="panel error-panel" role="alert" data-testid="start-error">
            <h2>{op.start_error.offline ? 'No connection to Mistral' : 'The Session did not start'}</h2>
            <p>{op.start_error.message}</p>
            {#if op.start_error.problems?.length}
              <ul class="problems" data-testid="start-problems">
                {#each op.start_error.problems as p (p.stage + p.cause)}
                  <li>
                    <strong>{p.service}:</strong> {p.cause}
                    <br /><span class="small">{p.remedy}</span>
                  </li>
                {/each}
              </ul>
            {/if}
            {#if op.start_error.offline}
              <div class="row-actions">
                <button class="btn primary" type="button" data-testid="try-again" onclick={start} disabled={!canStart}>
                  Try again
                </button>
                <button class="btn" type="button" data-testid="start-original" onclick={startOriginal} disabled={!canStart}>
                  Start with original audio
                </button>
              </div>
              <p class="small muted">
                With the original audio, Listeners hear the Speaker with a notice tone; the translation starts by itself as
                soon as Mistral answers.
              </p>
            {/if}
            {#if op.start_error.issues.length}
              <ul>
                {#each op.start_error.issues as issue (issue.field + issue.reason)}
                  <li><code>{issue.field}</code>: {issue.reason}</li>
                {/each}
              </ul>
            {/if}
          </section>
        {/if}
        {#if phase === 'ended' && op?.summary}
          {@const s = op.summary}
          <section class="panel" aria-labelledby="summary-title" data-testid="summary">
            <h2 id="summary-title">Last Session: {s.kind}</h2>
            {#if s.error}
              <p class="cause"><strong>Cause:</strong> {s.input_lost ? `the audio input “${s.input}” was lost (${s.error})` : s.error}</p>
            {/if}
            <dl class="summary">
              <div><dt>Config</dt><dd>{s.config}</dd></div>
              <div><dt>Duration</dt><dd class="num">{duration(s.duration_s)}</dd></div>
              <div><dt>Segments</dt><dd class="num">{s.segments}</dd></div>
              <div><dt>Spoken</dt><dd class="num">{s.spoken}</dd></div>
              <div><dt>Failed</dt><dd class="num">{s.failed}</dd></div>
              <div><dt>Passthrough</dt><dd class="num">{s.passthrough}</dd></div>
              <div><dt>Time in Passthrough</dt><dd class="num">{seconds(s.passthrough_s)}</dd></div>
              <div><dt>Lag median</dt><dd class="num">{seconds(s.lag_median_s)}</dd></div>
              <div><dt>Lag 95th percentile</dt><dd class="num">{seconds(s.lag_p95_s)}</dd></div>
              {#if s.costs}
                <div><dt>Cost (estimate)</dt><dd class="num" data-testid="summary-cost">{euro(s.costs.estimated_total_eur)}</dd></div>
                <div><dt>Budget cap</dt><dd class="num">{euro(s.costs.cap_eur)}</dd></div>
                <div>
                  <dt>Per stage</dt>
                  <dd class="small">
                    {Object.entries(s.costs.stages_eur)
                      .map(([k, v]) => `${STAGE_TITLES[k] ?? k} ${euro(v)}`)
                      .join(' · ')}
                  </dd>
                </div>
                {#if s.costs.cap_extensions.length}
                  <div class="full">
                    <dt>Cap raised</dt>
                    <dd class="small" data-testid="summary-extensions">
                      {s.costs.cap_extensions
                        .map((e) => `at ${duration(e.at_s)} to ${euro(e.cap_eur)}`)
                        .join(' · ')}
                    </dd>
                  </div>
                {/if}
              {/if}
              <div class="full"><dt>Records</dt><dd class="num path">{s.records}</dd></div>
            </dl>
          </section>
        {/if}
        <section class="panel" aria-labelledby="configs-title">
          <div class="panel-head">
            <h2 id="configs-title">Session configs</h2>
            <button class="btn" type="button" onclick={loadConfigs} disabled={stale}>Reload list</button>
          </div>
          {#if !configs}
            <p role="status">Loading…</p>
          {:else}
            {#if configs.problem}
              <p class="problem" role="alert">{configs.problem}</p>
            {:else}
              <p class="small muted">Folder: <span class="num">{configs.folder}</span></p>
            {/if}
            <fieldset class="configs" disabled={locked || phase === 'starting'}>
              <legend class="visually-hidden">Choose a config</legend>
              {#each configs.configs as c (c.id)}
                <label class="config" class:selected={op?.selection.config_id === c.id} class:invalid={!c.valid}>
                  <input
                    type="radio"
                    name="config"
                    value={c.id}
                    checked={op?.selection.config_id === c.id}
                    disabled={!c.valid}
                    onchange={() => choose(c.id)}
                  />
                  <span class="config-body">
                    <span class="config-name">{c.name}</span>
                    <span class="small">
                      {languageName(c.source_language)} → {languageName(c.target_language)}
                      · {c.input.kind === 'device' ? 'Device' : c.input.kind === 'file' ? 'File' : c.input.kind === 'simulated_device' ? 'Simulated device' : 'Input'}:
                      {c.input.label ?? '–'}
                      · {c.delivery ? 'Listener delivery' : 'no Listener delivery'}
                      {#if c.cloud}· <span class="cloud-tag">Cloud: Mistral (EU)</span>{/if}
                    </span>
                    {#if c.issues.length}
                      <span class="issues">
                        Cannot start:
                        {#each c.issues as issue (issue.field + issue.reason)}
                          <span class="issue"><code>{issue.field}</code>: {issue.reason}</span>
                        {/each}
                      </span>
                    {/if}
                    {#each c.notes as note (note)}
                      <span class="note small">{note}</span>
                    {/each}
                  </span>
                </label>
              {/each}
            </fieldset>
          {/if}
        </section>
      </div>
      <div class="col">
        {#if op?.selected?.cloud}
          <section class="panel cloud-notice" aria-labelledby="cloud-title" data-testid="cloud-notice">
            <h2 id="cloud-title">☁ Cloud processing</h2>
            <p>
              Audio and text are sent to <strong>Mistral (EU)</strong> for processing. Tell the Speaker before the
              Session starts.
            </p>
            <p class="small muted">
              Budget cap of this Session: {euro(op.selected.budget_eur)} (estimated cost; the bill from Mistral is
              binding).
            </p>
          </section>
        {/if}
        <section class="panel" aria-labelledby="input-title">
          <div class="panel-head">
            <h2 id="input-title">Audio input</h2>
            <button class="btn" type="button" onclick={loadInputs} disabled={stale || !op?.selection.config_id}>
              Reload devices
            </button>
          </div>
          {#if !op?.selection.config_id || !inputs}
            <p class="muted">Choose a config first.</p>
          {:else}
            <label for="input-select" class="field-label">Input for the next Session</label>
            <select id="input-select" value={inputs.selected} onchange={chooseInput} disabled={locked || phase === 'starting'}>
              {#if inputs.config_input}
                <option value="config">
                  From the config: {inputs.config_input.label}{inputs.config_input.connected ? '' : ' (not connected)'}
                </option>
              {/if}
              {#each inputs.devices as name (name)}
                <option value={name}>{name}</option>
              {/each}
            </select>
            {#if configInputMissing}
              <p class="problem" data-testid="not-connected">
                “{inputs.config_input?.label}” is not connected. Connect it and reload the devices, or choose another input.
              </p>
            {/if}
            {#if inputs.problem}
              <p class="problem" role="alert">{inputs.problem} Configs with a file as input still work.</p>
            {/if}
            <p class="small muted">The choice applies to the next Session; the config file is not changed.</p>
            <div class="meter-box" data-testid="preview">
              {#if level?.source === 'file'}
                <p>File: <strong data-testid="input-file">{level.file}</strong></p>
              {:else if level?.source === 'preview'}
                {#if level.problem}
                  <p class="problem" data-testid="preview-problem">{level.problem}</p>
                {:else}
                  <p class="small">Level of <strong>{level.device}</strong> (not recorded)</p>
                  <LevelMeter value={level.dbfs} noSignal={!!level.no_signal} tooLoud={!!level.too_loud} label="Level of {level.device}" />
                {/if}
              {/if}
            </div>
          {/if}
        </section>
      </div>
    </div>
  {/if}
  {/if}
</div>

<style>
  .page {
    max-width: 1400px;
    margin: 0 auto;
    padding: 12px 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .top {
    display: flex;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
  }
  h1 {
    margin: 0;
    font-size: 18px;
    line-height: 1.2;
  }
  .muted {
    color: var(--text-muted);
  }
  .small {
    font-size: 14px;
  }
  .state {
    display: flex;
    align-items: center;
    gap: 12px;
    flex: 1;
    flex-wrap: wrap;
  }
  .cfg {
    font-weight: 700;
  }
  .actions {
    display: flex;
    gap: 8px;
    align-items: center;
  }
  .confirm {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 8px;
    border: 2px solid var(--error);
    border-radius: 8px;
    background: var(--bg);
    font-weight: 600;
  }
  .banner {
    padding: 8px 12px;
    border: 2px solid var(--error);
    border-radius: 8px;
    background: var(--bg);
  }
  .action-error {
    margin: 0;
    color: var(--error);
    font-weight: 600;
  }
  .controls {
    display: flex;
    align-items: flex-end;
    gap: 24px;
    flex-wrap: wrap;
  }
  .switch {
    margin: 0;
    padding: 0;
    border: 0;
  }
  .switch legend {
    padding: 0;
    font-size: 14px;
    font-weight: 600;
  }
  .segments {
    display: flex;
    gap: 0;
    margin-top: 4px;
  }
  .segment {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-width: 160px;
    min-height: 56px;
    padding: 4px 20px;
    border: 2px solid var(--border);
    background: var(--bg);
    font-size: 20px;
    font-weight: 700;
    cursor: pointer;
  }
  .segment:first-child {
    border-radius: 8px 0 0 8px;
  }
  .segment:last-of-type {
    border-radius: 0 8px 8px 0;
    margin-left: -2px;
  }
  .segment.active {
    border-color: var(--accent);
    background: var(--accent);
    color: var(--on-accent);
    z-index: 1;
  }
  .segment input {
    position: absolute;
    opacity: 0;
    inset: 0;
    margin: 0;
    cursor: pointer;
  }
  .segment:has(input:focus-visible) {
    outline: 3px solid var(--text);
    outline-offset: 2px;
  }
  .segment .hint {
    font-size: 14px;
    font-weight: 500;
  }
  .switch:disabled .segment {
    cursor: not-allowed;
    opacity: 0.6;
  }
  .original {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .original .btn {
    min-height: 56px;
  }
  .links {
    margin: 0 0 0 auto;
  }
  a {
    color: var(--accent);
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
  }
  .name {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .big {
    margin: 0;
    font-size: 24px;
    font-weight: 700;
    line-height: 1.2;
  }
  .unit {
    font-family: var(--font-ui);
    font-size: 14px;
    font-weight: 500;
  }
  .lag {
    display: flex;
    gap: 24px;
    align-items: flex-start;
  }
  .lag-now {
    display: flex;
    flex-direction: column;
  }
  .lag-warning .level-text {
    color: var(--warn);
    font-weight: 700;
  }
  .lag-critical .level-text {
    color: var(--error);
    font-weight: 700;
  }
  .stats {
    display: flex;
    gap: 24px;
    margin: 0;
  }
  .stats dt {
    font-size: 14px;
    color: var(--text-muted);
  }
  .stats dd {
    margin: 0;
    font-size: 20px;
    font-weight: 700;
  }
  .records {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .prep {
    display: grid;
    grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
    gap: 12px;
    align-items: start;
  }
  .col {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .panel {
    padding: 12px 16px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
  }
  .panel h2 {
    margin: 0 0 8px;
    font-size: 18px;
    line-height: 1.2;
  }
  .panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }
  .panel-head h2 {
    margin: 0;
  }
  .error-panel {
    border: 2px solid var(--error);
  }
  .problem {
    color: var(--error);
    font-weight: 600;
  }
  .configs {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin: 0;
    padding: 0;
    border: 0;
  }
  .config {
    display: flex;
    gap: 12px;
    align-items: flex-start;
    padding: 8px 12px;
    border: 2px solid var(--border);
    border-radius: 8px;
    cursor: pointer;
  }
  .config.selected {
    border-color: var(--accent);
  }
  .config.invalid {
    cursor: default;
  }
  .config input {
    margin-top: 5px;
    width: 18px;
    height: 18px;
  }
  .config-body {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .config-name {
    font-weight: 700;
  }
  .issues {
    display: flex;
    flex-direction: column;
    color: var(--error);
    font-size: 14px;
    font-weight: 600;
  }
  .issue {
    font-weight: 500;
    color: var(--text);
  }
  .note {
    color: var(--text-muted);
  }
  .field-label {
    display: block;
    font-weight: 600;
    margin-bottom: 4px;
  }
  select {
    width: 100%;
    min-height: 40px;
    padding: 6px 8px;
    border: 2px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
  }
  .meter-box {
    min-height: 48px;
  }
  .summary {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px 16px;
    margin: 0;
  }
  .summary dt {
    font-size: 14px;
    color: var(--text-muted);
  }
  .summary dd {
    margin: 0;
    font-weight: 700;
  }
  .summary .full {
    grid-column: 1 / -1;
  }
  .path {
    overflow-wrap: anywhere;
    font-weight: 500;
  }
  .cause {
    margin: 0 0 8px;
  }
  code {
    font-family: var(--font-num);
    font-size: 14px;
  }
  .problems {
    margin: 0 0 8px;
    padding-left: 20px;
  }
  .row-actions {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    margin: 8px 0;
  }
  .cloud-notice {
    border: 2px solid var(--accent);
  }
  .cloud-notice p {
    margin: 0 0 4px;
  }
  .cloud-tag {
    font-weight: 600;
  }
  .cost-bar {
    height: 10px;
    border: 1px solid var(--border);
    border-radius: 5px;
    overflow: hidden;
    background: var(--surface);
  }
  .cost-bar span {
    display: block;
    height: 100%;
    background: var(--ok);
  }
  .cost-bar.cost-warning span {
    background: var(--warn);
  }
  .cost-bar.cost-reached span {
    background: var(--error);
  }
  .cost-text {
    margin: 0;
    font-weight: 600;
  }
  .cost-text.cost-warning {
    color: var(--warn);
  }
  .cost-text.cost-reached {
    color: var(--error);
  }
</style>
