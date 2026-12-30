# QA-Bericht: PROJ-4 Listener page (#7)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-30 · **Commit:** siehe PR (Checks in `factory-verify`)

## Ergebnis
**Produktionsreif:** Ja, mit manueller Prüfung von AK-36, AK-38, AK-39 und dem vollen Lasttest vor der ersten Veranstaltung
- Akzeptanzkriterien: 35 von 39 automatisiert bestanden, 4 manuell zu prüfen (AK-36, AK-38, AK-39, voller Lasttest aus AK-32)
- Bugs: Critical 0 · High 0 · Medium 0 · Low 0 (offen)

**Offene Frage der Spec, ob die Factory einen echten LiveKit-Server starten kann:** Ja. Docker gibt es in der Factory nicht, aber das LiveKit-Programm in derselben Version wie in `docker-compose.yml` (1.14.1) wird im Installationsschritt heruntergeladen (`scripts/fetch-livekit-server.sh`, mit SHA-256-Prüfung). Alle Tests mit echter Auslieferung laufen damit in den Standard-Checks (Python mit dem LiveKit-SDK als simulierter Listener, Playwright mit Chromium als echter Browser). Fehlt das Programm lokal, werden diese Tests mit einem Hinweis übersprungen.

## Akzeptanzkriterien

### Start der Session mit Auslieferung
- ✅ AK-1: `session` mit `listeners.enabled` liefert über LiveKit aus; ein simulierter Listener empfängt ≥ 95 % des Tons der Ausgabedatei (`test_ak1_session_delivers_the_channel_to_listeners`), der Browser hört ihn (E2E AK-17).
- ✅ AK-2: Ohne `listeners` ist die Auslieferung aus; die Session läuft mit einem toten `LIVEKIT_URL` und ohne Schlüssel normal (`test_ak2_session_without_delivery_needs_no_livekit`), alle bisherigen Tests unverändert grün.
- ✅ AK-3: LiveKit nicht erreichbar → Exit 4 nach < 10 s (Prüfung höchstens 5 s), Meldung nennt Adresse und `docker compose up -d livekit`, keine Records.
- ✅ AK-4: Fehlende Schlüssel werden mit Namen genannt; falsche Schlüssel (Server mit eigenen Schlüsseln) → „do not match", ohne Werte; keine Records.
- ✅ AK-5: `--fast` und `clock: simulated` → Abbruch „Listener delivery needs real time", keine Records.
- ✅ AK-6: Belegter Port → Meldung nennt den Port, keine Records.
- ✅ AK-7: Ohne Adresse wird die Netzwerkadresse ermittelt (nicht localhost), Seite und LiveKit-Adresse für Handys nutzen sie; im Terminal stehen alle Kandidaten und die gewählte (echter Lauf mit eigenen Schlüsseln + Unit-Test mit zwei Netzwerken).
- ✅ AK-8: Adresse aus der Config wird unverändert verwendet (auch Hostnamen).
- ✅ AK-9: Terminal zeigt Adresse der Listener-Seite, der QR-Seite und einen QR-Code.

### QR-Seite
- ✅ AK-10: Großer QR-Code (≥ 400 px bei 1920×1080), Adresse als Text, Anleitung de/en.
- ✅ AK-11: Mit WLAN: Schritt 1 (links, nummeriert) mit WLAN-QR, Name und Passwort.
- ✅ AK-12: Ohne WLAN-Angaben kein WLAN-Bereich.
- ✅ AK-13: 1920×1080 ohne Scrollen, Druck als PDF = genau 1 A4-Seite; QR schwarz auf weiß.
- ✅ AK-14: Beide QR-Codes aus dem Screenshot gelesen (jsQR) ergeben exakt die Adresse bzw. die WLAN-Daten mit `;`, `"`, `:`, `,`, `\`, Umlauten; zusätzlich zxing-Test mit Emoji/€.

### Auswählen und Hören
- ✅ AK-15: Kanalliste ohne Login mit „English" und „EN", auch bei einem Channel.
- ✅ AK-16: Hörseite mit Channel-Name, Kopfhörer-Hinweis, „Übersetzung hören"; Audio pausiert, kein Status.
- ✅ AK-17: Nach dem Antippen `Live` in < 3 s (gemessen ~0,4 s), Ton im Browser messbar, Schaltfläche „Übersetzung stoppen".
- ✅ AK-18: Stoppen: Audio-Element pausiert und ohne Quelle in < 0,5 s; Neustart verbindet neu an der Live-Position.
- ✅ AK-19: Ein Channel: keine „Sprache wechseln"; zwei Channels (API im Test simuliert): zweite, transparente Schaltfläche unter der Hauptschaltfläche, führt zur Kanalliste.
- ✅ AK-20: de-DE → Deutsch, en-US → Englisch, fr-FR → Englisch; `<html lang>` passend.
- ✅ AK-21: 360×640: Channel-Name, Status, Hauptschaltfläche ohne Scrollen sichtbar, alle Schaltflächen ≥ 56 px, keine horizontale Scrollleiste.
- ✅ AK-22: axe-core (WCAG 2.0/2.1/2.2 A/AA) ohne Verstöße auf Kanalliste, Hörseite (Live, Originalton), Endseite, QR-Seite; Status als `role=status`/`aria-live`, Pille mit Symbol und Text.

### Status
- ✅ AK-23 / EC-2: In Sprechpausen bleibt `Live` bei Stille (die Session sendet durchgehend Stille).
- ✅ AK-24: `Originalton` mit Hinweiszeile ≤ 2 s nach „passthrough started" im Log, zurück zu `Live` ≤ 2 s nach „translation back".
- ✅ AK-25: Neuer Listener während Passthrough sieht nur `Originalton`, nie `Live`.
- ✅ AK-26: Pausiert der Browser das Audio, zeigt kein gerendertes Bild `Live` bei pausierter Wiedergabe; die Seite spielt von selbst weiter. Verweigert der Browser das Weiterspielen, erscheint wieder „Übersetzung hören".

### Verbindungsabbruch und Ende
- ✅ AK-27: Netz weg (Browser offline) → `Verbindung verloren` ≤ 5 s, zurück zu `Live` ≤ 10 s ohne Antippen. Zusätzlich LiveKit-Absturz: `Verbindung verloren` ≤ 5 s.
- ✅ AK-28: LiveKit-Absturz (SIGKILL) während der Session: Session endet normal, alle Segmente `ok`, Log hat „LiveKit connection lost" und „connection back" je genau einmal.
- ✅ AK-29: Nach dem Neustart von LiveKit liefert die Session wieder aus (neuer Listener empfängt Ton) und die offene Seite spielt ohne Antippen weiter (≤ 15 s, gemessen ~6–7 s).
- ✅ AK-30: Ende des Eingangs: letzter Ton vollständig beim Listener (≥ 95 % der Ausgabe, letzter Ton vor „ended"); Ctrl+C: Seite zeigt „Die Session ist beendet" ≤ 5 s, nicht `Verbindung verloren`. Auch beim dokumentierten Start über `uv run` (Ctrl+C an die Prozessgruppe, uv leitet das Signal ~0,2 s später ein zweites Mal weiter): kein Traceback, Abschlusszeile erscheint (Befund B-1 aus der Abnahme, Test `test_ak30_ctrl_c_ends_the_pages_within_5_s[uv-run]`).

### Verzögerung, Last und Datenschutz
- ✅ AK-31: Zusätzliche Verzögerung (Ausgabe der Session → Empfang beim Listener) im Median **175 ms** (Grenze 500 ms), App, LiveKit und Listener auf derselben Maschine.
- ✅ AK-32 (klein) / ⏳ AK-32 (voll, manuell): `audio-translator loadtest` mit Bericht (verbunden, dauerhaft ausgefallen, Audioverlust %) und Exit-Code. Bewertungslogik getestet. Probelauf in der Factory: 200 Listener, 20 s, alle verbunden, 0 % Verlust. Der volle Lauf (200 Listener, 5 Minuten) gehört laut Spec auf die Veranstaltungsmaschine.
- ✅ AK-33: Checks rufen den Lasttest nur mit 4 Listenern für 3 s auf.
- ✅ AK-34: Listener-Schlüssel: nur abonnieren, kein Senden von Ton/Daten, `hidden`; im echten Lauf scheitert `publish_track`, und ein Listener sieht nur den Publisher, nicht den zweiten Listener.
- ✅ AK-35: Keine Cookies (API und Browser), alle Anfragen nur an localhost; Log und Records enthalten weder Listener-Kennungen noch IP-Adressen; uvicorn-Zugriffslog ist aus. Die Listener-Seite verbindet sich ohne STUN-/TURN-Server (`iceServers: []`), die von LiveKit angebotenen öffentlichen STUN-Server (Google, Twilio) werden nicht benutzt (E2E-Test prüft die ICE-Konfiguration jeder Verbindung im Browser; Review-Punkt 5).

### Betrieb und manuelle Prüfung
- ⏳ AK-36 (manuell): Anleitung `docs/venue.md` mit eigenen Schlüsseln, `docker-compose.venue.yml`, `config/livekit-venue.yaml` (mit dem LiveKit-Programm erfolgreich gestartet), Ports, Lasttest und WLAN-Hinweisen. Docker und ein Veranstaltungsnetz gibt es in der Factory nicht.
- ✅ AK-37: Entwicklungsschlüssel mit Netzwerkadresse → Abbruch vor dem Start.
- ⏳ AK-38 (manuell): iPhone (Safari) und Android (Chrome).
- ⏳ AK-39 (manuell): 10 Minuten gesperrter Bildschirm.

## Edge Cases
- ⏳ EC-1: nicht abfangbar (wie in der Spec), WLAN-Schritt auf der QR-Seite vorhanden.
- ✅ EC-2: siehe AK-23.
- ✅ EC-3: Neu laden → Kanalliste, kein Ton ohne Antippen.
- ✅ EC-4: Stoppen während `Verbindung verloren` → keine weiteren Versuche, nach Rückkehr von LiveKit kein Ton von selbst.
- ✅ EC-5: Ohne Verbindung bleibt `Verbindung verloren` (die Seite kann das Ende nicht erfahren); im Code so umgesetzt, nicht eigens getestet.
- ✅ EC-6: Browser ohne WebRTC → verständliche Meldung.
- ✅ EC-7: Jeder Tab bekommt eine eigene Zufallskennung (Unit-Test: zwei Schlüssel, zwei Kennungen).
- ✅ EC-8: Bei Fehlerende läuft derselbe Abschluss wie beim normalen Ende („Session beendet", Gründe nur im Log).
- ✅ EC-9: Kein Netzwerk und keine Adresse → Abbruch mit Hinweis auf `listeners.address`.

## Bugs
Während der QA gefunden und behoben:
- **B-1 (Medium, behoben):** Falsche LiveKit-Schlüssel wurden als „nicht erreichbar" gemeldet (LiveKit antwortet mit 401 als Text). Jetzt „keys do not match".
- **B-2 (Medium, behoben):** WLAN-Namen mit Umlauten wurden von QR-Lesern falsch gelesen (ISO-8859-1). Jetzt UTF-8.
- **B-3 (Low, behoben):** Der letzte Ton kam ~30 ms nach „Session beendet" an; die Session wartet nun 0,5 s.
- **B-4 (Low, behoben):** `devkey`-Warnung von PyJWT im Terminal.

Aus dem Review vor dem Merge (alle behoben, mit Tests):
- **R-1 (macOS, behoben):** `scripts/fetch-livekit-server.sh` kannte nur Linux. Auf macOS nutzt es jetzt `livekit-server` aus dem PATH (Homebrew), sonst Meldung `brew install livekit`. Die E2E-Tests (`frontend/e2e/support/stack.ts`) suchen das Programm ebenfalls im PATH, `scripts/dev-listeners.sh` geht über das Skript. Linux unverändert. Geprüft mit nachgestelltem `uname` (Darwin): ohne Programm Exit 1 mit Hinweis, mit Programm im PATH dessen Pfad.
- **R-2 (AK-6 auf macOS, behoben):** Mit `SO_REUSEADDR` durfte auf BSD/macOS `0.0.0.0` neben `127.0.0.1` binden (und umgekehrt). Vor dem Binden prüft die Session jetzt, ob ein Programm auf dem Port Verbindungen annimmt; wenn ja, Abbruch mit der Port-Meldung. `SO_REUSEADDR` bleibt, damit ein Neustart direkt nach einer Session geht. Tests: Port belegt auf `127.0.0.1` bzw. `0.0.0.0` in allen Kombinationen, Neustart mit Socket in TIME_WAIT. Auf macOS selbst konnte ich nicht testen (Factory läuft auf Linux).
- **R-3 (AK-32, behoben):** Der Lasttest vergleicht jetzt je Listener die empfangenen Pakete mit den erwarteten (50 Pakete/s für die verbundene Zeit, 0,5 s Anlaufzeit je Verbindung). Gemessen mit echtem LiveKit: ~50,2 Pakete/s. Listener ohne Ton oder ohne Statistik lassen den Test scheitern und stehen im Bericht (`Without audio`, `Without statistics`, mit Nummern), Statistikfehler stehen unter „Errors seen“.
- **R-4 (behoben):** Startfehler nennen immer einen Grund. Bei Zeitüberschreitung: „no answer within 5 s (the server or its WebRTC ports are not reachable)“, sonst Text bzw. Name der Exception.

Aus der Abnahme nach dem Review:
- **A-3 (AK-32, behoben):** Ein bestandener Lasttest endete sporadisch mit Exit 134 (Rust-Panic im nativen LiveKit-SDK beim Prozessende, nachgestellt: 2 von 6 Läufen mit 30 Listenern). Ursache ist das Aufräumen des SDK beim normalen Beenden des Interpreters. Jetzt beendet sich der Prozess, sobald `livekit.rtc` geladen ist, nach dem Leeren von Ausgabe und Log direkt mit seinem Exit-Code (`os._exit`), ohne dieses Aufräumen. Das gilt für `loadtest` und ebenso für `session` mit Auslieferung (dort wurde die Panic nie gesehen, sie hängt aber an derselben Stelle). Danach: 12 von 12 Läufen mit 30 Listenern Exit 0, keine Panic. Tests: Unit-Test (Exit-Code 0/1 bleibt, Ausgabe in eine Pipe und Log gehen nicht verloren) und ein lokaler Test `pytest -m slow -k every_time` (5 Läufe mit 25 Listenern, alle Exit 0); der lokale Test gehört wegen AK-33 nicht zu den Checks.
- **R-6 (AK-32, behoben):** Dauerte das Verbinden eines simulierten Listeners länger als 10 s, brach der Lasttest den laufenden `room.connect` ab. Das native LiveKit-SDK wartete dann vergeblich auf `ReadyForRoomEventRequest` und beendete den ganzen Prozess (FFI Panic, Exit 143) ohne Bericht. Jetzt wird `room.connect` nie abgebrochen: Nach 10 s zählt der Versuch als „Slow to connect“ (Listener mit Nummer im Bericht und in `--json`, Test nicht bestanden, Exit 1); die Verbindung wird trotzdem zu Ende gewartet (höchstens 30 s nach Testende) und dann normal benutzt bzw. getrennt. Der Lasttest nutzt dafür kein `asyncio.run` mehr, das übrig gebliebene Tasks abbrechen würde. Tests: Unit-Tests (Bericht nennt langsame Listener; ein langsamer Connect wird nicht abgebrochen) und ein Test mit echtem LiveKit, der das Zeitlimit auf 30 ms setzt (vorher Exit 143 mit FFI Panic, jetzt Bericht, `Slow to connect: 2`, Exit 1). Der lokale Wiederholungstest (`-m slow`, 5×25 Listener) ist auf Linux weiter grün. Warum Verbindungen auf dem Mac mit `--dev --bind 127.0.0.1` bis zu 25 s dauern, konnte ich hier nicht untersuchen; dort meldet der Lasttest das jetzt als „Slow to connect“ statt abzubrechen.

## Sicherheit
- Listener können nur hören (Schlüssel ohne Senderechte, verborgen); der Raumname ist zufällig pro Session; der Publisher-Schlüssel verlässt den Server nie.
- Die geheimen LiveKit-Schlüssel stehen nur in der Umgebung, nie in Meldungen oder Logs (getestet).
- Entwicklungsschlüssel werden im Netzwerkbetrieb abgelehnt (AK-37).
- WLAN-Name/Passwort: in Svelte als Text, im SVG-Titel maskiert (Test gegen `<script>`).
- Der Token-Endpunkt ist absichtlich ohne Anmeldung (Spec: wer im Netz ist, darf zuhören). Nicht begrenzt: viele Anfragen erzeugen nur Schlüssel, keine Daten.
- Hinweis: LiveKits eigenes Log enthält Verbindungsdaten der Handys; `docs/venue.md` weist darauf hin.

## Automatisierte Tests
- Python (pytest): 203 Tests, davon neu 53 Unit-Tests (`tests/test_listeners_unit.py`) und 14 Tests mit echtem LiveKit-Server (`tests/test_listeners_livekit.py`, ~2 Minuten).
- Frontend (Vitest): Statuslogik und Sprachwahl (15 Tests).
- E2E (Playwright, Chromium, echte Session + LiveKit pro Testgruppe): 27 Tests in `e2e/listener.spec.ts`, `e2e/listener-outage.spec.ts`, `e2e/qr.spec.ts`, `e2e/smoke.spec.ts`.
- Frischer Checkout (Abnahme Runde 2, B-2): `frontend/dist` ist nicht im Repo und der Check `test` läuft vor `build`. Eine Session-Fixture (`frontend_built` in `tests/conftest.py`) baut die Listener-Seite deshalb bei Bedarf einmal vor den Listener-Tests. Geprüft: `frontend/dist` gelöscht, `uv run pytest` → 191 passed. Ein neuer Unit-Test prüft die Meldung, wenn die Seite fehlt.

## Manuell vor der ersten Veranstaltung
1. AK-36: `docs/venue.md` auf der Veranstaltungsmaschine durchgehen (Docker-Variante).
2. AK-38/AK-39: iPhone und Android im selben WLAN, Kopfhörer, 10 Minuten gesperrt. Falls der Ton gesperrt abbricht: PROJ-18 (HTTPS) vorziehen.
3. AK-32 voll: `uv run audio-translator loadtest --url http://<adresse>:8000/` (200 Listener, 5 Minuten).

## Screenshots
Siehe Pull Request.
