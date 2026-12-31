<script lang="ts">
  import { onMount } from 'svelte'
  import { api, HttpError, type AuthStatus } from './api'
  import Dashboard from './Dashboard.svelte'
  import Login from './Login.svelte'

  type Gate =
    | { kind: 'loading' }
    | { kind: 'locked'; missing: string[] }
    | { kind: 'login'; retryAfter: number }
    | { kind: 'in' }
    | { kind: 'unreachable' }

  let gate: Gate = $state({ kind: 'loading' })

  async function check() {
    try {
      const status: AuthStatus = await api.status()
      if (status.locked.length) gate = { kind: 'locked', missing: status.locked }
      else if (status.logged_in) gate = { kind: 'in' }
      else gate = { kind: 'login', retryAfter: status.retry_after_s }
    } catch (error) {
      if (error instanceof HttpError && error.status === 503) {
        const body = error.body as { detail?: { locked?: string[] } }
        gate = { kind: 'locked', missing: body.detail?.locked ?? [] }
      } else {
        gate = { kind: 'unreachable' }
        setTimeout(check, 2000)
      }
    }
  }

  onMount(check)
</script>

{#if gate.kind === 'loading'}
  <main class="center"><p role="status">Loading…</p></main>
{:else if gate.kind === 'locked'}
  <main class="center">
    <h1>Audio Translator · Operator</h1>
    <div class="notice" role="alert">
      <h2>The Operator view is locked</h2>
      <p>
        {gate.missing.join(' and ')}
        {gate.missing.length === 1 ? 'is' : 'are'} not set or still the example value from
        <code>.env.example</code>. Set {gate.missing.length === 1 ? 'it' : 'them'} in the environment of
        the app and restart it (see <code>docs/venue.md</code>).
      </p>
      <p>The Listener page and the QR page work anyway.</p>
    </div>
  </main>
{:else if gate.kind === 'unreachable'}
  <main class="center">
    <h1>Audio Translator · Operator</h1>
    <p role="alert">The app cannot be reached. Trying again…</p>
  </main>
{:else if gate.kind === 'login'}
  <Login retryAfter={gate.retryAfter} onLoggedIn={() => (gate = { kind: 'in' })} />
{:else}
  <Dashboard onLoggedOut={() => (gate = { kind: 'login', retryAfter: 0 })} />
{/if}

<style>
  .center {
    max-width: 560px;
    margin: 64px auto;
    padding: 0 16px;
  }
  h1 {
    font-size: 24px;
    line-height: 1.2;
  }
  .notice {
    padding: 16px;
    border: 2px solid var(--error);
    border-radius: 8px;
    background: var(--bg);
  }
  .notice h2 {
    margin-top: 0;
    font-size: 18px;
  }
</style>
