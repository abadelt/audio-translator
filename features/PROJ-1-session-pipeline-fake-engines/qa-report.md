# QA-Bericht: PROJ-1 Session pipeline with fake engines (#1)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-16 · **Commit:** `42ea45d` (Code-Stand; dieser Bericht kommt als eigener Commit dazu)

## Ergebnis
**Produktionsreif:** Ja (für den Umfang von PROJ-1; AK-6 und AK-23 mit echter Hardware stehen lokal noch aus)
- Akzeptanzkriterien: 36 von 38 automatisiert bestanden, AK-6 und AK-23 mit simulierter Quelle bzw. Ausgabe bestanden, mit echter Hardware nicht prüfbar (lokal manuell, wie in der Spec vorgesehen)
- Edge Cases: 12 von 12 bestanden
- Bugs: Critical 0 · High 0 · Medium 0 · Low 0 (zwei während der QA gefundene Probleme sind behoben, siehe unten)

Entscheidungen aus der Prüfung angewendet: **1A** (AK-27: Pausen-Segmente ≤ Pausenlänge + 300 ms) und **2A** (Lag exakt gleich mit simulierter Uhr, sonst ± 50 ms).

## Akzeptanzkriterien
- ✅ AK-1: `audio-translator session --config …` verarbeitet die Datei in Echtzeit, endet nach dem letzten gesprochenen Segment mit Exit 0, alle Records da (CLI-Test plus manueller Lauf mit `config/demo-de-en.yaml`, 45 s Echtzeit, 14 Segmente)
- ✅ AK-2: `config/demo-en-de.yaml` liefert Segmente und Übersetzungen en→de nach denselben Regeln
- ✅ AK-3: alle Fehlerfälle (unbekannte Sprache, Source = Target, unbekannte Engine, fehlende Datei, fehlendes Skript, negatives/fehlendes Zeitlimit, unbekanntes Gerät) → Exit 2, Meldung mit Feld und Grund, kein Record-Ordner
- ✅ AK-4: SIGINT im Echtzeit-Lauf → Ende in < 2 s, Exit 0, alle geschnittenen Segmente im Lag-Record, Status `stopped`
- ✅ AK-5: Echtzeit-Lauf dauert mindestens so lang wie die Datei
- ✅ AK-6: Gerät-Eingang über `sounddevice` gebaut; in der Factory mit simuliertem Gerät geprüft (gleiche Verarbeitung), echtes Gerät nur lokal prüfbar
- ✅ AK-7: Schnitt an `. , ; : ? !`
- ✅ AK-8: Pause ≥ 400 ms schneidet (genau 400 ms schneidet, 390 ms nicht); kein Schnitt, solange das nächste Wort noch läuft
- ✅ AK-9: 7 s Rede → Schnitt bei der ersten Wortgrenze ab 5 s
- ✅ AK-10: Stücke < 0,5 s werden mit dem folgenden Segment zusammengelegt
- ✅ AK-11: geänderte Pausenlänge, Zwangsschnitt und Mindestlänge wirken
- ✅ AK-12: Fake-Erkennung liefert jedes Wort frühestens zu seinem Ende im Skript (höchstens 20 ms später)
- ✅ AK-13: Wortliste de→en und en→de exakt; unbekannte Wörter als `[[Wort]]`
- ✅ AK-14: 28 Zeichen bei 14 Zeichen/s → 2,0 s Töne, in jedem 50-ms-Fenster hörbar
- ✅ AK-15: Zusatzverzögerung 500 ms (± 20 ms, simulierte und echte Uhr), Jitter mit gleichem Seed gleich, mit anderem Seed anders
- ✅ AK-16: jeder 3. Aufruf → Aufrufe 3, 6, 9 schlagen fehl (Engine-Test und Session mit 9 Segmenten)
- ✅ AK-17: Ausfall ab Sekunde 10
- ✅ AK-18: Hänger antwortet nie; in der Session greift das Zeitlimit, die Session läuft weiter
- ✅ AK-19: andere Engine per Config (registrierter Name oder `module:factory`; zusätzlich `energy`-VAD statt `fake`), Pipeline unverändert
- ✅ AK-20: Verzögerung nur bei Segment 2 → Ausgabe trotzdem in Speaker-Reihenfolge, keine Überlappung
- ✅ AK-21: Sprachsynthese viel länger als die Rede → nichts verworfen, Lag wächst bis > 30 s
- ✅ AK-22: Ausgabedatei: jede Übersetzung beginnt genau an ihrem `output_start_s`, dazwischen Stille (Wert 0)
- ✅ AK-23: simulierter Lautsprecher bekommt dasselbe Audio wie die Datei; echter Lautsprecher nur lokal prüfbar
- ✅ AK-24: Stop mitten in der Session → bereits gesprochene Segmente identisch zum vollständigen Lauf
- ✅ AK-25: Lag-Record mit allen Feldern, `failed` mit Stufe und Grund
- ✅ AK-26: 3,0–5,0 s, Beginn 5,2 s → 2,200 / 0,200
- ✅ AK-27: Beispieldateien de→en und en→de, simulierte und echte Uhr: endbasierter Lag ≤ 0,3 s (Satzzeichen, Zwangsschnitt), Pausen-Segmente ≤ 0,43 s (Grenze 0,7 s)
- ✅ AK-28: Transkript, Übersetzung, `lag.csv`, `output-<sprache>.wav` (dazu `session.json`, `session.log`)
- ✅ AK-29: jeder Eintrag steht schon beim Beginn der Wiedergabe in den Dateien (Prüfung während des Laufs)
- ✅ AK-30: zwei Sessions in derselben Sekunde → zwei Ordner (`…-2`)
- ✅ AK-31: Fehler der Übersetzung → Segment `failed` mit Stufe/Grund, Log-Eintrag mit Session, Language Channel, Segment; nächstes Segment normal
- ✅ AK-32: Hänger und zu späte Antwort (6 s) → `timeout after 4 s`, späte Antwort nie gesprochen
- ✅ AK-33: Segment nach einem übersprungenen hat endbasierten Lag ≤ 0,3 s
- ✅ AK-34: Erkennung fällt 10–15 s aus → keine Wörter, die in dieser Zeit fertig wurden, danach wieder normale Segmente, Log `recognition failing`/`recovered`
- ✅ AK-35: simuliertes Gerät verschwindet bei 6 s/8 s → Exit 3, Meldung „audio input lost … disappeared", Records erhalten
- ✅ AK-36: zwei Läufe mit gleichem Seed (mit Jitter) → Segmente, Übersetzungen, Lag-Record identisch
- ✅ AK-37: 60-s-Datei im beschleunigten Modus in < 1 s; Echtzeit vs. beschleunigt bei den Beispieldateien: gleiche Segmente und Übersetzungen, Lag-Abweichung höchstens 3 ms (Grenze 50 ms)
- ✅ AK-38: `samples/demo-de` (44,8 s) und `samples/demo-en` (46,6 s) synthetisch erzeugt, mit Skript, Wortliste und Configs; Lauf ohne Netzwerk und GPU

## Edge Cases
- ✅ EC-1: nur Stille → keine Segmente, Records mit Kopfzeilen, Exit 0
- ✅ EC-2: Datei endet mitten im Wort → angefangenes Wort gehört zum letzten Segment (`end_of_input`), wird gesprochen
- ✅ EC-3: Skript länger als Audio → Wörter ignoriert, Warnung im Log
- ✅ EC-4: überlappende bzw. nicht aufsteigende Zeiten → ungültige Config
- ✅ EC-5: nur unbekannte Wörter → markiert gesprochen
- ✅ EC-6: Wort > 5 s wird nicht geteilt
- ✅ EC-7: Ausfall ab Sekunde 0 → alle `failed`, Ausgabe Stille, Exit 0
- ✅ EC-8: Stop während der Wiedergabe → Audio an der Stelle abgeschnitten, Segment mit Beginn im Lag-Record
- ✅ EC-9: zweimal SIGINT → sofortiges Ende, CSV, JSON und WAV lesbar
- ✅ EC-10: Record-Ordner nicht beschreibbar → Start verweigert (`records.dir`); Schreibfehler während der Session → Exit 3
- ✅ EC-11: Rückstau bei 60 s Eingang → kein Segment verloren, Ende nach dem letzten gesprochenen Segment
- ✅ EC-12: 24-bit-Stereo-44,1-kHz-WAV wird umgewandelt; MP3/kein WAV → ungültige Config

## Während der QA gefunden und behoben
- **Hängende Erkennung blockierte die Session** (wäre High gewesen): jedes 20-ms-Stück wartete 4 s auf das Zeitlimit. Jetzt überspringt die Pipeline Stücke, die mehr als 0,5 s hinter der Echtzeit liegen, bis sie aufgeholt hat. Test: `test_ak18_ak32_hanging_recognition_does_not_stall_the_session`.
- **Rechenzeit der Fake-Sprachsynthese** (bis 36 ms) verschob den Lag im Echtzeit-Lauf. Neu aus vorberechneten Schwingungen erzeugt (< 1 ms), Abweichung Echtzeit/beschleunigt jetzt ≤ 3 ms.

## Sicherheit
- Keine Netzwerkzugriffe, keine Secrets, keine Personendaten in Logs.
- YAML wird mit `safe_load` gelesen.
- Engines per `module:factory` laden beliebigen Python-Code aus der Config. Die Config ist eine lokale Datei des Operators (vertrauenswürdig); sobald Configs über die Operator-Oberfläche (PROJ-5) kommen, sollte das auf eine Freigabeliste beschränkt werden.

## Automatisierte Tests
- pytest: 70 Tests (`tests/test_segmentation.py`, `test_fakes.py`, `test_config.py`, `test_session.py`, `test_cli.py`), Laufzeit ca. 40 s; die meisten Session-Tests laufen mit simulierter Uhr, einige bewusst in Echtzeit (AK-1, AK-4, AK-5, AK-15, AK-37, EC-9).
- Kein E2E im Browser: PROJ-1 hat keine Oberfläche.

## Screenshots
Keine, PROJ-1 hat keine sichtbare Oberfläche (reine Kommandozeile).
