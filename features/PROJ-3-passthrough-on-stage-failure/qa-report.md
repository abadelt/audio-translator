# QA-Bericht: PROJ-3 Passthrough on stage failure (#4)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-17 · **Branch:** `factory/4`

## Ergebnis
**Produktionsreif:** Ja
- Akzeptanzkriterien: 28 von 28 automatisiert prüfbaren bestanden (AK-29 ist laut Spec manuell mit Lautsprecher zu prüfen)
- Bugs: Critical 0 · High 0 · Medium 0 · Low 0

Tests: `tests/test_passthrough.py` (30 Tests) und angepasste PROJ-1-Tests in `tests/test_session.py`. Alle Tests laufen offline mit Fake-Engines, die meisten im beschleunigten Modus.

## Akzeptanzkriterien
- ✅ AK-1: Fehler bei Segment 2 → `failed` mit Stufe/Grund, Passthrough beginnt, sobald Segment 1 fertig gespielt ist (`test_ak1_ak16_ak17_ak18_ak19_…`)
- ✅ AK-2: Bei Rückstau wird das Segment vor dem fehlerhaften ganz gespielt, Passthrough beginnt erst an seinem Ende (`test_ak2_…`)
- ✅ AK-3: Übersetzung 3,5 s + Sprachsynthese 3 s → `failed`, `channel`, `timeout after 6 s`, Einstieg genau 6 s nach dem Schnitt; die späte Antwort wird nie gespielt (`test_ak3_…`)
- ✅ AK-4: Neue Fake-Channel-Engine ohne Stufen mit `hang: true` → Passthrough ≤ 6 s nach dem ersten Schnitt, Session endet normal, Exit-Code 0 (`test_ak4_…`)
- ✅ AK-5: Stufen-Limit 4 s greift vor dem Channel-Limit; mit Channel-Limit 2 s greift dieses (`test_ak5_ec9_…`)
- ✅ AK-6: Hinweiston ab Beginn des Zeitraums, gemischt mit dem Original ohne Verzögerung (sample-genau geprüft)
- ✅ AK-7: Nach dem Hinweiston ist die Ausgabedatei sample-genau gleich dem Eingang × 10^(−12/20) an derselben Position (`test_ak6_ak7_ak9_…`)
- ✅ AK-8: zwei Töne à 0,4 s, fallend 1000→750 Hz bzw. steigend 750→1000 Hz, unterscheidbar (`test_ak8_notice_tones`)
- ✅ AK-9: Im Zeitraum ist die Ausgabe nur dort still, wo das abgesenkte Original oder der Ton still ist
- ✅ AK-10: Segmente im Zeitraum gehen weiter an die Engines, Status `passthrough`, leere Lag-Spalten, Stufe/Grund des Auslösers
- ✅ AK-11: Wartende, schon übersetzte Segmente bekommen `passthrough` und zählen nicht für die Rückkehr (`test_ak10_ak11_…`)
- ✅ AK-12: Bei Ausfällen im Wechsel genau eine Warnung „passthrough started", keine Warnung pro Segment (`test_ak12_ak14_…`)
- ✅ AK-13: Erstes Erfolgs-Segment `passthrough`, zweites `ok`; Original endet, steigender Ton, direkt danach die Übersetzung; Anzahl konfigurierbar (1, 2, 3 getestet)
- ✅ AK-14: `fail_every: 2` → ein einziger Zeitraum bis zum Ende, kein Hin-und-her
- ✅ AK-15: Ausfall 10–20 s: Einstieg beim ersten betroffenen Segment, Rückkehr, danach Lag wie im Lauf ohne Ausfall (± 50 ms). Präzisierung: Das Rückkehr-Segment hat 0,4 s mehr Lag (Hinweiston davor), das nächste höchstens 0,4 s; danach exakt wie ohne Ausfall (`test_ak15_…`)
- ✅ AK-16: Jedes Segment genau ein Eintrag, Status `ok`/`failed`/`passthrough`
- ✅ AK-17: `session.json` → `passthrough_periods.en` (Beginn, Ende, Dauer, Stufe, Grund) und `passthrough_summary.en` (Anzahl, Gesamtdauer); Kommandozeile nennt beides
- ✅ AK-18: Log „passthrough started" (Session, Channel, Stufe, Grund) und „translation back" (Dauer)
- ✅ AK-19: Markierungszeile `[Passthrough 4.5–12.3 s: translation: …]` steht nach dem fehlgeschlagenen Segment und vor den Segmenten des Zeitraums
- ✅ AK-20: `passthrough.simulated_triggers` (Sessionzeit + Grund) → Stufe `external`, keine Rückkehr, Grund in Records und Log; `Session.trigger_passthrough()` für PROJ-6
- ✅ AK-21: Erkennungsausfall → Passthrough mit Stufe `recognition`, nachdem die vorher übersetzten Segmente gespielt sind; Segmente aus dem Ausfall `passthrough`
- ✅ AK-22: Erkennungsausfall 10–15 s → Rückkehr nach 2 Erfolgen (ersetzt PROJ-1 AK-34, Test angepasst)
- ✅ AK-23: VAD-Ausfall → Warnung, kein Passthrough
- ✅ AK-24: Standardwerte 6 s / −12 dB / 2; ungültig (Limit 0, +3 dB, Anzahl 0) → Meldung mit Feldname, keine Records, Exit-Code 2
- ✅ AK-25: Ausfall im letzten Segment → Zeitraum endet mit der Session, Exit-Code 0
- ✅ AK-26: Stopp bei 17 s im Zeitraum → Zeitraum endet bei 17,0 s, Markierung und Records vorhanden; zusätzlich manuell: Echtzeit-Lauf mit Ctrl+C nach 13 s → `stopped`, Exit 0, Zeitraum 8,8–12,9 s in `session.json`
- ✅ AK-27: Zwei Läufe mit Ausfall, Jitter und Auslöser → Zeiträume, `lag.csv` und Ausgabedatei byte-gleich
- ✅ AK-28: `config/demo-de-en-outage.yaml` (Übersetzung fällt 8–16 s aus) zeigt Einstieg, Original und Rückkehr offline
- ⏳ AK-29: Lautsprecher-Test ist laut Spec manuell (nicht im Container möglich). Automatisiert geprüft: Echtzeit-Lauf mit simuliertem Lautsprecher, gleicher Einstieg wie im beschleunigten Modus, Lautsprecher bekommt Audio

## Edge Cases
- ✅ EC-1: Ausfall ab 0 s → erstes Segment `failed`, Rest `passthrough`, Ausgabe enthält das Original (PROJ-1 EC-7 angepasst)
- ✅ EC-2: siehe AK-25
- ✅ EC-3: im Code abgedeckt (Original endet am Ende des Eingangs, Ton und Übersetzung folgen); kein eigener Test
- ✅ EC-4: Ausfälle bei Segment 2 und 5 → zwei getrennte Zeiträume, zwei Markierungen, keine Überlappung
- ✅ EC-5: Auslöser während eines Ausfall-Zeitraums → kein zweiter Zeitraum, kein zweiter Ton, `more_reasons` nennt den zweiten Grund, keine Rückkehr
- ✅ EC-6: Original nahe Vollaussteuerung mit 0 dB → unverändert, nie lauter; Mischen mit dem Ton wird begrenzt
- ⚠️ EC-8: im Code abgedeckt (Segment ohne Wörter zählt nicht und bricht nicht ab); mit der heutigen Segmentierung entstehen keine Segmente ohne Wörter, daher nicht automatisiert testbar
- ✅ EC-9: Channel-Limit 2 s < Stufen-Limit 4 s erlaubt, Hinweis im Log beim Start
- ✅ EC-10: nur Stille → kein Passthrough, Ausgabe Stille, auch bei Übersetzungsausfall

## Bugs
Keine offenen Bugs. Während der Entwicklung behoben: Der Test für EC-5 suchte nur nach dem ersten Ton des „wieder da"-Signals; der ist identisch mit dem zweiten Ton von „unterbrochen". Der Test sucht jetzt das ganze Signal.

## Sicherheit
- Keine neuen Eingänge von außen (kein Netzwerk, keine API). Neue Config-Werte werden von Pydantic geprüft (Bereich, Typ, keine unbekannten Felder).
- Logs enthalten nur Session, Channel, Stufe, Grund und Zeiten; keine Listener-Daten.

## Automatisierte Tests
- pytest: 100 Tests grün (30 neu für PROJ-3, 6 aus PROJ-1 an das neue Verhalten angepasst)
- ruff, mypy (strict), Frontend-Lint/Check/Vitest und Build grün
- E2E (Playwright): unverändert, PROJ-3 hat keine Oberfläche

## Screenshots
Keine: PROJ-3 ändert keine Oberfläche.
