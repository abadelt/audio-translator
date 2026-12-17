# PROJ-2: Replay harness and Lag report

**Status:** Planned
**Erstellt:** 2026-12-17

_Begriffe wie **Session**, **Segment**, **Language Channel**, **Lag** sind in [`GLOSSARY.md`](../../GLOSSARY.md) definiert. Hintergrund: [Briefing](../../docs/briefing.md) §4 (Lag, Qualität, Zuverlässigkeit) und §6 (Replay-Harness, Testdaten)._

## Abhängigkeiten
- PROJ-1: Session pipeline with fake engines (Session per Kommandozeile, Datei-Eingang, beschleunigter Modus, Lag-Record pro Segment)

## User Stories
- Als Entwickler möchte ich einen ganzen Testsatz von Aufnahmen mit einer Engine-Config durch die Pipeline schicken und einen Report bekommen, damit ich Lag und Qualität eines Engine-Setups auf einen Blick beurteilen kann.
- Als Entwickler möchte ich sehen, wie der Lag von Segmentlänge, Schnittgrund und Redezeit abhängt, damit ich Segmentierung und Lag-Steuerung (PROJ-10) gezielt einstellen kann.
- Als Entwickler möchte ich die Übersetzungsqualität mit BLEU und chrF (optional COMET) gegen Referenzübersetzungen messen, damit Engine-Vergleiche nicht nur auf Lag beruhen.
- Als Entwickler möchte ich jeden Lauf automatisch gegen feste Grenzen und gegen eine Baseline prüfen, damit Verschlechterungen bei jedem PR und jede Nacht auffallen.
- Als Product Owner möchte ich einen 90-minütigen Testvortrag in beiden Richtungen nächtlich durchlaufen lassen, damit Rückstau über einen langen Vortrag und die 90-Minuten-Stabilität laufend nachgewiesen sind.

## Außerhalb des Umfangs
- Echte Aufnahmen (FLEURS, echte Vorträge, eigene Aufnahmen) mitliefern, herunterladen oder deren Lizenzen prüfen. Das kommt mit dem ersten Feature mit echter Erkennung (PROJ-6 oder PROJ-17). Der Harness muss solche Aufnahmen nur lesen können.
- Cloud- oder CPU-Engines selbst (PROJ-6, PROJ-17) und die Kostengrenze für Cloud-Läufe (PROJ-6)
- Maßnahmen gegen Lag (knappe Übersetzung, Beschleunigung, Zusammenfassen, kürzere Segmentierungswerte): PROJ-10. PROJ-2 misst nur.
- Passthrough und Ausfallverhalten (PROJ-3), mehrere Language Channels in einer Session (PROJ-7). Der Report ist aber schon nach Language Channel gegliedert.
- Darstellung der Ergebnisse in der Operator-Ansicht (PROJ-5)
- Menschliche Stichproben zur Qualität (bleiben manuell, außerhalb des Harness)
- COMET-Varianten mit nicht-kommerzieller Lizenz (CometKiwi, XCOMET)

## Akzeptanzkriterien

### Testsatz und Lauf
- [ ] AK-1: Angenommen eine Run-Config mit Testsatz, Engine-Config, Grenzen und Baseline, wenn der Harness per Kommandozeile gestartet wird, dann laufen alle Aufnahmen des Testsatzes nacheinander durch die normale Session-Pipeline und am Ende liegen Report und Ergebnisdatei in einem eigenen Ordner pro Lauf.
- [ ] AK-2: Angenommen eine Aufnahme im Testsatz besteht aus Audio, optional Skript (für die Fake-Erkennung) und optional Referenz-Transkript und Referenzübersetzung pro Target Language, wenn der Testsatz gelesen wird, dann werden alle drei Varianten (nur Audio, Audio + Skript, Audio + Skript + Referenzen) akzeptiert.
- [ ] AK-3: Angenommen eine Engine-Config nur mit Fake-Engines, wenn der Harness läuft, dann nutzt er den beschleunigten Modus; angenommen die Run-Config schaltet ihn ab oder eine Engine braucht Echtzeit, dann läuft er in Echtzeit.
- [ ] AK-4: Angenommen ein Lauf in Echtzeit, wenn er startet, dann zeigt der Harness vorher die Gesamtdauer des Audios im Testsatz als erwartete Laufzeit an.
- [ ] AK-5: Angenommen ein Lauf, wenn er fertig ist, dann enthält sein Ordner die Session-Records jeder Aufnahme, sodass jede Zahl im Report bis zum einzelnen Segment zurückverfolgt werden kann.
- [ ] AK-6: Angenommen eine Run-Config mit einem der folgenden Fehler, wenn der Harness gestartet wird, dann startet keine einzige Aufnahme, der Exit-Code ist ungleich 0 und die Meldung nennt Datei bzw. Feld und Grund. Fehlerfälle: fehlende Audiodatei, fehlendes Skript bei Fake-Erkennung, fehlende oder unlesbare Referenzdatei, kaputte Baseline-Datei, unbekannte Option, ungültige Engine-Config.

### Lag-Statistik
- [ ] AK-7: Angenommen eine Aufnahme mit 20 Segmenten und startbasiertem Lag 1, 2, …, 20 s, wenn der Report erstellt wird, dann zeigt er Median 10,5 s, p95 19,05 s und Maximum 20 s (Perzentile mit linearer Interpolation, wie in gängigen Statistikprogrammen).
- [ ] AK-8: Angenommen ein beendeter Lauf, wenn der Report geöffnet wird, dann zeigt er pro Language Channel, pro Aufnahme und gesamt: Anzahl Segmente, Anzahl `ok` und `failed`, Lag startbasiert und endbasiert jeweils mit Median, p95 und Maximum.
- [ ] AK-9: Angenommen das Ziel Median ≤ 3 s und p95 ≤ 5 s (startbasiert), wenn der Report erstellt wird, dann ist pro Language Channel und Aufnahme sowie gesamt deutlich markiert, ob das Ziel erreicht oder verfehlt ist.
- [ ] AK-10: Angenommen ein beendeter Lauf, wenn der Report geöffnet wird, dann zeigt er den Lag (Median, p95) aufgeschlüsselt nach Schnittgrund (Satzzeichen, Pause, Zwangsschnitt, Eingangsende).
- [ ] AK-11: Angenommen ein beendeter Lauf, wenn der Report geöffnet wird, dann zeigt er Anteil und Lag (Median, p95) der Segmente in den Längenbändern unter 1,5 s, 1,5 bis unter 3 s, 3 bis unter 5 s und ab 5 s (Segmentlänge = Ende minus Start beim Speaker).
- [ ] AK-12: Angenommen eine Aufnahme von 10 Minuten, wenn der Report erstellt wird, dann zeigt er für jede Minute der Redezeit Median und Maximum des Lags der Segmente, die in dieser Minute beginnen; Minuten ohne Segmente sind als leer gekennzeichnet.
- [ ] AK-13: Angenommen `failed`-Segmente, wenn die Lag-Statistik berechnet wird, dann zählen sie nicht in Median, p95 und Maximum, aber in der Anzahl `failed`.
- [ ] AK-14: Angenommen eine Aufnahme ohne Segmente (nur Stille), wenn der Report erstellt wird, dann erscheint sie mit „keine Segmente", zählt nicht in die Lag-Statistik und gilt nicht als Fehler.

### Qualität
- [ ] AK-15: Angenommen eine Aufnahme mit Referenzübersetzung, wenn der Lauf fertig ist, dann zeigt der Report BLEU und chrF für diese Aufnahme und gesamt über alle Aufnahmen mit Referenz.
- [ ] AK-16: Angenommen eine Aufnahme ohne Referenzübersetzung, wenn der Report erstellt wird, dann steht dort „keine Referenz" statt eines Werts, und die Aufnahme zählt nicht in die Gesamtwerte der Qualität.
- [ ] AK-17: Angenommen eine Übersetzung, die Wort für Wort der Referenz entspricht, aber anders segmentiert ist als die Referenzsätze, wenn BLEU und chrF berechnet werden, dann sind beide Werte maximal (die Segmentierung der Pipeline verfälscht die Qualität nicht).
- [ ] AK-18: Angenommen COMET ist in der Run-Config nicht eingeschaltet, wenn der Harness läuft, dann wird kein COMET-Modell geladen oder heruntergeladen und der Report zeigt bei COMET „nicht gemessen".
- [ ] AK-19: Angenommen COMET ist eingeschaltet, wenn der Lauf fertig ist, dann zeigt der Report COMET (Modell `Unbabel/wmt22-comet-da`) pro Aufnahme mit Referenz und gesamt; als Quelltext dient das Referenz-Transkript, nicht der erkannte Text. (Lokal bzw. im Nightly geprüft, nicht in jedem Factory-Check.)
- [ ] AK-20: Angenommen COMET ist eingeschaltet, aber das Modell lässt sich nicht laden (z. B. kein Netzwerk), wenn der Harness startet, dann bricht er vor der ersten Aufnahme mit klarer Meldung ab (wie AK-6).

### Grenzen und Baseline
- [ ] AK-21: Angenommen Grenzen in der Run-Config (Lag Median und p95 startbasiert, maximaler Anteil `failed`, optional Mindestwerte für BLEU, chrF, COMET), wenn eine Grenze verfehlt wird, dann nennt der Report jede verfehlte Grenze mit Soll und Ist und der Harness endet mit Exit-Code ungleich 0.
- [ ] AK-22: Angenommen eine Baseline-Datei aus einem früheren Lauf, wenn der Report erstellt wird, dann zeigt er zu jeder Zahl den Unterschied zur Baseline.
- [ ] AK-23: Angenommen Toleranzen (Standard: Lag Median und p95 je höchstens 200 ms schlechter, BLEU und chrF je höchstens 1 Punkt niedriger, COMET höchstens 0,01 niedriger, Anteil `failed` höchstens 1 Prozentpunkt höher), wenn eine Zahl schlechter ist als Baseline plus Toleranz, dann nennt der Report sie als Verschlechterung und der Harness endet mit Exit-Code ungleich 0.
- [ ] AK-24: Angenommen alle Grenzen und Toleranzen sind eingehalten, wenn der Lauf endet, dann ist der Exit-Code 0.
- [ ] AK-25: Angenommen Testsatz oder Engine-Config des Laufs unterscheiden sich von denen der Baseline, wenn der Report erstellt wird, dann warnt er deutlich, überspringt den Baseline-Vergleich und prüft nur die absoluten Grenzen.
- [ ] AK-26: Angenommen ein vollständiger, bestandener Lauf, wenn der Entwickler ihn per Befehl zur neuen Baseline macht, dann ersetzt dessen Ergebnis die Baseline-Datei; ohne diesen Befehl ändert kein Lauf die Baseline.
- [ ] AK-27: Angenommen ein unvollständiger Lauf (siehe AK-30), wenn er zur Baseline gemacht werden soll, dann lehnt der Befehl das mit klarer Meldung ab.

### Report und Ergebnisdatei
- [ ] AK-28: Angenommen ein beendeter Lauf, wenn der Report geöffnet wird, dann ist er ohne weitere Werkzeuge lesbar (Markdown) und nennt oben: Testsatz, Engine-Config, Zeitpunkt, Gesamtergebnis (bestanden / nicht bestanden / unvollständig), Laufzeit und Spitzenwert des Speicherverbrauchs.
- [ ] AK-29: Angenommen ein beendeter Lauf, wenn die Ergebnisdatei gelesen wird, dann enthält sie alle Zahlen des Reports maschinenlesbar, und ein Lauf mit derselben Ergebnisdatei als Baseline zeigt überall Unterschied 0.

### Fehler und Abbruch
- [ ] AK-30: Angenommen ein laufender Harness, wenn der Entwickler Ctrl+C drückt, dann endet der Lauf, und Report und Ergebnisdatei für die bis dahin fertigen Aufnahmen werden geschrieben und deutlich als „unvollständig" markiert; der Exit-Code ist ungleich 0.
- [ ] AK-31: Angenommen eine Aufnahme, deren Session mit einem Fehler endet, wenn der Lauf weitergeht, dann steht sie im Report als fehlgeschlagen mit Grund, die übrigen Aufnahmen laufen trotzdem, und der Lauf gilt als nicht bestanden.

### Testdaten
- [ ] AK-32: Angenommen ein frisch ausgechecktes Repository, wenn die Standard-Checks laufen, dann läuft ein kurzer Fake-Testsatz (mindestens die Beispiele aus PROJ-1 in beiden Richtungen) beschleunigt durch den Harness, wird gegen eine im Repository liegende Baseline geprüft und bricht die Checks bei Verschlechterung ab. Als absolute Grenze gilt für diesen Fake-Testsatz nur der maximale Anteil `failed`, nicht das Lag-Ziel; der Report zeigt trotzdem, ob das Lag-Ziel erreicht ist (AK-9), ohne dass ein Verfehlen die Checks abbricht.
- [ ] AK-33: Angenommen der Generator für den langen Testvortrag mit gleichem Seed, wenn er zweimal läuft, dann entstehen identische Aufnahmen (Audio, Skript, Referenzen) für de→en und en→de von je 90 Minuten.
- [ ] AK-34: Angenommen der generierte lange Testvortrag, wenn sein Skript betrachtet wird, dann enthält er in fester Reihenfolge Abschnitte mit normalem Tempo, einen dichten schnellen Abschnitt fast ohne Pausen, lange Pausen (Speaker-Wechsel), lange Sätze ohne Satzzeichen und mehrminütige Stille.
- [ ] AK-35: Angenommen der lange Testvortrag de→en mit Fake-Engines, wenn der Harness ihn verarbeitet, dann zeigt der Lag pro Minute (AK-12) im dichten Abschnitt einen deutlichen Anstieg und nach den langen Pausen wieder einen Rückgang, und der Report zeigt Zwangsschnitte im Abschnitt mit langen Sätzen.
- [ ] AK-36: Angenommen der generierte Testvortrag, wenn seine Referenzen geprüft werden, dann sind die Referenzübersetzungen natürliche Sätze (nicht die Wort-für-Wort-Ausgabe der Fake-Übersetzung), sodass BLEU und chrF mit Fake-Engines einen stabilen, aber nicht maximalen Wert ergeben.
- [ ] AK-37: Angenommen ein frisch ausgechecktes Repository, wenn es geprüft wird, dann enthält es nicht das generierte Audio des langen Vortrags, sondern nur Generator-Einstellungen und Seed; der Harness erzeugt die Aufnahmen bei Bedarf selbst.

### Stabilität und Nightly
- [ ] AK-38: Angenommen ein Lauf über den 90-Minuten-Vortrag, wenn der Speicherverbrauch während der Verarbeitung gemessen wird und der Durchschnitt im letzten Drittel mehr als 25 % über dem Durchschnitt im ersten Drittel liegt (nach den ersten 10 Minuten Redezeit), dann gilt der Lauf als nicht bestanden mit dem Hinweis auf wachsenden Speicher (Schwelle konfigurierbar).
- [ ] AK-39: Angenommen der 90-Minuten-Vortrag mit Fake-Engines im beschleunigten Modus, wenn er auf der Entwicklungsmaschine (16 GB RAM, ohne GPU) läuft, dann ist er pro Richtung in höchstens 3 Minuten fertig.
- [ ] AK-40: Angenommen das Repository auf GitHub, wenn der nächtliche Workflow läuft (zeitgesteuert auf `main` und manuell startbar), dann verarbeitet er den 90-Minuten-Vortrag in beiden Richtungen mit Fake-Engines, prüft Baseline und `failed`-Grenze (wie AK-32 ohne Lag-Ziel als Grenze) und schlägt als Workflow fehl, wenn der Harness nicht besteht; Report und Ergebnisdatei sind am Workflow-Lauf abrufbar. (Nach dem Merge manuell geprüft.)

## Edge Cases
- EC-1: Leerer Testsatz: ungültige Run-Config wie AK-6.
- EC-2: Dieselbe Aufnahme zweimal im Testsatz: läuft zweimal, im Report unterscheidbar (z. B. durch laufende Nummer).
- EC-3: Referenzübersetzung leer oder nur Leerzeichen: wie „keine Referenz" (AK-16), mit Warnung.
- EC-4: Referenz für eine andere Target Language als die der Session: wird ignoriert, mit Warnung; für die Session-Sprache gilt „keine Referenz".
- EC-5: Alle Segmente einer Aufnahme `failed`: Lag-Statistik „keine gesprochenen Segmente", Anteil `failed` 100 %; Grenze für `failed` greift.
- EC-6: Baseline-Datei fehlt (erster Lauf): kein Vergleich, Hinweis im Report, Lauf kann trotzdem bestehen und zur Baseline gemacht werden.
- EC-7: Baseline enthält eine Aufnahme, die im Lauf fehlt (oder umgekehrt): gilt als anderer Testsatz (AK-25).
- EC-8: Ctrl+C zweimal schnell: sofortiges Ende; was geschrieben ist, bleibt lesbar; kein Report, der als bestanden gilt.
- EC-9: Ordner für Läufe nicht beschreibbar oder Platte voll: Start abgelehnt (AK-6) bzw. Abbruch mit Meldung und Exit-Code ungleich 0.
- EC-10: Sehr kurze Aufnahme (unter 1 Minute): Lag pro Minute zeigt nur eine Minute; alle anderen Auswertungen normal.
- EC-11: Echte Aufnahme ohne Skript, aber Engine-Config mit Fake-Erkennung: ungültige Run-Config (AK-6), Meldung nennt die Aufnahme.
- EC-12: COMET eingeschaltet, aber keine Aufnahme hat eine Referenz: COMET „keine Referenz", kein Modell-Download.

## Technische Anforderungen (optional)
- Läuft auf der Entwicklungsmaschine (Linux, 16 GB RAM, ohne GPU) und in der Factory, mit Fake-Engines ohne Netzwerk.
- Engine-neutral: Der Harness nutzt nur die Session-Pipeline und die Engine-Config aus PROJ-1; Cloud- und CPU-Engines (PROJ-6, PROJ-17) funktionieren später ohne Änderung am Harness.
- COMET und seine Abhängigkeiten sind optional und nicht Teil der Standard-Installation; Standard-Checks laden kein Modell.
- Qualitätsmessung so, dass die Segmentierung der Pipeline das Ergebnis nicht verfälscht (Angleichung an die Referenzsätze, wie in der Sprachübersetzungs-Evaluation üblich).
- Der kurze Fake-Testsatz läuft in jedem Factory-Check (AK-32) und darf die Checks höchstens um 1 Minute verlängern.
- Ergebnisdatei und Report sind die Grundlage für PROJ-5 (Lag-Anzeige) und PROJ-10 (Lag-Steuerung).

## Offene Fragen
- [ ] Die Standard-Toleranzen (200 ms, 1 Punkt BLEU/chrF, 0,01 COMET, 1 Prozentpunkt `failed`) und die Speicher-Schwelle (25 %) sind Startwerte; ob sie zu streng oder zu locker sind, zeigt die Erfahrung der ersten Wochen.

## Product Decisions
- Harness engine-neutral über die normale Session-Pipeline, heute mit Fake-Engines, später mit Cloud- und CPU-Engines: ein Werkzeug für alle Stufen, Ergebnisse vergleichbar (2026-12-17).
- Keine echten Aufnahmen in PROJ-2: Fake-Erkennung braucht ein Skript mit Wortzeiten, das echte Aufnahmen nicht haben; Beschaffung und Lizenzprüfung kommen mit echter Erkennung (PROJ-6/PROJ-17) (2026-12-17).
- Beschleunigter Modus mit Fake-Engines, Echtzeit mit echten Engines: nur Echtzeit liefert echten Lag (2026-12-17).
- Aufschlüsselung nach Schnittgrund, Segmentlänge und Redezeit: Carry-over aus dem PROJ-1-Review; Grundlage für die Entscheidung über kürzere Segmentierungswerte in PROJ-10 (2026-12-17).
- BLEU und chrF immer, COMET optional und standardmäßig aus, nur `wmt22-comet-da`: BLEU allein bestraft knappe Dolmetsch-Übersetzung (PROJ-10); COMET ist schwer (PyTorch, ~2,3 GB) und mit Fake-Übersetzung aussagelos; CometKiwi und XCOMET sind nicht kommerziell lizenziert (2026-12-17).
- COMET mit Referenz-Transkript als Quelltext: Erkennungsfehler sollen die Übersetzungsbewertung nicht verfälschen (2026-12-17).
- Absolute Grenzen plus Baseline-Vergleich mit Toleranz, Ergebnis als Exit-Code, Baseline nur per bewusstem Befehl: Verschlechterungen fallen automatisch auf, ohne dass die Messlatte still mitwandert (2026-12-17).
- Fake-Läufe (kurzer Testsatz in den Checks, Nightly) prüfen nur Baseline-Vergleich und `failed`-Grenze; das Lag-Ziel (Median ≤ 3 s, p95 ≤ 5 s) wird erst für Läufe mit echten Engines (ab PROJ-6/PROJ-17) als harte Grenze gesetzt: Mit den heutigen Segmentierungswerten verfehlt schon das PROJ-1-Beispiel das Ziel (Carry-over), und die Checks sollen Regressionen fangen, nicht von Anfang an rot sein. Das Lag-Ziel wird im Report trotzdem immer angezeigt (2026-12-17).
- Kurzer Fake-Testsatz in jedem Factory-Check, 90-Minuten-Vortrag nächtlich über GitHub Actions: schnelle Rückmeldung pro PR, Langzeitverhalten und Stabilität jede Nacht (2026-12-17).
- Langer Testvortrag 90 Minuten, beide Richtungen, feste Abschnitte, generiert statt eingecheckt: deckt Rückstau, Abbau, Zwangsschnitte und das 90-Minuten-Stabilitätsziel ab; keine Lizenzfragen, kein großes Repository (2026-12-17).
- Aufnahmen nacheinander, nie parallel: parallele Echtzeit-Läufe würden sich gegenseitig den Lag verfälschen (2026-12-17).
- Unvollständige Läufe gelten nie als bestanden und werden nie Baseline; Vergleich nur bei gleichem Testsatz und gleicher Engine-Config (2026-12-17).
