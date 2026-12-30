# Running at an event (Listener delivery, PROJ-4)

Listeners scan a QR code and hear the Language Channel on their phone, without an app or a
login. One machine at the venue runs the LiveKit server and the `session` command; phones reach
it over the venue Wi-Fi with plain HTTP. Nothing needs the internet.

```
phones ──Wi-Fi──► venue network ──► this machine
                                    ├─ Listener page + QR page   (port 8000, TCP)
                                    └─ LiveKit server            (7880 TCP, 7881 TCP, 7882 UDP)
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
2. **Address of the machine in the venue network**, e.g. `192.168.1.20`. The session command
   prints all addresses it finds and the one it uses. Set it in `.env` as `LIVEKIT_NODE_IP`
   (LiveKit tells the phones where to send audio) and, if the machine has several networks,
   in the Session config as `listeners.address`.
3. **Install and build** (once): `uv sync`, `npm --prefix frontend ci`,
   `npm --prefix frontend run build`.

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

## 3. Start the Session

The Session config needs a `listeners` section (see [`config/README.md`](../config/README.md)):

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
set -a; . ./.env; set +a     # LIVEKIT_URL stays ws://localhost:7880 on this machine
uv run audio-translator session --config config/my-event.yaml
```

Before anything starts, the command checks: real time (no `--fast`), the address, the keys
(present, not the development keys on the network, accepted by LiveKit), the port of the page,
and that LiveKit answers within 5 s. If a check fails it stops with a message and exit code 4,
and no Records are written. Once running it prints the address of the Listener page, the address
of the QR page and a QR code.

During the Session a LiveKit failure does not stop the translation or the Records; the log notes
`listener delivery: LiveKit connection lost` and `... connection back`, and the pages play on by
themselves once LiveKit is back. Ctrl+C ends the Session: the pages show "The Session has ended".

## 4. Ports and firewall

Open these ports on the machine for the venue network (and only there):

| Port | Protocol | What |
|---|---|---|
| 8000 (`listeners.port`) | TCP | Listener page, QR page, keys for Listeners |
| 7880 | TCP | LiveKit signalling (WebSocket) |
| 7881 | TCP | LiveKit audio over TCP (fallback if UDP is blocked) |
| 7882 | UDP | LiveKit audio over UDP (normal case) |

Example with `ufw`: `sudo ufw allow from 192.168.1.0/24 to any port 8000,7880,7881 proto tcp`
and `sudo ufw allow from 192.168.1.0/24 to any port 7882 proto udp`.

## 5. QR page

Open the QR page (`http://<address>:8000/qr`) on the projector or print it (one A4 page). With
`listeners.wifi` it shows the Wi-Fi QR code as step 1, because the page is only reachable from the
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

With a Session running (e.g. a long demo talk), start from a second machine in the same network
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

The pages set no cookies and load nothing from the internet. They also use no STUN or TURN
servers: LiveKit offers public ones (Google, Twilio) by default, the Listener page ignores them,
so no third party sees a phone's IP address. Phones reach LiveKit directly in the venue Wi-Fi. Neither the log nor the Records
contain IP addresses or anything else about Listeners; each connection gets a random identity
that is not stored. LiveKit's own log (its container or terminal) does contain connection details
of phones: do not keep it after the event.

## 9. Checklist on site

- [ ] `.env` with own keys, `LIVEKIT_NODE_IP` set
- [ ] LiveKit running (`curl http://<address>:7880` answers `OK`)
- [ ] Session started, addresses printed, QR page on the projector
- [ ] iPhone (Safari) and Android (Chrome): scan, choose the language, "Start listening", hear it
      on headphones; lock the screen for some minutes, audio goes on
- [ ] Load test passed
