# Design: PROJ-5 Operator view

**Spec:** [spec.md](spec.md)

## A) Komponenten

```
audio-translator   (ohne Unterbefehl: die Web-App, läuft dauerhaft)
+-- Einstellungen der App (Umgebungsvariablen, siehe B)
+-- Web-Server (FastAPI, ein Port für alles)
|   +-- Listener-Seite  /            immer erreichbar
|   +-- QR-Seite        /qr          immer erreichbar, Adresse und WLAN aus den Einstellungen
|   +-- Operator-Ansicht /operator   nur von der Maschine selbst (sonst 404), Login nötig
|   +-- Listener-Schnittstellen /api/session, /api/token, /api/qr …
|   +-- Operator-Schnittstellen /api/operator/…  (gleiche Regeln wie die Ansicht)
+-- Zugang
|   +-- Türsteher: Operator-Pfade von anderen Geräten → 404 (außer Zugriff aus dem Netz ist an)
|   +-- Login: ein Passwort, signierter Cookie (12 h), Sperre 30 s nach 5 Fehlversuchen
|   +-- Schutz vor fremden Websites: Cookie nur für die eigene Seite, Steuerbefehle nur mit
|       eigenem Kopf-Feld und passender Herkunft
+-- Session-Steuerung (genau eine Session zur Zeit)
|   +-- Config-Liste: liest den Config-Ordner bei jedem Abruf neu
|   +-- Auswahl: Config, Audio-Eingang, Source Language (auf dem Server, alle Ansichten gleich)
|   +-- Pegel vor dem Start: öffnet das gewählte Gerät nur zum Messen, nichts wird gespeichert
|   +-- Start: Config neu laden → Eingang einsetzen → Prüfungen (PROJ-4) → LiveKit → Records
|   +-- Stopp, Umschalten der Sprache, Original von Hand
|   +-- Zustand: Kacheln, Lag-Statistik, Listener-Anzahl, Zusammenfassung nach dem Ende
+-- Session (Pipeline aus PROJ-1/3/4, erweitert)
|   +-- NEU Modus „gleiche Sprache": keine Erkennung, Original in normaler Lautstärke
|   +-- NEU Original von Hand: Passthrough mit Grund „Operator", Rückkehr nur nach Klick
|   +-- NEU meldet jeden Stufenaufruf (OK/Fehler) und jeden Pegel an die Steuerung
+-- Auslieferung an Listener (PROJ-4): pro Session ein LiveKit-Raum; Web-Server bleibt
|   +-- NEU Wächter: fragt alle 2 s LiveKit nach den Teilnehmern → Anzahl und OK/Failed
+-- Terminal: Adressen, QR-Code, Warnungen (fehlendes Passwort, Zugriff aus dem Netz)
+-- Ctrl+C: Session geordnet beenden (Listener sehen „beendet"), dann Web-Server aus

audio-translator session --config …   (unverändert, ohne Operator-Ansicht)

Operator-Ansicht (Laptop, Englisch, hell/dunkel nach System)
+-- Login-Seite (Passwort, Fehlermeldung, Wartezeit bei Sperre, Hinweis bei fehlender Einstellung)
+-- Kopfzeile: Name, Sitzungszustand (Pille) mit Config, Sprachen, Dauer; Start/Stop; Log out
|   +-- Stopp-Bestätigung in der Seite („Stop session" / „Cancel")
+-- Sprachumschalter (groß, oben): die zwei Sprachen der Config, aktive hervorgehoben
+-- „Play original audio" ↔ „Resume translation" (nur während laufender Übersetzung)
+-- Vor dem Start: Config-Liste (mit Fehlern), Audio-Eingang (Auswahl + Pegel oder Dateiname)
+-- Während der Session: Kacheln
|   +-- Input (Pegel, „No signal"/„Too loud")   +-- VAD   +-- Recognition
|   +-- Translation   +-- Speech synthesis   +-- Listener delivery (Anzahl, OK/Failed/Off)
|   +-- Language Channel (Live/Passthrough/Original audio, Lag, Median, p95, Verlaufslinie)
+-- Nach dem Ende: Zusammenfassung (bleibt bis zum nächsten Start)
+-- Verbindungsbanner: „Connection to the app lost", Werte als veraltet markiert, Knöpfe gesperrt
+-- Live-Region für Screenreader: meldet Zustandswechsel

Listener-Seite (erweitert)
+-- „Die Session hat noch nicht begonnen" (noch keine Session seit App-Start)
+-- fragt alle 2 s und beim Zurückkehren in den Vordergrund nach dem Stand
+-- nach „beendet": neue Session mit demselben Channel → Hörseite mit „Übersetzung hören"
+-- `Originalton` mit neutraler Zeile, wenn der Speaker gerade die Zielsprache spricht
```

## B) Datenmodell

Nichts in einer Datenbank. Neu sind nur Einstellungen und Zustände im Speicher.

**Einstellungen der App** (Umgebungsvariablen, alle in `.env.example`):
- `OPERATOR_PASSWORD`, `SESSION_SECRET`: Passwort und Schlüssel für den Login-Cookie. Fehlen sie oder stehen noch auf dem Beispielwert, ist die Operator-Ansicht gesperrt.
- `AT_CONFIG_DIR`: Config-Ordner (Standard `config/`).
- `AT_OPERATOR_REMOTE`: `1` erlaubt die Operator-Ansicht aus dem Netz (Standard aus).
- `AT_ADDRESS`: Adresse für Listener-Seite, QR-Code und LiveKit der Handys (Standard: ermittelt wie in PROJ-4).
- `PORT`: Port der App (Standard 8000). `HOST`: Bind-Adresse (Standard: nur localhost, wenn die Adresse localhost ist, sonst alle Netzwerkkarten).
- `AT_WIFI_SSID`, `AT_WIFI_PASSWORD`, `AT_WIFI_SECURITY`: WLAN für die QR-Seite (optional).
- `AT_SIMULATED_DEVICES`: Pfad zu einer YAML-Datei mit simulierten Aufnahmegeräten (für Tests und Abnahme ohne Audio-Hardware; ersetzt dann die echten Geräte).

**Login-Cookie:** Ausstellungszeit + Zufallswert + Signatur (HMAC mit `SESSION_SECRET` und einem Fingerabdruck des Passworts). Kein Passwort, nichts Lesbares. Gültig 12 h, auch nach einem Neustart; ein neues Passwort macht alte Cookies ungültig. „Log out" löscht den Cookie in diesem Browser.

**Fehlversuche:** Zähler im Speicher (für die ganze App, nicht pro Gerät). Nach 5 Fehlversuchen in Folge 30 s Sperre; ein richtiges Passwort setzt ihn zurück.

**Auswahl (im Speicher, für alle Ansichten gleich):** gewählte Config (Dateiname), gewählter Eingang (Eingang der Config oder Gerätename), Source Language. Die Config-Datei wird nie geändert.

**Zustand der laufenden Session (im Speicher):**
- je Stufe (VAD, Erkennung, Übersetzung, Sprachsynthese): Zeitpunkte und Gründe der Fehlschläge der letzten 60 s, Ergebnis des letzten Aufrufs
- Eingang: Pegel (Spitze der letzten 100 ms), letzter Zeitpunkt mit Ton über −60 dBFS, letzte Übersteuerung
- Language Channel: Live / Passthrough (Stufe, Grund, Beginn, Rückkehr läuft: x von n) / Original audio
- Lag: für jedes gesprochene Segment Ausgabezeitpunkt und Lag (Beginn zu Beginn, wie `lag.csv`); Median und 95. Perzentil der letzten 5 Minuten mit derselben Rechnung wie der Replay-Bericht
- Auslieferung: OK / Failed / Off, Anzahl verbundener Listener (höchstens 5 s alt, wird nie gespeichert)

**Neu in den Records:**
- `session.json`: `source_language_switches` (Zeitpunkt und Sprache jedes Wechsels), `original_audio` (Zeiträume mit Original wegen gleicher Sprache, getrennt von Passthrough), `input_override` (wenn der Eingang in der Ansicht gewählt wurde)
- `translation.txt`: Markierungszeile bei jedem Wechsel, z. B. `[Source Language en at 12.3 s: original audio]`
- Passthrough von Hand: Zeitraum mit Stufe `operator` und Grund `Operator` wie bei PROJ-3 (`passthrough_periods`, Log `passthrough started`)

**Listener-Seite:** `/api/session` liefert immer einen Stand: `waiting` (noch keine Session), `running` (mit Kanälen und Session-ID) oder `ended`. Der Channel-Zustand am LiveKit-Publisher bekommt den neuen Wert `original` (gleiche Sprache) neben `live` und `passthrough`.

## C) Technische Entscheidungen

- **Eine Web-App, eine Ereignisschleife, Sessions als Aufgaben darin:** Die App läuft dauerhaft und startet die Session als Hintergrundaufgabe im selben Prozess. Schließt der Operator den Browser, läuft sie weiter (AK-3). Der `session`-Befehl bleibt daneben unverändert (AK-5).
- **Ctrl+C wie beim `session`-Befehl:** Die App fängt das Signal selbst ab: erster Druck beendet die Session geordnet (Records vollständig, Listener sehen „beendet"), dann den Web-Server; ein zweiter Druck bricht sofort ab (AK-4).
- **Port und Adresse gehören der App, nicht der Session:** Die QR-Seite zeigt die endgültige Adresse schon vor dem Start (AK-6). Stehen Adresse, Port oder WLAN auch in einer Config, gelten die Einstellungen der App, und die Config-Liste weist darauf hin (EC-8). Pro Session gibt es weiterhin einen eigenen LiveKit-Raum.
- **Operator nur von der Maschine selbst:** entschieden an der Absenderadresse der Verbindung (localhost). Andere Geräte bekommen 404, auch mit gültigem Cookie (AK-7). Mit `AT_OPERATOR_REMOTE=1` gilt nur der Login, und das Terminal warnt vor der unverschlüsselten Übertragung (AK-8).
- **Login ohne Datenbank:** signierter Cookie wie in `docs/stack.md`. Passwortvergleich in konstanter Zeit. Weder Passwort noch Cookie noch Schlüssel erscheinen in Log, Records oder Antworten; das Zugriffs-Log des Web-Servers ist aus (AK-14).
- **Schutz vor fremden Websites (AK-13):** Cookie mit `SameSite=Strict` und `HttpOnly`; jeder Steuerbefehl braucht ein eigenes Kopf-Feld (das fremde Seiten nicht ohne Erlaubnis setzen dürfen) und, falls der Browser sie mitschickt, eine Herkunft gleich der eigenen Adresse. Die App erlaubt keine Aufrufe von fremden Seiten (kein CORS).
- **Zustand per Abfrage statt Dauerverbindung:** Die Ansicht fragt jede Sekunde den Gesamtzustand ab und den Pegel alle 100 ms. Das ist einfach, robust bei Neustarts und reicht für 2 s (AK-27, AK-36) und 0,5 s (AK-21). Bleibt eine Antwort 5 s aus, zeigt die Ansicht den Verbindungsverlust, sperrt die Knöpfe und fragt weiter (AK-43).
- **Alles auf dem Server entscheiden:** Auswahl, Start, Stopp und Umschalten laufen über den Server; zwei Ansichten zeigen daher dasselbe. Gleichzeitige Starts sind durch eine Sperre auf genau eine Session begrenzt; der zweite Versuch bekommt den laufenden Zustand (AK-27, EC-1). Ein Stopp während des Starts wird gemerkt und direkt nach dem Start ausgeführt (EC-10).
- **Start = Config frisch laden:** Die Liste und der Start lesen die Datei jedes Mal neu (AK-17). Eine laufende Session hat ihre Config schon im Speicher und bleibt von Änderungen unberührt (EC-4). Alle Prüfungen laufen vor dem Anlegen der Records; schlägt eine fehl, steht die Meldung mit Ursache und Abhilfe in der Ansicht (AK-25). Die Prüfung von LiveKit ist auf 5 s begrenzt.
- **Simuliertes Audiogerät:** Für Tests und Abnahme ohne Hardware kann eine Datei mit Geräten (Name + Ton: Datei in Schleife, Stille oder Ton mit Pegel) angegeben werden. Die App behandelt sie wie echte Geräte: Liste, Pegel, Start, Wegfall (Gerät aus der Datei löschen = ausgesteckt). Ohne diese Einstellung werden echte Geräte über `sounddevice` benutzt (AK-52 manuell).
- **Pegel vor dem Start nur messen:** Das Gerät wird für die Pegelanzeige geöffnet, solange eine Ansicht danach fragt (sonst nach 10 s geschlossen) und vor dem Start der Session wieder freigegeben. Nichts wird gespeichert oder weitergegeben (AK-21).
- **Gleiche Sprache als eigener Modus der Session (AK-30 bis AK-35):** Beim Umschalten auf die Target Language wird das angefangene Segment am Klick abgeschlossen, wartende Segmente werden noch gesprochen, danach läuft das Original live in voller Lautstärke ohne Hinweiston; Erkennung und Segmente ruhen. Beim Zurückschalten endet das Original sofort; die Erkennung nimmt nur Wörter, die nach dem Klick beginnen (nichts doppelt). Ein laufendes Passthrough endet beim Umschalten. Gründe, die nicht von selbst enden (Operator, Auslöser von außen), gelten nach dem Zurückschalten wieder (EC-14).
- **Original von Hand (AK-53 bis AK-56):** Der Klick unterbricht die laufende Wiedergabe sofort (in 50-ms-Schritten), verwirft wartende Segmente und startet Passthrough wie PROJ-3 (Hinweiston, Original leiser) mit Stufe `operator` und Grund `Operator`, ohne automatische Rückkehr. Läuft schon ein Passthrough, wird nur der Grund ergänzt (EC-13). „Resume translation" hebt nur diesen Grund auf und lässt danach die automatische Rückkehr aus PROJ-3 zu, gezählt ab Segmenten, die nach dem Klick beginnen (AK-55, EC-15).
- **Zustand der Stufen:** Jeder Stufenaufruf meldet OK oder Fehler (auch Zeitüberschreitung) an einen Beobachter der Session; daraus folgen `OK` / `Degraded` (Fehler in den letzten 60 s) / `Failed` (letzter Aufruf fehlgeschlagen) mit dem letzten Grund (AK-37). Lange Stille ändert daran nichts (EC-11).
- **Auslieferung überwachen:** Ein Wächter fragt LiveKit alle 2 s nach den Teilnehmern (höchstens 2 s Wartezeit). Antwortet LiveKit nicht oder ist der Publisher getrennt, steht die Kachel nach spätestens 5 s auf `Failed` (AK-42); sonst `OK` mit der Anzahl der Listener (AK-41). Ohne Auslieferung in der Config: `Off` (EC-7).
- **Listener-Seite folgt den Sessions:** Sie fragt alle 2 s und beim Zurückkommen in den Vordergrund nach dem Stand (AK-45 bis AK-47). Ton startet nie von selbst, immer erst nach „Übersetzung hören" (AK-46).
- **Barrierefreiheit:** Status immer mit Symbol und Text, nie nur Farbe; Live-Region für Zustandswechsel; alles per Tastatur; Prüfung mit axe-core in Playwright (AK-49). Systemschriften, nichts aus dem Internet (AK-50).
- **Layout für 1280×720:** Kopfzeile mit Zustand und Stop, darunter Sprachumschalter und Original-Knopf, darunter alle sieben Kacheln in einem Raster ohne Scrollen (AK-48).

## D) Abhängigkeiten

- Keine neuen Pakete. Signierte Cookies mit der Standardbibliothek (HMAC), Verlaufslinie als einfaches SVG, Barrierefreiheit mit dem schon vorhandenen `@axe-core/playwright`.

## E) Backend nötig?

Ja, weil die Session auf dem Server läuft und gesteuert wird, der Login auf dem Server geprüft werden muss und alle Ansichten denselben Zustand sehen sollen. Keine Datenbank.

## Decision Log

- **Abfrage im Sekundentakt statt Server-Sent Events** | **Alternative:** Dauerverbindung mit Push | **Abwägung:** Push wäre etwas schneller, macht aber Neustart, Verbindungsverlust und Ctrl+C (offene Verbindungen) komplizierter; 1 s reicht für die 2-s-Anforderungen, der Pegel bekommt eine eigene, schnellere Abfrage. (2026-12-30)
- **Einstellungen aus Umgebungsvariablen** | **Alternative:** eigene App-Config-Datei | **Abwägung:** passt zu `.env` und `docs/stack.md`, keine neue Datei; WLAN-Passwort bleibt aus den Session-Configs heraus. (2026-12-30)
- **Operator-Zugang an der Absenderadresse festmachen** | **Alternative:** zweiter Port nur auf localhost | **Abwägung:** ein Port ist einfacher für Anleitung und QR-Seite; die Absenderadresse ist auf derselben Maschine zuverlässig. Hinter einem Proxy würde das nicht gelten, ein Proxy ist nicht vorgesehen. (2026-12-30)
- **Sperre für die ganze App statt pro Gerät** | **Alternative:** pro Absenderadresse | **Abwägung:** Standardmäßig gibt es nur die Maschine selbst; global ist einfacher und strenger. (2026-12-30)
- **Wörter vor dem Zurückschalten in der Pipeline verwerfen** | **Alternative:** Erkennung neu starten | **Abwägung:** Der Engine-Vertrag kennt keinen Neustart; das Verwerfen nach Startzeit wirkt für jede Engine gleich. (2026-12-30)
- **Simuliertes Audiogerät über eine Gerätedatei** | **Alternative:** nur `simulated_device` in der Config | **Abwägung:** Geräteliste, Pegel, Ein-/Ausstecken und Wahl des Eingangs lassen sich nur mit „angeschlossenen" Geräten prüfen. (2026-12-30)

## Umsetzung (Stand Bau, 2026-12-30)

- Die Web-App startet mit `audio-translator` (ohne Unterbefehl) und läuft dauerhaft; `audio-translator session --config …` bleibt unverändert und hat keine Operator-Ansicht.
- Einstellungen: `OPERATOR_PASSWORD`, `SESSION_SECRET`, `AT_CONFIG_DIR`, `AT_OPERATOR_REMOTE`, Adresse/Port/WLAN wie bisher über Umgebungsvariablen (siehe `.env.example`, `docs/stack.md`).
- Simulierte Aufnahmegeräte für Tests und Vorführung über `AT_SIMULATED_DEVICES` (YAML-Datei, wird bei jedem Abruf neu gelesen; Ein- und Ausstecken = Datei ändern).
- `scripts/dev.sh` startet LiveKit und die Web-App mit Beispiel-Configs, simulierten Geräten und Fake-Engines.
