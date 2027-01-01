# Running at an event (Operator view PROJ-5, Listener delivery PROJ-4)

Listeners scan a QR code and hear the Language Channel on their phone, without an app or a
login. One machine at the venue runs the LiveKit server and the web app (`audio-translator`);
the Operator starts, watches and stops the Session in the browser on that machine. Phones reach
it over the venue Wi-Fi with plain HTTP. Nothing needs the internet, except Sessions with the
Mistral cloud engines (section 1a).

```
phones ──Wi-Fi──► venue network ──► this machine
                                    ├─ web app: Listener page, QR page   (port 8000, TCP)
                                    │           Operator view /operator  (this machine only)
                                    └─ LiveKit server                    (7880 TCP, 7881 TCP, 7882 UDP)
```

## 1. Before the event

1. **Own LiveKit keys.** The development keys (`devkey` / `secret`) are public; the session
   command refuses them as soon as it delivers to the network (not just `localhost`).
   Create a key pair and put it into `.env` (never commit it):

   ```bash
   cp .env.example .env
   python3 -c "import secrets; print('LIVEKIT_API_KEY=at-' + secrets.token_hex(6)); print('LIVEKIT_API_SECRET=' + secrets.token_urlsafe(32))"
   ```

   Copy both lines into `.env`.
2. **Operator password and cookie key.** The Operator view is locked until both are set; the
   example values from `.env.example` count as not set. Choose a password the Operator can type
   and a long random key for the login cookie, and put both into `.env`:

   ```bash
   python3 -c "import secrets; print('SESSION_SECRET=' + secrets.token_urlsafe(32))"
   # OPERATOR_PASSWORD=<a password of your choice>
   ```

   A login lasts 12 hours (also across restarts of the app). Changing the password ends all
   logins. Five wrong passwords in a row lock the login for 30 seconds.
3. **Address of the machine in the venue network**, e.g. `192.168.1.20`. The app prints all
   addresses it finds and the one it uses. Set it in `.env` as `LIVEKIT_NODE_IP` (LiveKit tells
   the phones where to send audio) and, if the machine has several networks, as `AT_ADDRESS`.
4. **Session configs** in the config folder (`AT_CONFIG_DIR`, default `config/`): one YAML file
   per prepared Session with engines, time limits and `listeners: {enabled: true}` (see
   [`config/README.md`](../config/README.md)). The Operator only chooses among them; the audio
   input can be changed in the browser. Optional guest Wi-Fi for the QR page: `AT_WIFI_SSID`,
   `AT_WIFI_PASSWORD` (and `AT_WIFI_SECURITY`: `WPA`, `WEP` or `nopass`).
5. **Install and build** (once): `uv sync` (with a microphone or mixing desk:
   `uv sync --extra audio`), `npm --prefix frontend ci`, `npm --prefix frontend run build`.

## 1a. Mistral cloud engines (PROJ-6, only for configs with `engine: mistral`)

With the Mistral engines the speech of the Speaker (audio) and its text go to Mistral at the EU
address `https://api.eu.mistral.ai` for recognition, translation and speech synthesis. The
machine needs internet. Before the first event:

1. **Account for business use.** Create a Mistral account (console.mistral.ai) for your
   organisation, with the terms for business use (not a private account), and a workspace
   for the event.
2. **Turn off training.** In the console (Admin → Privacy / "Data sharing"), switch off that
   Mistral may use inputs and outputs to train its models.
3. **Monthly spending limit.** Set a monthly spending limit for the workspace (Billing →
   Limits), e.g. 50 €. The app also stops each Session at its own budget cap
   (`budget.cap_eur`, default 10 €, see [`config/README.md`](../config/README.md)), but only
   the limit in the console protects the bill.
4. **Set the key.** Create an API key for the workspace and put it into `.env` as
   `MISTRAL_API_KEY=...` (never commit it, never put it into a config). The app reads it only
   from the environment; it never appears in logs, records or the Operator view. Load `.env`
   before starting the app (`set -a; . ./.env; set +a`).
5. **Inform the Speaker.** Tell the Speaker before the event that their talk (voice and text)
   is processed by Mistral in the EU while it runs. The Operator view says so too when such a
   config is chosen ("Audio and text are sent to Mistral (EU) for processing").

At the start of a Session every Mistral service is checked (at most 10 s). If the key, the
credit, a model or a voice is not right, nothing starts and the view names service, cause and
remedy. If Mistral or the internet cannot be reached, the view offers **Try again** and **Start
with original audio** (Passthrough: Listeners hear the Speaker; translation starts as soon as
Mistral answers). The **Cost** tile shows the estimated costs of the Session; at the cap the
Session switches to the original audio until you click **Continue for another €10**.

## 2. Start LiveKit

With Docker (Linux, macOS, Windows):

```bash
set -a; . ./.env; set +a
docker compose -f docker-compose.venue.yml up -d
```

Without Docker: on Linux the pinned binary from the release page, checked by checksum; on macOS
`livekit-server` from the PATH (`brew install livekit`):

```bash
set -a; . ./.env; set +a
LIVEKIT_KEYS="$LIVEKIT_API_KEY: $LIVEKIT_API_SECRET" NODE_IP="$LIVEKIT_NODE_IP" \
  "$(scripts/fetch-livekit-server.sh)" --config config/livekit-venue.yaml
```

For many Listeners on Linux, raise the UDP buffer (LiveKit warns otherwise):
`sudo sysctl -w net.core.rmem_max=5000000 net.core.rmem_default=5000000`.

## 3. Start the app and the Session

```bash
set -a; . ./.env; set +a     # LIVEKIT_URL stays ws://localhost:7880 on this machine
uv run audio-translator
```

The app runs until Ctrl+C, also between Sessions. It prints the address of the Listener page,
the QR page, a QR code and the address of the Operator view. The QR page already shows the final
address before the first Session, so it can be projected or printed early; Listeners who arrive
early read "The Session hasn't started yet" and their page switches by itself once it starts.

On this machine, open **http://localhost:8000/operator** and log in. Then:

1. **Choose a config** from the list. Invalid configs are listed with the field and the reason
   and cannot be started; after editing a file, click "Reload list".
2. **Audio input:** the input of the config is preselected; any connected recording device can
   be chosen instead (for the next Session only, the file is not changed). A device that is not
   connected is marked "not connected". A device plugged in or out while the app runs shows up
   after "Reload devices" (and is checked again at the start); no restart of the app is needed.
   The device list is only read anew while no Session runs. The level meter shows whether sound arrives ("No signal"
   after 5 s of silence, "Too loud" when the input overdrives); nothing is recorded meanwhile.
3. **Start session.** The checks from PROJ-4 run first (real time, address, keys, LiveKit within
   5 s); a failing check shows the cause and what to do, nothing is written, and you can try
   again. Once running, the view shows tiles for the input, each stage, the Listener delivery
   (number of connected Listeners) and the Language Channel with its Lag.
4. **Source Language switch** at the top: when the Speaker switches to the Target Language,
   click it. What was said before is still spoken, then Listeners hear the Speaker directly at
   normal volume. Click back when the Speaker switches back.
5. **"Play original audio"** when the translation runs but makes no sense: Listeners hear the
   original (quieter, with the notice tone) until you click "Resume translation".
6. **Stop session** asks for confirmation in the page. Afterwards the view shows a summary
   (how it ended, Segments, Passthrough, Lag, the Records folder) until the next start.

The Session keeps running when the browser is closed. Ctrl+C in the terminal ends a running
Session in order (Records complete, Listener pages show "The Session has ended") and then the
app; a second Ctrl+C ends at once.

### Operator view from another device (only if needed)

By default the Operator view and its API answer only on this machine; any other device gets
"404 Not Found", even with the right password. To reach it from another laptop, set
`AT_OPERATOR_REMOTE=1` and restart the app; it then warns in the terminal. **Risk:** without
HTTPS the password and the login cookie travel unencrypted, so anyone in the same Wi-Fi could
read them and control the Session. Only do this in a **separate network** for the Operator (own
Wi-Fi or cable, not the guest Wi-Fi of the Listeners).

### Alternative: the `session` command

Without the Operator view, one Session can still run straight from the terminal, as before
PROJ-5 (also without an Operator password). Address, port and Wi-Fi then come from the config:

```yaml
listeners:
  enabled: true
  # address: 192.168.1.20   # optional; without it the address is detected
  port: 8000
  wifi:                     # optional: shown as step 1 on the QR page
    ssid: Conference-Guest
    password: welcome2027
```

```bash
set -a; . ./.env; set +a
uv run audio-translator session --config config/my-event.yaml
```

Before anything starts, the command checks: real time (no `--fast`), the address, the keys
(present, not the development keys on the network, accepted by LiveKit), the port of the page,
and that LiveKit answers within 5 s. If a check fails it stops with a message and exit code 4,
and no Records are written. Once running it prints the address of the Listener page, the address
of the QR page and a QR code. Ctrl+C ends the Session: the pages show "The Session has ended".

In both ways a LiveKit failure during the Session does not stop the translation or the Records;
the log notes `listener delivery: LiveKit connection lost` and `... connection back`, the
Operator view shows the delivery tile as `Failed`, and the pages play on by themselves once
LiveKit is back.

A real microphone or mixer is kept at the Session clock: its own delay is taken over with the
first audio block, time lost on the way (blocks lost by a busy computer, a device clock that
runs a little slow) is filled with silence, and a device that runs fast loses a few samples.
The log notes each of these (`audio input behind the session clock ...`, `audio input ahead of
the session clock ...`) and problems the audio driver reports (`audio input problem`, e.g.
`input overflow`). A few such lines in a long talk are normal; many in a row point to an
overloaded computer or a bad USB connection.

## 4. Ports and firewall

Open these ports on the machine for the venue network (and only there):

| Port | Protocol | What |
|---|---|---|
| 8000 (`PORT`; `listeners.port` with the `session` command) | TCP | Listener page, QR page, keys for Listeners |
| 7880 | TCP | LiveKit signalling (WebSocket) |
| 7881 | TCP | LiveKit audio over TCP (fallback if UDP is blocked) |
| 7882 | UDP | LiveKit audio over UDP (normal case) |

Example with `ufw`: `sudo ufw allow from 192.168.1.0/24 to any port 8000,7880,7881 proto tcp`
and `sudo ufw allow from 192.168.1.0/24 to any port 7882 proto udp`.

## 5. QR page

Open the QR page (`http://<address>:8000/qr`) on the projector or print it (one A4 page). With
the Wi-Fi settings (`AT_WIFI_SSID`; `listeners.wifi` with the `session` command) it shows the Wi-Fi QR code as step 1, because the page is only reachable from the
venue network. **Only put a guest Wi-Fi there**: the password is visible to everyone in the room.

## 6. Wi-Fi at the venue

- Use professional access points (several, spread over the room) instead of a home router; a
  home router usually gives up long before 200 phones.
- Put the machine on a cable to the access point network, not on Wi-Fi itself.
- Make sure phones in the guest Wi-Fi may reach each other's machine ("client isolation" must
  allow the machine, or put the machine in the same network segment).
- Test on site before the event with two or three phones (iPhone and Android), headphones and the
  load test below.

## 7. Load test on the event machine

With a Session running (e.g. a long demo talk started in the Operator view), start from a second machine in the same network
(or on the event machine itself):

```bash
uv run audio-translator loadtest --url http://192.168.1.20:8000/                 # 200 Listeners, 5 minutes
uv run audio-translator loadtest --url http://192.168.1.20:8000/ --listeners 300 --duration 600
```

It reports how many simulated Listeners connected, how many failed permanently, which ones got
no audio or no statistics, which ones needed longer than 10 s to connect, and the audio loss in
percent. It passes (exit code 0) only if all connected, none failed permanently, all got audio
and statistics, none was slow to connect and the loss is below 1 %; otherwise exit code 1. The standard checks only run it with a few Listeners for a few seconds.

## 8. Privacy

The Listener and QR pages set no cookies and load nothing from the internet. They also use no STUN or TURN
servers: LiveKit offers public ones (Google, Twilio) by default, the Listener page ignores them,
so no third party sees a phone's IP address. Phones reach LiveKit directly in the venue Wi-Fi. Neither the log nor the Records
contain IP addresses or anything else about Listeners; each connection gets a random identity
that is not stored. LiveKit's own log (its container or terminal) does contain connection details
of phones: do not keep it after the event.

## 9. Checklist on site

- [ ] `.env` with own keys, `LIVEKIT_NODE_IP`, `OPERATOR_PASSWORD` and `SESSION_SECRET` set
- [ ] LiveKit running (`curl http://<address>:7880` answers `OK`)
- [ ] App started (`uv run audio-translator`), addresses printed, QR page on the projector
- [ ] Operator view: logged in, config chosen, the level meter moves when the Speaker talks
- [ ] Session started, all tiles `OK`
- [ ] iPhone (Safari) and Android (Chrome): scan, choose the language, "Start listening", hear it
      on headphones; lock the screen for some minutes, audio goes on
- [ ] Load test passed
- [ ] With Mistral engines: `MISTRAL_API_KEY` set, training off and monthly spending limit set in
      the console, Speaker informed; the start check passes (no "Checking Mistral…" message
      left, Cost tile shows 0.00 €)
