<script lang="ts">
  import { onDestroy, onMount } from 'svelte'
  import { api, HttpError } from './api'

  let { retryAfter = 0, onLoggedIn }: { retryAfter?: number; onLoggedIn: () => void } = $props()

  let password = $state('')
  let message = $state('')
  let waitUntil = $state(0)
  let now = $state(Date.now())
  let busy = $state(false)
  let input: HTMLInputElement
  let timer: ReturnType<typeof setInterval> | null = null

  const wait = $derived(Math.max(0, Math.ceil((waitUntil - now) / 1000)))

  onMount(() => {
    if (retryAfter > 0) waitUntil = Date.now() + retryAfter * 1000
    timer = setInterval(() => (now = Date.now()), 250)
    input?.focus()
  })
  onDestroy(() => {
    if (timer !== null) clearInterval(timer)
  })

  async function submit(event: SubmitEvent) {
    event.preventDefault()
    if (busy || wait > 0 || !password) return
    busy = true
    message = ''
    try {
      await api.login(password)
      password = ''
      onLoggedIn()
    } catch (error) {
      password = ''
      if (error instanceof HttpError && error.status === 429) {
        const body = error.body as { retry_after_s?: number }
        waitUntil = Date.now() + (body.retry_after_s ?? 30) * 1000
        now = Date.now()
        message = 'Too many wrong passwords.'
      } else if (error instanceof HttpError && error.status === 401) {
        message = 'Wrong password.'
      } else {
        message = 'The app cannot be reached. Try again.'
      }
      input?.focus()
    } finally {
      busy = false
    }
  }
</script>

<main>
  <h1>Audio Translator · Operator</h1>
  <form onsubmit={submit} aria-describedby="login-message">
    <label for="password">Password</label>
    <input
      id="password"
      type="password"
      autocomplete="current-password"
      bind:value={password}
      bind:this={input}
      disabled={wait > 0}
      required
    />
    <button class="btn primary" type="submit" disabled={busy || wait > 0 || !password}>Log in</button>
    <p id="login-message" class="message" role="alert">
      {#if wait > 0}
        {message} Please wait {wait} s before the next try.
      {:else}
        {message}
      {/if}
    </p>
  </form>
</main>

<style>
  main {
    max-width: 400px;
    margin: 96px auto;
    padding: 24px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
  }
  h1 {
    margin: 0 0 24px;
    font-size: 24px;
    line-height: 1.2;
  }
  form {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  label {
    font-weight: 600;
  }
  input {
    min-height: 44px;
    padding: 8px 12px;
    border: 2px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    color: var(--text);
  }
  .message {
    min-height: 24px;
    margin: 8px 0 0;
    color: var(--error);
    font-weight: 600;
  }
</style>
