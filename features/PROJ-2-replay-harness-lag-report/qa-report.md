# QA-Bericht: PROJ-2 Replay harness and Lag report (#3)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-17 · **Commit:** `09c7bc5` (Tests) und folgende

## Ergebnis
**Produktionsreif:** Ja (mit Hinweis zu COMET, siehe AK-19)
- Akzeptanzkriterien: 37 von 40 hier nachgewiesen; AK-19 (echtes COMET-Modell) und AK-40 (Nightly auf GitHub) sind laut Spec lokal bzw. nach dem Merge zu prüfen; AK-39 auf der Factory-Maschine statt der Entwicklungsmaschine gemessen
- Bugs: Critical 0 · High 0 · Medium 0 · Low 0

## Akzeptanzkriterien
- ✅ AK-1: `audio-translator replay run <config>` schickt alle Aufnahmen nacheinander durch die Session-Pipeline; Report und Ergebnisdatei liegen in `<runs_dir>/<zeit>-<name>/` (Test `test_run_writes_report_results_and_records`).
- ✅ AK-2: nur Audio, Audio + Skript, Audio + Skript + Referenzen werden akzeptiert (`test_audio_only_recording`, `test_silent_recording_and_missing_reference`, Fake-Testsatz).
- ✅ AK-3: nur Fake-Engines → beschleunigt; `accelerated: false` → Echtzeit (`test_realtime_shows_expected_duration`).
- ✅ AK-4: in Echtzeit wird vorher „Erwartete Laufzeit" (Gesamtdauer des Audios) ausgegeben.
- ✅ AK-5: Session-Records (lag.csv usw.) jeder Aufnahme unter `recordings/<nr>-<name>/`.
- ✅ AK-6: fehlende Audiodatei, fehlendes Skript, fehlende Referenz, kaputte Baseline, unbekannte Option, ungültige Engine-Config → Exit 2, kein Lauf-Ordner, Meldung mit Feld und Grund (`test_invalid_recording_nothing_starts`, `test_invalid_run_config_cases`).
- ✅ AK-7: 1..20 s → Median 10,5, p95 19,05, Max 20 (`test_percentiles_linear_interpolation`).
- ✅ AK-8: pro Language Channel, Aufnahme und gesamt: Segmente, ok, failed, Lag start-/endbasiert mit Median/p95/Max (im Report gesehen).
- ✅ AK-9: Ziel „erreicht"/„verfehlt" pro Channel, Aufnahme, gesamt (`test_target_marked`).
- ✅ AK-10: Aufschlüsselung nach Satzzeichen, Pause, Zwangsschnitt, Eingangsende.
- ✅ AK-11: Längenbänder mit Anteil, Median, p95 (`test_length_bands`).
- ✅ AK-12: Lag pro Minute, leere Minuten als „leer" (`test_per_minute_with_empty_minutes`, langer Vortrag).
- ✅ AK-13: `failed` nur in der Anzahl (`test_failed_segments_only_counted`).
- ✅ AK-14: Stille-Aufnahme → „keine Segmente", Lauf bestanden.
- ✅ AK-15: BLEU/chrF pro Aufnahme und gesamt.
- ✅ AK-16: „keine Referenz", zählt nicht in die Gesamtwerte.
- ✅ AK-17: anders segmentierte, wortgleiche Übersetzung → BLEU 100, chrF 100 (`test_quality_independent_of_segmentation`).
- ✅ AK-18: COMET aus → Lader wird nicht aufgerufen, Report „nicht gemessen".
- ⚠️ AK-19: mit Ersatz-Scorer geprüft (pro Aufnahme und gesamt, Quelltext = Referenz-Transkript). Mit dem echten Modell: Installation (`uv sync --extra comet`) und Download von `Unbabel/wmt22-comet-da` klappen, das Laden wurde aber im Factory-Container (3 GB Speichergrenze) vom System beendet (Exit 137). Laut Spec lokal bzw. im Nightly zu prüfen.
- ✅ AK-20: Modell lässt sich nicht laden → Exit 2 vor der ersten Aufnahme, Meldung nennt Modell und Grund (`test_comet_model_cannot_load`).
- ✅ AK-21: verfehlte Grenzen mit Soll und Ist, Exit 1 (`test_limits_missed`).
- ✅ AK-22: Unterschied zur Baseline an jeder Zahl („(Δ …)").
- ✅ AK-23: Verschlechterung über Toleranz → genannt, Exit 1; innerhalb → bestanden (`test_baseline_regression_and_tolerance`).
- ✅ AK-24: alles eingehalten → Exit 0.
- ✅ AK-25: anderer Testsatz → Warnung, kein Vergleich (`test_baseline_of_other_testset_skipped`).
- ✅ AK-26: nur `replay baseline <lauf>` ersetzt die Baseline; ein Lauf allein ändert sie nicht (`test_missing_baseline_first_run`).
- ✅ AK-27: unvollständiger Lauf wird abgelehnt (Test und manuell mit echtem SIGINT).
- ✅ AK-28: Kopf mit Testsatz, Engine-Config, Zeitpunkt, Gesamtergebnis, Laufzeit, Speicher-Spitzenwert.
- ✅ AK-29: Lauf gegen die eigene Ergebnisdatei → überall „Δ ±0" (`test_same_results_as_baseline_show_zero_difference`).
- ✅ AK-30: echtes Ctrl+C (SIGINT) während des langen Vortrags → Report „⚠️ unvollständig", Exit 130 (manuell); dazu `test_interrupted_run_is_incomplete`.
- ✅ AK-31: Aufnahme mit abbrechendem Eingang → „fehlgeschlagen" mit Grund, die nächste läuft, Lauf nicht bestanden.
- ✅ AK-32: `tests/test_replay_fake_short.py` läuft in `uv run pytest` gegen `replay/fake-short.baseline.json` (unter 1 s); nur `failed`-Grenze, Lag-Ziel angezeigt.
- ✅ AK-33: 90-Minuten-Vortrag zweimal erzeugt → alle Dateien byte-gleich (manuell, en→de); kurze Variante als Test.
- ✅ AK-34: Abschnitte in fester Reihenfolge normal, dicht, lange Pausen, lange Sätze, Stille, normal.
- ✅ AK-35: langer Vortrag de→en: Lag-Maximum pro Minute steigt im dichten Abschnitt von ~5 s auf ~37 s, fällt nach den langen Pausen auf ~5 s; 8–10 Zwangsschnitte pro Minute im Abschnitt „lange Sätze". Als Test auf gekürztem Vortrag.
- ✅ AK-36: Referenzen sind natürliche Sätze; BLEU de→en 35,9, en→de 14,0 (stabil, nicht maximal).
- ✅ AK-37: kein Audio im Repo, nur Generator-Einstellungen mit Seed (Test prüft `git ls-files`).
- ✅ AK-38: Speicherwachstum erstes/letztes Drittel nach Minute 10 im langen Lauf +0 % (Schwelle 25 %); Logik als Unit-Test.
- ✅ AK-39: beide Richtungen zusammen in 22 s (Factory-Container, 4 Kerne), weit unter 3 min pro Richtung.
- ⏳ AK-40: Workflow `.github/workflows/nightly-replay.yml` (Zeitplan auf `main`, `workflow_dispatch`, Artefakt, Fehlschlag bei nicht bestandenem Harness) angelegt; der Lauf auf GitHub ist laut Spec nach dem Merge zu prüfen.

## Edge Cases
- ✅ EC-1: leerer Testsatz → Exit 2.
- ✅ EC-2: dieselbe Aufnahme zweimal → `01-demo-de`, `03-demo-de`.
- ✅ EC-3: leere Referenz → „keine Referenz" mit Warnung.
- ✅ EC-4: Referenz für andere Sprache → ignoriert mit Warnung.
- ✅ EC-5: alle Segmente `failed` → keine Lag-Statistik, 100 % failed.
- ✅ EC-6: Baseline fehlt → Hinweis, Lauf besteht, kann Baseline werden.
- ✅ EC-7: Baseline mit anderen Aufnahmen → wie AK-25.
- ✅ EC-8: zweimal Ctrl+C → sofortiges Ende, Status „incomplete", Exit 130 (manuell).
- ✅ EC-9: Lauf-Ordner nicht beschreibbar → Exit 2.
- ✅ EC-10: Aufnahme unter 1 Minute → eine Minute in der Tabelle.
- ✅ EC-11: Fake-Erkennung ohne Skript → Exit 2, Meldung nennt die Aufnahme.
- ✅ EC-12: COMET an, keine Referenz → kein Modell geladen, „keine Referenz".

## Bugs
Keine.

## Sicherheit
- Reines Kommandozeilen-Werkzeug ohne Netzwerkeingang; YAML wird mit SafeLoader gelesen; kein `eval`, kein Shell-Aufruf. Der Web-Server ist unverändert.
- Der Nightly-Workflow hat nur `contents: read`.

## Automatisierte Tests
- Unit/Integration: `tests/test_replay.py` (28 Tests), `tests/test_replay_fake_short.py` (2 Tests); gesamt 100 Python-Tests grün. Keine Oberfläche → keine E2E-Tests für dieses Feature.

## Screenshots
Keine: keine sichtbare Änderung an der Web-Oberfläche (Kommandozeilen-Werkzeug, Report als Markdown).
