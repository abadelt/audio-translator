# Design: PROJ-2 Replay harness and Lag report

**Spec:** [spec.md](spec.md)

Annahmen aus der Prüfung (Issue #3): Lag pro Minute und Lag-Ziel beziehen sich auf den startbasierten Lag; die Speicherprüfung misst den Speicherverbrauch über die Redezeit ab Minute 10 und vergleicht erstes mit letztem Drittel; „zur Baseline machen" ist ein eigener Unterbefehl, der nur vollständige, bestandene Läufe annimmt.

## A) Komponenten

Keine Oberfläche. Der Harness ist ein weiterer Kommandozeilen-Befehl im selben Python-Paket:

```
audio-translator replay run <run-config.yaml> [--runs-dir <ordner>] [--baseline <datei>] [--comet]
+-- Run-Config laden und komplett prüfen (vor der ersten Aufnahme)
|   +-- Testsatz: Aufnahmen (Datei oder generiert), Skript, Referenzen
|   +-- Engine-Config (Session-Config aus PROJ-1 ohne Eingang/Sprachen)
|   +-- pro Aufnahme die fertige Session-Config bauen und wie in PROJ-1 prüfen
|   +-- Baseline lesen, Lauf-Ordner anlegen, COMET-Modell laden (nur wenn eingeschaltet)
+-- Lauf: Aufnahmen nacheinander (nie parallel)
|   +-- normale Session-Pipeline aus PROJ-1, beschleunigt oder Echtzeit
|   +-- Speicher-Messung nebenher (alle 10 s Redezeit)
|   +-- Ctrl+C: aktuelle Aufnahme stoppen, Rest überspringen → „unvollständig"
+-- Auswertung
|   +-- Lag-Statistik aus den Lag-Records (lag.csv)
|   +-- Qualität: BLEU und chrF (immer), COMET (optional)
|   +-- Grenzen, Lag-Ziel, Baseline-Vergleich mit Toleranzen, Speicherwachstum
+-- Ausgabe: report.md + results.json im Lauf-Ordner, Exit-Code

audio-translator replay baseline <lauf-ordner> [--baseline <datei>]
+-- macht einen vollständigen, bestandenen Lauf zur neuen Baseline

audio-translator replay generate <generator-einstellungen.yaml> --direction de-en --out <ordner>
+-- erzeugt den langen Testvortrag (sonst macht das der Harness selbst bei Bedarf)
```

Dazu:
- **Kurzer Fake-Testsatz** (`replay/fake-short.yaml`): die beiden PROJ-1-Beispiele de→en und en→de mit Referenzen, eingecheckter Baseline; läuft als normaler pytest-Test in jedem Check.
- **Langer Testvortrag** (`replay/long-talk.yaml` + Generator-Einstellungen mit Seed): 90 Minuten je Richtung, wird bei Bedarf erzeugt und zwischengespeichert, nie eingecheckt.
- **Nightly** (`.github/workflows/nightly-replay.yml`): zeitgesteuert auf `main` und manuell startbar; Report und Ergebnisdatei als Artefakt.

## B) Datenmodell

**Run-Config** (YAML, Pfade relativ zur Datei, unbekannte Felder sind Fehler):
- `name`: Name des Laufs
- `testset`: Name und Liste der Aufnahmen (oder Pfad auf eine Testsatz-Datei mit demselben Inhalt)
- Pro Aufnahme: Name, Quell- und Zielsprache, entweder `audio` (WAV) oder `generated` (Generator-Einstellungen), optional `script` (für die Fake-Erkennung), optional `references` mit `transcript` und `translations` pro Zielsprache (Textdateien, ein Satz pro Zeile)
- `engine_config`: Session-Config aus PROJ-1 (Segmentierung, Zeitlimit, Engines, Seed). Eingang, Sprachen, Skript und Record-Ordner setzt der Harness pro Aufnahme.
- `accelerated`: Standard „ja"; wirkt nur, wenn alle Engines Fakes sind, sonst Echtzeit
- `target`: Lag-Ziel (Standard Median ≤ 3 s, p95 ≤ 5 s, startbasiert), wird immer angezeigt, ist keine Grenze
- `limits`: optionale absolute Grenzen: Lag Median und p95 (startbasiert), maximaler Anteil `failed`, maximaler Anteil Passthrough an der Audiodauer (PROJ-3, AK-33), Mindestwerte für BLEU, chrF, COMET, maximales Speicherwachstum (Standard 25 %)
- `tolerances`: Toleranzen für den Baseline-Vergleich (Standardwerte aus AK-23)
- `baseline`: Pfad zur Baseline-Datei (darf fehlen: erster Lauf)
- `comet`: an/aus (Standard aus), Modell fest `Unbabel/wmt22-comet-da`
- `runs_dir`, `generated_dir`: wohin Läufe und generierte Aufnahmen kommen (Standard `$AT_DATA_DIR/replay` bzw. `./data/replay`, `…/generated`)

**Lauf-Ordner** `<runs_dir>/<datum-uhrzeit>-<name>/`:
- `report.md`: Report (Markdown, Deutsch)
- `results.json`: alle Zahlen des Reports maschinenlesbar, dazu Fingerabdrücke von Testsatz und Engine-Config, Status, Grenzen, Toleranzen
- `recordings/<nr>-<name>/<session>/`: die vollständigen Session-Records aus PROJ-1 (lag.csv, transcript.txt, translation.txt, session.json, session.log, Ausgabe-Audio) — jede Zahl ist bis zum Segment zurückverfolgbar

**Baseline-Datei**: eine `results.json` eines früheren Laufs. Verglichen werden nur gleiche Zahlen an gleicher Stelle.

**Fingerabdrücke** (für „gleicher Testsatz / gleiche Engine-Config"): Testsatz = Namen, Sprachen und Inhalte (Prüfsumme) von Audio, Skript und Referenzen jeder Aufnahme, bei generierten Aufnahmen die Generator-Einstellungen; Engine-Config = Inhalt der Engine-Config plus Uhr (beschleunigt/Echtzeit).

**Generierter Testvortrag**: Audio (WAV), Skript, Referenz-Transkript, Referenzübersetzung, Abschnittsliste mit Zeiten. Zwischengespeichert unter `generated_dir/<prüfsumme der einstellungen>-<richtung>/`.

## C) Technische Entscheidungen

- **Harness nutzt nur die Session-Pipeline:** Pro Aufnahme wird eine normale Session-Config gebaut und mit denselben Funktionen wie `audio-translator session` geprüft und gestartet. Spätere Cloud- und CPU-Engines laufen ohne Änderung am Harness (engine-neutral).
- **Erst alles prüfen, dann starten (AK-6):** Jede Aufnahme wird vorab vollständig als Session-Config validiert (inkl. Aufbau der Engines), Referenzen werden gelesen, die Baseline wird geparst, der Lauf-Ordner wird angelegt und COMET (falls an) geladen. Erst dann startet die erste Aufnahme. Alle Fehler werden gesammelt und mit Feld und Grund gemeldet.
- **Beschleunigt nur mit Fakes (AK-3):** Die eingebauten Fake-Engines sind als „simulierbar" markiert. Sobald eine andere Engine in der Config steht oder die Run-Config es abschaltet, läuft der Harness in Echtzeit und zeigt vorher die erwartete Laufzeit (Summe der Audiodauer).
- **Perzentile mit linearer Interpolation** (wie Excel `PERZENTIL.INKL`, numpy-Standard): 1..20 → Median 10,5, p95 19,05.
- **`failed`-Segmente** zählen nur in der Anzahl, nicht im Lag. `passthrough`-Segmente (PROJ-3, AK-30 bis AK-33) werden getrennt gezählt, weder als `failed` noch im Lag; Zeiträume und Gesamtdauer stehen in einem eigenen Abschnitt. Aufnahmen ohne Segmente erscheinen als „keine Segmente". Aufnahmen, deren Session mit Fehler endet, stehen als fehlgeschlagen mit Grund im Report und zählen nicht in die Statistik; der Lauf ist dann nicht bestanden.
- **Lag pro Minute, nach Schnittgrund und Längenband** werden immer startbasiert ausgewertet (Annahme aus der Prüfung). Die Minuten-Tabelle zeigt zusätzlich die Zahl der Zwangsschnitte und, bei generierten Aufnahmen, den Abschnitt des Vortrags.
- **Qualität segmentierungsunabhängig (AK-17):** BLEU und chrF (sacrebleu, Standardeinstellungen) werden pro Aufnahme auf Dokumentebene berechnet: die ganze Übersetzung gegen die ganze Referenz. Gesamt = Korpus über alle Aufnahmen mit Referenz. Damit spielt es keine Rolle, wo die Pipeline schneidet.
- **COMET optional:** eigenes Extra `comet` (nicht in der Standard-Installation). Für COMET braucht es Satzpaare: die Übersetzung wird per Wortabgleich an die Referenzsätze angeglichen, Quelltext ist das Referenz-Transkript (gleich viele Zeilen wie die Referenzübersetzung). Das Modell wird vor der ersten Aufnahme geladen; klappt das nicht, bricht der Harness ab. Ohne Referenzen wird nichts geladen.
- **Grenzen und Baseline:** Grenzen gelten pro Aufnahme, pro Language Channel und gesamt. Der Baseline-Vergleich zeigt an jeder Zahl den Unterschied; als Verschlechterung zählen Lag Median/p95 (start- und endbasiert), Anteil `failed`, BLEU, chrF und COMET auf denselben drei Ebenen. Die Aufschlüsselungen (Schnittgrund, Länge, Minute) zeigen nur den Unterschied. Bei anderem Testsatz oder anderer Engine-Config: deutliche Warnung, kein Vergleich, nur Grenzen.
- **Exit-Codes:** 0 bestanden, 1 nicht bestanden, 2 ungültige Run-Config (nichts gestartet), 3 Laufzeitfehler (z. B. Platte voll), 130 unvollständig (Ctrl+C).
- **Ctrl+C:** Erstes Ctrl+C stoppt die laufende Aufnahme, überspringt den Rest und schreibt Report und Ergebnisdatei „unvollständig" für die fertigen Aufnahmen. Zweites Ctrl+C bricht die Session sofort ab; geschrieben wird nur noch das Nötigste ohne COMET. Unvollständige Läufe gelten nie als bestanden und werden nie Baseline.
- **Speicher:** Spitzenwert über den ganzen Lauf (Betriebssystem-Angabe). Für das Wachstum misst der Harness alle 10 s Redezeit den aktuellen Speicherverbrauch; ab Minute 10 werden erstes und letztes Drittel verglichen. Aufnahmen unter 13 Minuten: „nicht gemessen". Damit die Pipeline über 90 Minuten nicht wächst, gibt die Session das Audio bereits gesprochener Segmente frei.
- **Langer Testvortrag:** Generator mit Seed aus einem kleinen Satzkorpus (deutsch/englisch, natürliche Übersetzungen) in fester Abschnittsfolge: normal, dicht und schnell, lange Pausen (Speaker-Wechsel), lange Sätze ohne Satzzeichen, mehrminütige Stille, normal bis 90 Minuten. Die Referenzübersetzung ist der natürliche Satz, die Fake-Übersetzung arbeitet Wort für Wort → stabiler, nicht maximaler BLEU/chrF. Audio wird aus vorberechneten Tonstücken zusammengesetzt (schnell, ganzzahlig, auf jeder Maschine gleich).
- **Kurzer Testsatz in den Checks:** ein pytest-Test startet den Harness mit `replay/fake-short.yaml`; Grenze nur Anteil `failed`, Baseline eingecheckt. Laufzeit unter 5 s.
- **Nightly über GitHub Actions:** installiert mit uv, erzeugt den Vortrag, startet den Harness, lädt Report, Ergebnisdatei und Lag-Records als Artefakt hoch (auch bei Fehlschlag), schlägt fehl, wenn der Harness nicht besteht.

## D) Abhängigkeiten

- `sacrebleu`: BLEU und chrF, die Referenz-Implementierung der Forschung (bringt numpy mit)
- `unbabel-comet` als optionales Extra `comet`: COMET-Modell `Unbabel/wmt22-comet-da` (PyTorch, groß; nur bei Bedarf `uv sync --extra comet`)

## E) Backend nötig?

Nein. Reine Kommandozeilen-Werkzeuge im Python-Paket, Ergebnisse als Dateien. Der Web-Server bleibt unverändert.

## Decision Log

- **BLEU/chrF auf Dokumentebene** | **Alternative:** Neusegmentierung nach Referenzsätzen (mwerSegmenter) | **Abwägung:** Dokumentebene ist exakt segmentierungsunabhängig (AK-17 ergibt genau 100), deterministisch und schnell; die Satzangleichung braucht es nur für COMET, das Satzpaare erwartet. (2026-12-17)
- **Engine-Config = Session-Config aus PROJ-1** | **Alternative:** eigenes Format | **Abwägung:** Eine Config, die schon als Session läuft, funktioniert direkt im Harness; nichts doppelt pflegen. (2026-12-17)
- **Generierte Aufnahmen über die Einstellungen identifizieren** | **Alternative:** Prüfsumme des Audios | **Abwägung:** Das Audio ist groß (90 min) und könnte sich je Maschine in Rundungen unterscheiden; die Einstellungen mit Seed bestimmen den Inhalt eindeutig. (2026-12-17)
- **Toleranz-Prüfung nur für Kennzahlen, nicht für Aufschlüsselungen** | **Alternative:** jede Zahl prüfen | **Abwägung:** Einzelne Minuten oder seltene Schnittgründe schwanken bei echten Engines stark; das würde Fehlalarme erzeugen. Unterschiede werden trotzdem überall angezeigt. (2026-12-17)
- **Testhilfe „Eingang bricht ab"** pro Aufnahme (simuliertes Gerät aus PROJ-1) | **Alternative:** keine | **Abwägung:** So lässt sich AK-31 (Session endet mit Fehler) gezielt nachstellen, ohne Code zu ändern. (2026-12-17)
