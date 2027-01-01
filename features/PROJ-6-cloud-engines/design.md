# Design: PROJ-6 Cloud engines (Mistral)

**Spec:** [spec.md](spec.md)

## A) Komponenten

```
Engines (hinter den bestehenden Verträgen aus PROJ-1, je Stufe per Config wählbar)
+-- vad: silero              NEU  Silero VAD v6 lokal (ONNX-Modell im Paket, ohne Internet)
+-- recognition: mistral     NEU  Voxtral Realtime über eine dauerhafte WebSocket-Verbindung
|   +-- Sender: schickt den Ton in Stücken von 100 ms, in Echtzeit
|   +-- Empfänger: setzt Textstücke zu Wörtern zusammen
|   +-- Zeitschätzung: Wortzeiten aus Eingangszeit minus Verzögerung, an die Sprechphasen
|   |   der VAD angelegt (Mistral liefert keine Wortzeiten, AK-7)
|   +-- Pause erkannt → „flush_now": die letzten Wörter kommen sofort, das Segment wird
|   |   erst geschnitten, wenn die Erkennung nachgezogen hat
|   +-- Neuaufbau nach Abbruch oder Höchstdauer: Ton ab dem letzten fertigen Wort neu senden,
|       doppelte Wörter verwerfen (AK-23)
+-- translation: mistral     NEU  Chat-Anfrage mit fester Anweisung, Transkript in <speech>…</speech>
|   +-- Bereinigung: Kennzeichen im Transkript entfernt; Antwort ohne Anführungszeichen,
|       Erklärungen, zweite Zeile (AK-5, AK-6); leer → Fehler (EC-3); nur „äh" → übergangen (EC-4)
+-- synthesis: mistral       NEU  Voxtral TTS als PCM-Stream (24 kHz → 16 kHz)
+-- channel: cascade         ERWEITERT  gibt die Sprache als Strom weiter, sobald der erste Ton da ist
+-- gemeinsam für Mistral
    +-- Adresse: nur https://api.eu.mistral.ai (für Tests: nur ein lokaler simulierter Dienst)
    +-- Schlüssel: nur aus MISTRAL_API_KEY, wird in allen Logs geschwärzt
    +-- Fehler → kurze Ursache für die Kachel: „no connection", „rate limit", „no credit",
    |   „invalid API key", „blocked by content filter", „server error", „timeout" …
    +-- eine Wiederholung bei kurzem Fehler oder Anfragelimit, nur innerhalb des Zeitlimits (EC-6)
    +-- Startprüfung je Dienst (kleine echte Anfrage)
    +-- meldet Verbrauch (Audiosekunden, Tokens, Zeichen) an den Kostenzähler

Session (PROJ-1/3/5, erweitert)
+-- Wiedergabe ab dem ersten Ton (AK-46): Teile werden lückenlos hintereinander gespielt;
|   bricht der Strom ab, bleibt das Gespielte, das Segment gilt als fehlgeschlagen (EC-5)
+-- Kostenzähler: Kosten bisher je Stufe, Grenze, Warnung bei 80 %, bei 100 % Passthrough
|   „Budget cap reached" ohne Rückkehr; Verlängerung hebt genau diesen Grund auf (AK-29/30)
+-- Start im Original (AK-18): Passthrough von Anfang an mit Ursache, Rückkehr wie PROJ-3
+-- Antwortzeiten je Stufe (für den Report, AK-37)

Startprüfung (neu, für Web-App und Befehl session)
+-- prüft alle Mistral-Dienste der Config gleichzeitig, höchstens 10 s
+-- Ergebnis „Einrichtung falsch" (Schlüssel, Guthaben, Modell, Stimme) → kein Start
+-- Ergebnis „nicht erreichbar" → Meldung mit „Try again" / „Start with original audio"

Operator-Ansicht (erweitert)
+-- vor dem Start: Hinweis „Audio and text are sent to Mistral (EU) for processing"
+-- Startprüfung: „Checking Mistral…", danach Meldung mit Dienst, Ursache, Abhilfe
|   +-- bei fehlender Verbindung: Knöpfe „Try again" und „Start with original audio"
+-- neue Kachel „Cost": Kosten bisher und Grenze in €, Balken, Warnung ▲ ab 80 %,
|   bei Grenze ✖ „Budget cap reached" und Knopf „Continue for another €10"
+-- Zusammenfassung: Kosten gesamt und je Stufe, Erhöhungen der Grenze

Befehle
+-- audio-translator session …          Startprüfung, Exit-Code 5 (Einrichtung) / 6 (nicht
|                                        erreichbar), Option --original-if-offline
+-- audio-translator replay run …        Kostenschätzung, Laufzeit, Monatsausgaben, Nachfrage
|                                        (--yes ohne Nachfrage), Monatsgrenze 50 € (--monthly-cap)
+-- audio-translator replay prepare fleurs|euclid   lädt die Testsätze in data/datasets/
+-- audio-translator mistral-sim         startet den simulierten Dienst (Entwicklung, Abnahme)

Simulierter Mistral-Dienst (Tests und Entwicklung, läuft lokal)
+-- antwortet auf denselben Wegen wie Mistral (WebSocket-Erkennung, Chat, Sprachsynthese)
+-- Antworten aus den Aufzeichnungen in tests/fixtures/mistral/ (Text, Zeiten, Ton, Fehler)
+-- für beliebige Aufnahmen: Wörter aus einem Skript (wie die Fake-Erkennung)
+-- einstellbare Fehler je Dienst: langsam, Serverfehler, Schlüssel abgelehnt, kein Guthaben,
    Anfragelimit, Verbindungsabbruch, keine Antwort, nicht erreichbar, Höchstdauer
```

## B) Datenmodell

**Config (YAML, je Session):**
- `engines.<stufe>.engine: mistral` mit eigenen Optionen: Modell, Stimme (je Sprache), Preise
  in €, Verzögerung der Erkennung, Zeitkonstanten. Ohne Angabe gelten die dokumentierten
  Standardwerte (Modelle aus der Spec, Stimmen Sky `voice_1786` / Jonas `voice_3158`).
- `engines.vad.engine: silero` mit Schwelle und Mindestlänge von Sprache.
- Neuer Abschnitt `budget`: `cap_eur` (Standard 10, muss über 0 liegen).
- Standardpreise in € = Listenpreis in $ × 0,86 (fester Kurs, Stand 2026-12-31) × 1,10
  (EU-Aufschlag): Erkennung 0,00757 €/min, Übersetzung 0,142 / 0,568 € je Million Tokens,
  Sprachsynthese 12,30 € je Million Zeichen.

**Records einer Session (zusätzlich, nur bei Cloud-Engines):**
- `session.json` → `costs`: geschätzt gesamt und je Stufe (€), Grenze, Liste der Erhöhungen
  (Zeitpunkt in der Session und Uhrzeit, Betrag, neue Grenze), Zeitpunkt der Warnung und
  der Grenze.
- `session.json` → `stage_times`: je Stufe Anzahl, Median und 95. Perzentil der Antwortzeit.
  Erkennung: Wortende bis Eingang des Worts; Übersetzung: ganze Anfrage; Sprachsynthese: bis
  zum ersten Ton.

**Replay:**
- `data/replay/spending.json` (bzw. `$AT_DATA_DIR/replay/spending.json`): Ausgaben je Monat
  auf dieser Maschine; nach jeder Aufnahme fortgeschrieben, auch bei Abbruch.
- `data/datasets/fleurs-de-en/` und `data/datasets/euclid-37c3/`: Audio (WAV 16 kHz),
  Referenzen, Testsatz-Datei. Nie im Repository.

## C) Technische Entscheidungen

- **WebSocket- und HTTP-Client aiohttp:** Ist über LiveKit schon installiert, kann beides
  und auch den simulierten Dienst als Server. Kein zusätzliches SDK von Mistral, damit
  Fehlercodes, Adressen und Zeitmessung vollständig in unserer Hand liegen.
- **Silero als ONNX-Modell mit onnxruntime, Modell im Paket (2 MB, MIT-Lizenz):** Läuft auf
  Mac und Linux ohne PyTorch, braucht kein Internet beim Start (AK-8). Ein Aufruf dauert
  unter 1 ms je 32 ms Ton; deshalb direkt im Event-Loop statt in einem Thread, was auch die
  beschleunigte Uhr der Tests erlaubt.
- **Wortzeiten geschätzt und an die Sprechphasen angelegt:** Mistral liefert keine Zeiten. Ein
  Wort endet ungefähr „Eingang minus Verzögerung"; liegt die Schätzung in einer Pause, wird
  sie an das Ende der letzten Sprechphase gelegt, das erste Wort nach einer Pause beginnt am
  Anfang der Sprechphase. So stimmen Beginn und Ende der Segmente auf wenige Hundertstel,
  dort wo es zählt (an Pausen), und die Uhr läuft nie weg (AK-7).
- **Segmentschnitt an Pausen wartet auf die Erkennung:** Sonst würde ein Satz, dessen letzte
  Wörter noch unterwegs sind, mitten durchgeschnitten. Die Erkennung meldet, bis wohin sie
  fertig ist; Fake-Engines sind immer sofort fertig, ihr Verhalten bleibt gleich (AK-10).
- **Wiedergabe als Strom:** Der Channel liefert, sobald der erste Ton da ist; die Session
  spielt Teil für Teil. Der Lag zählt bis zum ersten Ton (AK-46).
- **Nur EU-Adresse, fest im Code:** Die Config kann keine andere Mistral-Adresse setzen; für
  Tests ist nur ein lokaler Dienst (127.0.0.1/localhost) über `AT_MISTRAL_ENDPOINT` erlaubt
  (AK-12).
- **Startprüfung unterscheidet zwei Arten:** Falsche Einrichtung verhindert den Start,
  fehlende Verbindung bietet „Try again" / „Start with original audio" (Product Decision).
- **Kosten als Schätzung aus dem Verbrauch:** Was Mistral in der Antwort meldet (Tokens), sonst
  was wir gesendet haben (Audiosekunden, Zeichen). Abgelehnte Anfragen kosten nichts.
- **Budget über den bestehenden Auslöser von außen (PROJ-3):** Passthrough ohne Rückkehr; die
  Verlängerung hebt nur diesen Grund auf, die Rückkehr folgt den Regeln aus PROJ-3. Ab der
  Grenze lehnen die Engines jede kostenpflichtige Anfrage selbst ab.
- **Replay-Ausgaben in einer Datei je Maschine:** einfach, ohne Datenbank, überlebt Abbrüche.
- **Testsätze werden nur vorbereitet, nie eingecheckt:** FLEURS (CC BY 4.0) mit fester
  Auswahl der ersten 50 Sätze (nach ID) mit deutscher Aufnahme und englischer Referenz;
  Euclid-Vortrag von media.ccc.de (deutsche Spur und englische Dolmetscher-Spur, mp3, mit
  ffmpeg nach WAV). Im Repository nur Link, Quelle, Lizenzhinweis.
- **Simulierter Dienst im selben Prozess oder als eigener Befehl:** Tests starten ihn auf einem
  freien Port; für Entwicklung und Abnahme gibt es `audio-translator mistral-sim`, `scripts/dev.sh`
  startet ihn automatisch, wenn kein Schlüssel gesetzt ist.

## D) Abhängigkeiten

- `onnxruntime`: führt das Silero-Modell aus
- `numpy`: von onnxruntime gebraucht, für die VAD-Eingabe
- `aiohttp` (bisher nur indirekt über LiveKit installiert, jetzt ausdrücklich): HTTP und
  WebSocket zu Mistral, simulierter Dienst
- Für den Euclid-Testsatz: `ffmpeg` auf dem Mac (nur für den Vorbereitungsbefehl)

## E) Backend nötig?

Ja: Engines, Startprüfung, Kostenzähler und Replay-Ausgaben sind Server-Logik in der
bestehenden Python-App. Keine Datenbank: alles in Config, Records und einer JSON-Datei.

## Decision Log

- **aiohttp statt Mistral-SDK** | **Alternative:** offizielles Paket `mistralai` | **Abwägung:**
  ein Paket weniger und volle Kontrolle über Adresse, Fehler und Zeiten; dafür eigener Code für
  drei Aufrufe (2026-12-31)
- **ONNX-Modell im Paket** | **Alternative:** Paket `silero-vad` mit PyTorch oder Download beim
  ersten Start | **Abwägung:** 2 MB im Repository gegen mehrere hundert MB PyTorch oder
  Internet am Veranstaltungsort (2026-12-31)
- **flush_now bei erkannter Pause** | **Alternative:** warten, bis das nächste Wort kommt |
  **Abwägung:** eine Nachricht mehr je Pause, dafür kommt das letzte Wort eines Satzes rund
  0,5 s früher und der Satz wird nicht falsch geschnitten (2026-12-31)
- **Umrechnungskurs fest 0,86 €/$** | **Alternative:** Kurs live abrufen | **Abwägung:** die
  Kosten sind ohnehin eine Schätzung; Preise lassen sich in der Config jederzeit ändern
  (2026-12-31)
- **Monatsgrenze nur für Replay-Läufe** | **Alternative:** auch für Sessions | **Abwägung:** die
  Spec verlangt sie nur für Replay; Sessions haben ihre eigene Grenze (2026-12-31)

## Umsetzung (2026-12-31)

Was beim Bauen dazukam oder anders wurde als oben geplant:

- **Zeiten der Segmente ohne Wortzeiten (AK-7):** Die Erkennung legt die Wörter eines
  Textstücks auf die Sprache, die Silero VAD lokal gesehen hat (`SpeechTimeline`). Bei einer
  erkannten Pause schickt sie `flush_now`; was danach kommt, endet spätestens dort. Der
  Schnitt an einer Pause wartet höchstens 1 s, bis die Erkennung so weit ist. Gegen den
  simulierten Dienst liegen Beginn und Ende auf etwa 0,15 s am Gesprochenen.
- **Neuaufbau der Live-Verbindung (AK-23):** Nach einem Abbruch schickt die Erkennung den Ton
  ab dem letzten fertigen Wort noch einmal (höchstens 5 s) und lässt ein doppelt erkanntes
  erstes Wort weg. So gehen keine Wörter verloren und keine werden doppelt übersetzt.
- **Füllwörter (EC-4):** Ein Segment nur aus „äh", „ähm" usw. wird ohne Anfrage übergangen
  und in den Records als `skipped` geführt; es zählt weder als Fehler noch als Erfolg für die
  Rückkehr aus Passthrough.
- **Budget:** Die Grenze greift über einen Passthrough-Grund ohne automatische Rückkehr
  („Budget cap reached"). Die Verlängerung nimmt die Grenze mit, die der Operator gesehen
  hat, damit ein Doppelklick oder eine zweite Ansicht sie nur einmal erhöht (EC-10).
- **Startprüfung:** je Dienst eine kleine Anfrage (Übersetzung: 1 Token, Sprachsynthese:
  „OK", Erkennung: Verbindung öffnen); diese Kosten zählen mit (AK-26).
- **Simulierter Dienst** (`audio-translator mistral-sim`): findet bekannte Aufnahmen am Ton
  selbst, damit Neuaufbau und neue Sessions die richtigen Wörter bekommen. Fehler und
  „offline" über einen eigenen Steuer-Port (`docs/mistral.md`).
- **Dev-Umgebung:** `scripts/dev.sh` startet ohne `MISTRAL_API_KEY` den simulierten Dienst und
  legt Mistral-Configs an, darunter eine mit sehr kleiner Grenze.
- **Exit-Codes:** `session` endet mit 5 (Einrichtung) oder 6 (nicht erreichbar),
  `replay run` mit 5, wenn die Kosten nicht bestätigt sind oder die Monatsgrenze überschritten
  würde.
