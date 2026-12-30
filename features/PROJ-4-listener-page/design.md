# Design: PROJ-4 Listener page

**Spec:** [spec.md](spec.md)

## A) Komponenten

```
audio-translator session --config …   (ein Prozess, wie bisher)
+-- Startprüfungen (nur mit eingeschalteter Auslieferung, vor den Records)
|   +-- Echtzeit? (kein --fast, keine simulierte Uhr)
|   +-- Adresse: aus der Config oder selbst ermittelt (alle Kandidaten werden genannt)
|   +-- Schlüssel vorhanden? Entwicklungsschlüssel nur für localhost
|   +-- Port der Seite frei? (wird sofort belegt und bis zum Ende gehalten)
|   +-- LiveKit erreichbar und Schlüssel passend? (höchstens 5 s)
+-- Session (Pipeline aus PROJ-1/PROJ-3, unverändert)
|   +-- Ausgaben: Audiodatei, optional Lautsprecher, NEU: LiveKit-Ausgabe
|   +-- meldet den Zustand des Language Channels (Live / Passthrough) nach außen
+-- Auslieferung an Listener
|   +-- Sender: ein „Publisher" im LiveKit-Raum der Session, eine Tonspur pro Language Channel,
|   |   schickt durchgehend Ton (auch Stille), Zustand als Attribut am Publisher
|   |   (Kanal live/passthrough, Session running/ended); verbindet sich nach Ausfällen
|   |   selbst wieder (alle 2 s), ohne die Session aufzuhalten
|   +-- Web-Server (FastAPI im selben Prozess, nur solange die Session läuft)
|       +-- Listener-Seite  /        (statische Svelte-Seite)
|       +-- QR-Seite        /qr      (statische Svelte-Seite)
|       +-- Session-Infos   (Kanäle, Adresse, LiveKit-Adresse, WLAN-Angaben)
|       +-- Zugangsschlüssel für Listener (nur zuhören, unsichtbar für andere)
|       +-- QR-Codes als SVG (Listener-Seite, WLAN)
+-- Terminal: Adresse der Listener-Seite, Adresse der QR-Seite, QR-Code als Text

Listener-Seite (Handy)
+-- Kanalliste: Sprachname in eigener Sprache + Kürzel (auch bei nur einem Channel)
+-- Hörseite
|   +-- Channel-Name (groß)
|   +-- Kopfhörer-Hinweis
|   +-- Status-Pille mit Symbol und Text (Verbinde … / Live / Originalton / Verbindung verloren),
|   |   für Screenreader als Live-Region
|   +-- Hauptschaltfläche „Übersetzung hören" ↔ „Übersetzung stoppen"
|   +-- „Sprache wechseln" (nur bei mehreren Channels)
+-- Endseite „Die Session ist beendet"
+-- Meldungen: keine Session, Browser ohne nötige Audiotechnik

QR-Seite (Beamer / Ausdruck, hell)
+-- Schritt 1 (nur mit WLAN-Angaben): WLAN-QR-Code, Name und Passwort als Text
+-- Schritt 2 (bzw. einziger Schritt): großer QR-Code der Listener-Seite, Adresse als Text
+-- Kurzanleitung Deutsch und Englisch nebeneinander

audio-translator loadtest   (neuer Befehl)
+-- holt wie ein Browser Session-Infos und Schlüssel von der Listener-Seite
+-- verbindet N simulierte Listener (Standard 200) für D Sekunden (Standard 300)
+-- Bericht: verbunden, dauerhaft ausgefallen, Audioverlust in %, Exit-Code
```

## B) Datenmodell

Neu in der Session-Config, Abschnitt `listeners` (fehlt er, ist die Auslieferung aus, AK-2):
- `enabled`: Auslieferung ein/aus (Standard aus)
- `address`: Adresse für Seite, QR-Code und LiveKit-Verbindung der Handys (optional, sonst selbst ermittelt)
- `port`: Port der Seite (Standard `$PORT`, sonst 8000)
- `wifi`: optional `ssid`, `password`, `security` (WPA, WEP oder offen) für den WLAN-QR-Code

Aus der Umgebung (Geheimnisse nie in der Config): `LIVEKIT_URL` (Standard `ws://localhost:7880`), `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.

Der LiveKit-Raum heißt wie die Session-ID; die Tonspur heißt wie die Zielsprache (z. B. `en`). Der Zustand steht als Attribut am Publisher: `session` = `running` / `ended`, `channel.<sprache>` = `live` / `passthrough`.

Gespeichert wird nichts Neues über Listener: kein Log-Eintrag pro Listener, keine IP-Adressen, keine Cookies. Das Log hält nur Zustände der Auslieferung fest (verbunden, LiveKit ausgefallen, LiveKit zurück, beendet).

## C) Technische Entscheidungen

- **Die Seite läuft im `session`-Befehl mit:** So wie in der Spec entschieden. Web-Server und Session teilen sich einen Prozess und eine Ereignisschleife; der Web-Server endet mit der Session.
- **Auslieferung ist eine weitere Ausgabe der Session:** Wie Audiodatei und Lautsprecher bekommt sie den Ton zum Zeitpunkt der Wiedergabe. Ist LiveKit weg, wird der Ton verworfen (es wird nichts nachgeholt), die Session merkt davon nichts (AK-28).
- **Durchgehend Ton senden, auch Stille:** Dann kann die Seite einen Verbindungsabbruch daran erkennen, dass keine Daten mehr ankommen (AK-27), ohne dass Sprechpausen als Abbruch gelten (AK-23).
- **Zustand über LiveKit statt eigener Verbindung:** Der Zustand reist mit dem Ton. Neue Listener bekommen ihn beim Beitreten sofort (AK-25), und das Ende („Session beendet") kommt an, auch wenn der Web-Server danach schon aus ist (AK-30).
- **Listener sind unsichtbar und dürfen nur hören:** Ihr Zugangsschlüssel erlaubt nur Abonnieren, kein Senden von Ton oder Daten, und sie sind für andere verborgen (AK-34). Die Kennung im Schlüssel ist eine Zufallszahl pro Verbindung, nichts über das Gerät.
- **Startprüfungen vor den Records:** Alle Fehler (Uhr, Adresse, Schlüssel, Port, LiveKit) brechen ab, bevor ein Session-Ordner entsteht (AK-3 bis AK-6, AK-37, EC-9). Der Port wird gleich belegt und an den Web-Server übergeben, damit ihn niemand dazwischen wegnimmt.
- **Adresse ermitteln:** Alle IPv4-Adressen der Netzwerkkarten außer localhost und Notfalladressen; bevorzugt wird die Adresse, über die die Maschine ins Netz geht. Alle Kandidaten und die gewählte stehen im Terminal (AK-7).
- **Entwicklungsschlüssel nur für localhost:** Die bekannten Schlüssel aus `livekit-server --dev` (`devkey` / `secret`) sind öffentlich; mit einer anderen Adresse als localhost bricht der Befehl ab (AK-37).
- **QR-Codes auf dem Server erzeugt (SVG):** gestochen scharf auf Beamer und Papier, auch im Terminal als Text, und dieselbe Bibliothek für alles. Sonderzeichen im WLAN werden nach dem WLAN-QR-Standard maskiert (AK-14).
- **Listener-Seite und QR-Seite als zwei Einstiege der Svelte-App:** wie in `docs/stack.md` vorgesehen; keine Inhalte aus dem Internet, Systemschriften, alles vom eigenen Server (AK-35).
- **Wiederverbinden auf der Seite:** zuerst der eingebaute Mechanismus von `livekit-client`; scheitert der, versucht die Seite es alle 2 s neu, bis der Listener stoppt (AK-27, AK-29, EC-4). Stoppt der Browser die Wiedergabe (Anruf), versucht die Seite weiterzuspielen; geht das nicht, zeigt sie wieder „Übersetzung hören" und nie `Live` (AK-26).
- **Lasttest als eigener Befehl mit dem LiveKit-SDK für Python:** simuliert echte Listener über denselben Weg wie die Seite (Schlüssel von der Seite holen, Tonspur abonnieren). Der Audioverlust wird aus den Empfangsstatistiken (verlorene Pakete) berechnet.
- **Echter LiveKit-Server in den Checks:** Die Factory-Umgebung hat kein Docker, kann aber das LiveKit-Programm in genau der Version aus `docker-compose.yml` herunterladen (mit Prüfsumme). Das passiert im Installationsschritt; Tests mit echter Auslieferung finden es dort. Fehlt es lokal, werden diese Tests übersprungen und die Meldung sagt, wie man es holt.
- **Betrieb bei einer Veranstaltung:** zweite Compose-Datei bzw. LiveKit-Config mit eigenen Schlüsseln aus `.env` und im Netz erreichbaren Ports; Anleitung in `docs/venue.md`.

## D) Abhängigkeiten

Python:
- `livekit` (LiveKit-SDK: Tonspur senden, im Lasttest empfangen)
- `livekit-api` (Zugangsschlüssel erzeugen, Erreichbarkeit und Schlüssel prüfen)
- `segno` (QR-Codes als SVG und im Terminal, ohne weitere Abhängigkeiten)
- `ifaddr` (Netzwerkadressen der Maschine auflisten, klein, ohne weitere Abhängigkeiten)
- Entwicklung: `zxing-cpp` (QR-Codes in Tests maschinell lesen, AK-14)

Frontend:
- `livekit-client` (Ton im Browser empfangen)
- Entwicklung: `@axe-core/playwright` (Barrierefreiheit prüfen, AK-22), `jsqr` und `pngjs` (QR-Codes im Screenshot lesen)

Werkzeug: `livekit-server` 1.14.1 als Programm für Tests ohne Docker (Skript mit Prüfsumme).

## E) Backend nötig?

Ja, weil die Listener-Seite Zugangsschlüssel für LiveKit braucht (sie dürfen nur auf dem Server mit dem geheimen Schlüssel erzeugt werden) und die Session ihren Ton und Zustand an LiveKit schicken muss. Keine Datenbank, kein Login.

## Decision Log

- **Zustand als Attribut am Publisher** | **Alternative:** eigener Ereignis-Strom vom Web-Server (Server-Sent Events) | **Abwägung:** Ein zweiter Kanal kann vom Ton abweichen und endet mit dem Web-Server; LiveKit liefert Zustand und Ton gemeinsam und meldet neuen Listenern den aktuellen Stand sofort. (2026-12-30)
- **LiveKit-Programm statt Docker in den Checks** | **Alternative:** alle Kriterien mit echter Auslieferung nur lokal prüfen | **Abwägung:** Herunterladen macht den Installationsschritt abhängig vom Netz, dafür sind Verzögerung, Wiederverbinden und Lasttest in jedem Lauf echt geprüft. (2026-12-30)
- **Ton verwerfen, solange LiveKit weg ist** | **Alternative:** puffern und nachliefern | **Abwägung:** Die Spec verlangt die Live-Position; Puffern würde Listener dauerhaft verzögern. (2026-12-30)
- **Entwicklungsschlüssel nur mit localhost** | **Alternative:** nur warnen | **Abwägung:** AK-37 verlangt den Abbruch; für die Entwicklung reicht `address: localhost`. (2026-12-30)
- **Status erst nach „Übersetzung hören"** | **Alternative:** schon vor dem Start mit LiveKit verbinden und den Status zeigen | **Abwägung:** Vor dem Start gibt es keine Wiedergabe, ein `Live` wäre irreführend (AK-26); nach dem Antippen erscheint bei Passthrough sofort `Originalton` (AK-25). (2026-12-30)

## Umsetzung

- **Backend:** neues Paket `src/audio_translator/listeners/` (Startprüfungen, Netzwerkadresse, QR-Codes, Publisher mit Audio-Feed, Web-API, Ablaufsteuerung, Lasttest). Der `session`-Befehl startet mit `listeners.enabled` zuerst die Prüfungen, dann die LiveKit-Verbindung, dann die Records, dann den Web-Server; Exit-Code 4, wenn die Auslieferung nicht starten kann. Die Session meldet Beginn und Ende von Passthrough über einen kleinen Rückruf (`on_passthrough`); sonst ist die Pipeline unverändert.
- **Frontend:** zwei Einstiege (`index.html` → Listener-Seite, `qr.html` → QR-Seite). Der Status wird aus Beobachtungen abgeleitet (verbunden, Tonspur da, Pakete kommen an, Wiedergabe läuft, Attribute des Publishers) und ist als reine Funktion getestet.
- **Abweichungen vom Plan:**
  - livekit-Python-SDK 1.1.x statt 1.4: COMET (Extra `comet`) verlangt protobuf < 5, neuere SDK-Versionen protobuf ≥ 5.
  - Der Publisher braucht das Recht, eigene Attribute zu setzen; Listener haben es nicht.
  - Nach dem letzten Ton wartet die Session 0,5 s, bevor sie „beendet" meldet, damit die Pufferspeicher der Handys den letzten Ton noch abspielen.
  - QR-Codes in UTF-8 ohne ECI, weil Handy-Kameras Umlaute sonst falsch lesen.
  - `.factory/setup.json`: `install` holt das LiveKit-Programm, `dev` startet `scripts/dev-listeners.sh` (LiveKit plus 90-Minuten-Demo mit Passthrough von Sekunde 60 bis 80).
- **Betrieb:** `docs/venue.md`, `docker-compose.venue.yml`, `config/livekit-venue.yaml`.
