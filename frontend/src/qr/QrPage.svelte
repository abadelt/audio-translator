<script lang="ts">
  import { onMount } from 'svelte'
  import { fetchQr, NoSessionError, type QrInfo } from '../lib/api'

  let info: QrInfo | null = $state(null)
  let problem: string | null = $state(null)

  onMount(async () => {
    try {
      info = await fetchQr()
    } catch (error) {
      problem =
        error instanceof NoSessionError
          ? 'Keine Session aktiv. · No Session is running.'
          : 'Die Session ist nicht erreichbar. · The Session cannot be reached.'
    }
  })

  const security: Record<string, string> = { WPA: 'WPA/WPA2', WEP: 'WEP', nopass: 'offen · open' }
</script>

<main class:with-wifi={info?.wifi}>
  <header>
    <h1>
      <span lang="de">Live-Übersetzung auf dem Handy</span>
      <span class="en" lang="en">Live translation on your phone</span>
    </h1>
  </header>

  {#if problem}
    <p class="problem" role="alert">{problem}</p>
  {:else if info}
    <div class="steps">
      {#if info.wifi}
        <section class="step wifi" aria-labelledby="step-wifi">
          <h2 id="step-wifi">
            <span class="no" aria-hidden="true">1</span>
            <span>
              <span lang="de">WLAN verbinden</span>
              <span class="en" lang="en">Connect to Wi-Fi</span>
            </span>
          </h2>
          <img class="qr" src="/api/qr/wifi.svg" alt="WLAN-QR-Code · Wi-Fi QR code: {info.wifi.ssid}" />
          <dl>
            <dt><span lang="de">Name</span> · <span lang="en">Network</span></dt>
            <dd class="mono">{info.wifi.ssid}</dd>
            {#if info.wifi.password}
              <dt><span lang="de">Passwort</span> · <span lang="en">Password</span></dt>
              <dd class="mono">{info.wifi.password}</dd>
            {/if}
            <dt><span lang="de">Sicherheit</span> · <span lang="en">Security</span></dt>
            <dd>{security[info.wifi.security] ?? info.wifi.security}</dd>
          </dl>
        </section>
      {/if}

      <section class="step listen" aria-labelledby="step-listen">
        <h2 id="step-listen">
          {#if info.wifi}<span class="no" aria-hidden="true">2</span>{/if}
          <span>
            <span lang="de">Seite öffnen</span>
            <span class="en" lang="en">Open the page</span>
          </span>
        </h2>
        <img class="qr" src="/api/qr/listener.svg" alt="QR-Code · QR code: {info.listener_url}" />
        <p class="url mono">{info.listener_url}</p>
      </section>

      <section class="howto" aria-label="Anleitung · Instructions">
        <ol lang="de">
          <li>Mit der Kamera den QR-Code scannen.</li>
          <li>Sprache wählen.</li>
          <li>„Übersetzung hören" antippen.</li>
          <li>Kopfhörer benutzen.</li>
        </ol>
        <ol class="en" lang="en">
          <li>Scan the QR code with your camera.</li>
          <li>Choose your language.</li>
          <li>Tap "Start listening".</li>
          <li>Use headphones.</li>
        </ol>
        <p class="note">
          <span lang="de">Ohne App und ohne Anmeldung.</span>
          <span class="en" lang="en">No app, no sign-in.</span>
        </p>
      </section>
    </div>
  {:else}
    <p role="status">Lade … · Loading…</p>
  {/if}
</main>

<style>
  :global(html),
  :global(body) {
    margin: 0;
    background: #ffffff;
    color: #16181d;
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    line-height: 1.3;
  }
  :global(*) {
    box-sizing: border-box;
  }
  main {
    height: 100vh;
    display: flex;
    flex-direction: column;
    padding: 3vh 3vw;
    gap: 2vh;
    overflow: hidden;
  }
  header h1 {
    margin: 0;
    font-size: clamp(24px, 4.2vh, 48px);
    line-height: 1.15;
    display: flex;
    flex-wrap: wrap;
    gap: 0 0.6em;
  }
  .en {
    color: #5b6270;
  }
  h1 .en {
    font-weight: 500;
  }
  .steps {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 3vw;
    align-items: start;
  }
  .with-wifi .steps {
    grid-template-columns: auto auto 1fr;
  }
  .step {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 1.2vh;
    min-height: 0;
  }
  h2 {
    margin: 0;
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: clamp(20px, 3.2vh, 36px);
    align-self: stretch;
  }
  h2 > span:last-child {
    display: flex;
    flex-direction: column;
  }
  .no {
    display: inline-grid;
    place-items: center;
    flex: none;
    width: 1.6em;
    height: 1.6em;
    border-radius: 999px;
    background: #16181d;
    color: #ffffff;
  }
  .qr {
    display: block;
    width: min(56vh, 40vw);
    height: auto;
    aspect-ratio: 1;
    background: #ffffff;
  }
  .with-wifi .wifi .qr {
    width: min(36vh, 26vw);
  }
  .with-wifi .listen .qr {
    width: min(52vh, 32vw);
  }
  .url {
    margin: 0;
    font-size: clamp(18px, 3.4vh, 40px);
    font-weight: 700;
    word-break: break-all;
    text-align: center;
  }
  dl {
    margin: 0;
    display: grid;
    grid-template-columns: auto auto;
    gap: 0.3em 1em;
    font-size: clamp(16px, 2.6vh, 30px);
  }
  dt {
    color: #5b6270;
  }
  dd {
    margin: 0;
    font-weight: 700;
    word-break: break-all;
  }
  .mono {
    font-family: ui-monospace, 'SF Mono', Menlo, Consolas, monospace;
  }
  .howto {
    font-size: clamp(16px, 2.8vh, 32px);
    align-self: center;
  }
  .howto ol {
    margin: 0 0 1.5vh;
    padding-left: 1.4em;
  }
  .note {
    margin: 0;
    display: flex;
    flex-direction: column;
  }
  .problem {
    font-size: 32px;
  }

  @media (max-aspect-ratio: 1/1) {
    main {
      height: auto;
      overflow: visible;
    }
    .steps,
    .with-wifi .steps {
      grid-template-columns: 1fr;
    }
    .qr,
    .with-wifi .wifi .qr,
    .with-wifi .listen .qr {
      width: min(80vw, 60vh);
    }
  }

  @media print {
    @page {
      size: A4 portrait;
      margin: 12mm;
    }
    main {
      height: auto;
      min-height: 0;
      padding: 0;
      gap: 6mm;
      overflow: visible;
    }
    header h1 {
      font-size: 20pt;
    }
    h2 {
      font-size: 16pt;
    }
    .steps,
    .with-wifi .steps {
      grid-template-columns: 1fr 1fr;
      gap: 8mm;
    }
    .listen {
      grid-column: 1 / -1;
      grid-row: 1;
    }
    .with-wifi .listen {
      grid-column: 2;
    }
    .qr,
    .with-wifi .listen .qr {
      width: 90mm;
    }
    .with-wifi .wifi .qr {
      width: 70mm;
    }
    .with-wifi .listen .qr {
      width: 80mm;
    }
    .url {
      font-size: 14pt;
    }
    dl,
    .howto {
      font-size: 12pt;
    }
    .howto {
      grid-column: 1 / -1;
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8mm;
    }
    .note {
      grid-column: 1 / -1;
    }
  }
</style>
