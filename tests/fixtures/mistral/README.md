# Aufgezeichnete Antworten von Mistral (PROJ-6)

Echte Antworten der EU-Adresse `https://api.eu.mistral.ai` vom 2026-12-31, Grundlage für den
simulierten Dienst (AK-38). Kein Schlüssel; Anfrage-IDs sind durch Nullen ersetzt. Die Sprache in
`speech-de.wav` ist synthetisch (Stimme Jonas), es ist keine echte Person zu hören.

| Datei | Inhalt |
|---|---|
| `speech-de.wav`, `speech-de.json` | drei deutsche Sätze (16 kHz, mono, PCM16) mit je 1,5 s Pause; Text, Beginn und Ende je Satz |
| `realtime.json` | Live-Erkennung dieser Aufnahme (WebSocket), Modell `voxtral-mini-transcribe-realtime-3-1`, `target_streaming_delay_ms` 240; `at_s`: Sekunden seit Beginn des Sendens |
| `realtime-flush.json` | dasselbe mit `input_audio.flush_now` 0,4 s nach jedem Satz |
| `realtime-bad-key.json`, `realtime-bad-model.json` | abgelehnter Verbindungsaufbau (401 bzw. 403 mit leerem Text) |
| `translation.json` | vier Übersetzungen mit `mistral-small-2603`: Anfrage, Antwort, Dauer |
| `speech-stream.json` | Sprachsynthese als PCM-Stream (24 kHz, float32, Base64) mit Zeitpunkt jeder Zeile (Server-Sent Events) |
| `errors.json` | Fehler: falscher Schlüssel, unbekanntes Modell, unbekannte Stimme, Inhaltsfilter, leerer Text |

Audio wurde in Echtzeit in Stücken von 100 ms gesendet.

Nicht aufgezeichnet, weil nicht gefahrlos auslösbar: fehlendes Guthaben (laut Dokumentation 402,
Code 2300), Anfragelimit (429), Serverfehler (5xx), Abbruch durch den Dienst.
Das Konto hatte für die Übersetzung ein Limit von 100 Anfragen und 100 000 Tokens je Minute.
