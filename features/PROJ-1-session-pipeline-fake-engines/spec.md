# PROJ-1: Session pipeline with fake engines

**Status:** Planned
**Erstellt:** 2026-12-16

_Begriffe wie **Speaker**, **Session**, **Segment**, **Language Channel**, **Lag** sind in [`GLOSSARY.md`](../../GLOSSARY.md) definiert. Hintergrund: [Briefing](../../docs/briefing.md) §3–§6, [ADR 0001](../../docs/adr/0001-cascaded-pipeline-behind-channel-level-engine-contract.md)._

## Abhängigkeiten
- Keine (baut auf dem Projekt-Grundgerüst auf)

## User Stories
- Als Entwickler (oder Factory-Agent) möchte ich eine Session mit Fake-Engines und einer Audiodatei als Live-Eingang starten, damit ich die ganze Pipeline offline, ohne GPU und deterministisch testen kann.
- Als Operator möchte ich eine Session per Kommandozeile mit einer Session-Config starten und mit Ctrl+C beenden, damit ich die Pipeline ohne Oberfläche betreiben kann.
- Als Operator möchte ich als Eingang wahlweise eine Audiodatei (in Echtzeit abgespielt) oder ein lokales Audiogerät (Line-Feed oder Mikrofon) nutzen, damit ich sowohl mit Aufnahmen als auch live testen kann.
- Als Entwickler möchte ich die Übersetzung als Audiodatei auf derselben Zeitachse wie der Eingang bekommen und optional live über einen lokalen Lautsprecher hören, damit ich das Ergebnis prüfen kann.
- Als Entwickler möchte ich für jedes Segment einen Lag-Eintrag (start- und endbasiert) bekommen, damit Lag von Anfang an messbar ist.
- Als Entwickler möchte ich die Engine jeder Stufe per Config wählen und bei Fake-Engines Langsamkeit, Ausfälle und Hänger simulieren, damit ich Timing und Fehlerverhalten gezielt testen kann.

## Außerhalb des Umfangs
- Auslieferung an Listener über WebRTC/LiveKit (PROJ-4)
- Operator-Oberfläche, Umschalten der Source Language während der Session (PROJ-5)
- Passthrough bei Ausfällen und automatische Wiederherstellung (PROJ-3). In PROJ-1 wird ein fehlgeschlagenes Segment übersprungen.
- Replay-Harness mit Lag-Report (Median/p95) und Übersetzungsqualität (PROJ-2). PROJ-1 liefert nur die Lag-Einträge pro Segment.
- Cloud-Engines (PROJ-6) und leichte CPU-Engines mit echter Stimme, z. B. Piper, Pocket TTS, Silero VAD (PROJ-17)
- Mehrere Language Channels und Originalton bei Source = Target Language (PROJ-7)
- Lag-Steuerung: knappe Übersetzung, Beschleunigung, Zusammenfassen bei Rückstau (PROJ-10)
- Termbase (PROJ-9), Live-Untertitel (PROJ-11), Venue-Audioausgänge (PROJ-8)
- Netzwerk-Audioquellen (RTMP, SRT, WebRTC). Die Eingangs-Abstraktion muss sie später erlauben, gebaut werden sie nicht.
- Aufzeichnung des Original-Audios

## Akzeptanzkriterien

### Start, Config und Ende
- [ ] AK-1: Angenommen eine gültige Session-Config mit Fake-Engines, einer Audiodatei mit Skript als Eingang, Source Language `de` und Target Language `en`, wenn die Session per Kommandozeile gestartet wird, dann verarbeitet sie die Datei in Echtzeit, beendet sich nach dem letzten gesprochenen Segment selbst mit Exit-Code 0 und hat Audio-Ausgabe, Transkript, Übersetzung und Lag-Einträge geschrieben.
- [ ] AK-2: Angenommen dieselbe Config mit Source Language `en` und Target Language `de`, wenn die Session läuft, dann entstehen Segmente und Übersetzungen en→de nach denselben Regeln.
- [ ] AK-3: Angenommen eine Config mit einem der folgenden Fehler, wenn die Session gestartet wird, dann startet sie nicht, endet mit einem Exit-Code ungleich 0, die Fehlermeldung nennt das betroffene Feld und den Grund, und es werden keine Records angelegt. Fehlerfälle: unbekannte Sprache, Source = Target Language, unbekannte Engine, fehlende Eingangsdatei, fehlendes Skript für die Fake-Erkennung, negatives oder fehlendes Zeitlimit, unbekanntes Audiogerät.
- [ ] AK-4: Angenommen eine laufende Session, wenn der Operator Ctrl+C drückt, dann endet die Session innerhalb von 2 Sekunden mit Exit-Code 0, und alle bis dahin fertigen Segmente stehen vollständig in den Records.

### Eingang
- [ ] AK-5: Angenommen eine Audiodatei als Eingang, wenn die Session läuft, dann wird die Datei im Tempo der Echtzeit eingespeist (eine 20-Sekunden-Datei braucht im Echtzeit-Modus mindestens 20 Sekunden).
- [ ] AK-6: Angenommen ein lokales Audiogerät als Eingang, wenn die Session läuft, dann wird dessen Signal genauso verarbeitet wie eine Datei. (Lokal manuell geprüft, siehe Technische Anforderungen.)

### Segmentierung
- [ ] AK-7: Angenommen ein Skript mit Satzzeichen (`. , ; : ? !`), wenn die Erkennung ein Satzzeichen liefert, dann endet dort ein Segment.
- [ ] AK-8: Angenommen eine Sprechpause von mindestens 400 ms im Skript, wenn die Pause erreicht wird, dann endet dort ein Segment, auch ohne Satzzeichen.
- [ ] AK-9: Angenommen 7 Sekunden ununterbrochene Rede ohne Satzzeichen und ohne Pause, wenn sie verarbeitet wird, dann wird spätestens nach 5 Sekunden an der nächsten Wortgrenze geschnitten.
- [ ] AK-10: Angenommen ein Abschnitt, der kürzer als 0,5 Sekunden wäre, wenn er abgeschlossen wird, dann wird er mit dem folgenden Segment zusammengelegt.
- [ ] AK-11: Angenommen geänderte Werte für Pausenlänge, Zwangsschnitt oder Mindestlänge in der Config, wenn die Session läuft, dann gelten die geänderten Werte.

### Fake-Engines
- [ ] AK-12: Angenommen die Fake-Erkennung mit Skript, wenn die Audiodatei an der Stelle eines Wortes ankommt, dann liefert die Erkennung genau dieses Wort mit Satzzeichen, nicht früher als zu seinem Ende im Skript.
- [ ] AK-13: Angenommen die Fake-Übersetzung de→en, wenn ein Segment nur Wörter aus der Wortliste enthält, dann ist die Übersetzung genau die erwartete Wortfolge; unbekannte Wörter erscheinen unverändert und markiert.
- [ ] AK-14: Angenommen die Fake-Sprachsynthese mit 14 Zeichen pro Sekunde, wenn sie einen Text mit 28 Zeichen spricht, dann ist das erzeugte Audio 2,0 s (± 50 ms) lang, hörbar und deutlich als künstlich erkennbar (Töne, keine Stille).
- [ ] AK-15: Angenommen eine Fake-Engine mit konfigurierter Zusatzverzögerung von 500 ms, wenn sie aufgerufen wird, dann antwortet sie 500 ms später als ohne Verzögerung (± 20 ms); mit Jitter und Seed ist die Verzögerung bei gleichem Seed in jedem Lauf gleich.
- [ ] AK-16: Angenommen eine Fake-Engine, konfiguriert auf Ausfall bei jedem 3. Aufruf, wenn 9 Segmente verarbeitet werden, dann schlagen genau die Aufrufe 3, 6 und 9 fehl.
- [ ] AK-17: Angenommen eine Fake-Engine, konfiguriert auf Ausfall ab Sekunde 10, wenn die Session läuft, dann schlagen alle Aufrufe ab Sekunde 10 fehl und alle davor nicht.
- [ ] AK-18: Angenommen eine Fake-Engine, konfiguriert auf Hängen, wenn sie aufgerufen wird, dann antwortet sie nie.
- [ ] AK-19: Angenommen die Config wählt für eine Stufe eine andere Engine, die denselben Vertrag erfüllt, wenn die Session startet, dann nutzt die Pipeline diese Engine, ohne dass sich an der Pipeline etwas ändert.

### Reihenfolge und Ausgabe
- [ ] AK-20: Angenommen mehrere Segmente, deren Übersetzung in anderer Reihenfolge fertig wird (z. B. durch Verzögerung nur bei Segment 2), wenn sie gesprochen werden, dann in der Reihenfolge des Speakers und ohne Überlappung.
- [ ] AK-21: Angenommen die Übersetzungen dauern zusammen länger als die Rede, wenn sich ein Rückstau bildet, dann werden die Segmente nacheinander gesprochen, keines wird verworfen, beschleunigt oder zusammengelegt, und der Lag wächst messbar.
- [ ] AK-22: Angenommen eine beendete Session, wenn die Audio-Ausgabedatei des Language Channels abgespielt wird, dann steht jede gesprochene Übersetzung an der Zeitposition, an der sie in der Session zu hören begann, dazwischen ist Stille.
- [ ] AK-23: Angenommen in der Config ist zusätzlich ein lokaler Lautsprecher als Ausgabe gewählt, wenn die Session läuft, dann ist die Übersetzung dort live zu hören und die Ausgabedatei entsteht trotzdem. (Lokal manuell geprüft.)
- [ ] AK-24: Angenommen ein Segment wurde gesprochen, wenn danach irgendetwas passiert (spätere Korrektur der Erkennung, Fehler, Ende der Session), dann bleibt es unverändert in Ausgabe und Records; nichts Gesprochenes wird zurückgenommen.

### Lag und Records
- [ ] AK-25: Angenommen eine beendete Session, wenn der Lag-Record geöffnet wird, dann gibt es pro Segment genau einen Eintrag mit: Segment-Nummer, Start und Ende beim Speaker, Beginn der übersetzten Sprache, Lag startbasiert, Lag endbasiert, Status (`ok` oder `failed`) und bei `failed` Stufe und Grund; alle Zeiten auf der Zeitachse des Eingangs-Audios.
- [ ] AK-26: Angenommen ein Segment von Sekunde 3,0 bis 5,0, dessen Übersetzung bei Sekunde 5,2 zu hören beginnt, wenn es eingetragen wird, dann steht Lag startbasiert 2,2 s und Lag endbasiert 0,2 s.
- [ ] AK-27: Angenommen Fake-Engines ohne simulierte Verzögerung, wenn eine Datei mit Skript verarbeitet wird, dann ist der endbasierte Lag jedes Segments höchstens 300 ms.
- [ ] AK-28: Angenommen eine beendete Session, wenn ihr Record-Ordner geöffnet wird, dann enthält er pro Session das Transkript (Source Language) und die Übersetzung (Target Language) als Textdateien, Segment für Segment in Reihenfolge, plus den Lag-Record und die Audio-Ausgabe.
- [ ] AK-29: Angenommen eine laufende Session, wenn ein Segment fertig gesprochen ist, dann steht es spätestens 1 Sekunde später in Transkript, Übersetzung und Lag-Record (fortlaufendes Schreiben).
- [ ] AK-30: Angenommen zwei Sessions nacheinander, wenn beide beendet sind, dann hat jede ihren eigenen Record-Ordner und keine überschreibt die andere.

### Fehlerverhalten
- [ ] AK-31: Angenommen Übersetzung oder Sprachsynthese schlägt für ein Segment fehl, wenn das passiert, dann wird dieses Segment übersprungen, als `failed` mit Stufe und Grund eingetragen, im Log mit Session, Language Channel und Segment vermerkt, und das nächste Segment wird normal verarbeitet.
- [ ] AK-32: Angenommen eine Stufe antwortet nicht innerhalb des konfigurierten Zeitlimits (Standard 4 s), wenn das Limit überschritten ist, dann gilt der Aufruf als fehlgeschlagen wie in AK-31; eine spätere Antwort wird verworfen und nie gesprochen.
- [ ] AK-33: Angenommen ein übersprungenes Segment liegt zwischen zwei erfolgreichen, wenn gesprochen wird, dann wartet die Warteschlange nicht auf das übersprungene.
- [ ] AK-34: Angenommen die Erkennung fällt von Sekunde 10 bis 15 aus, wenn sie danach wieder funktioniert, dann läuft die Session weiter, die Rede zwischen 10 und 15 fehlt, ab 15 entstehen wieder normale Segmente.
- [ ] AK-35: Angenommen ein Audiogerät als Eingang, wenn es während der Session verschwindet, dann endet die Session mit einer klaren Fehlermeldung und Exit-Code ungleich 0; die bis dahin geschriebenen Records bleiben erhalten. (Im Test mit einer simulierten Eingangsquelle prüfbar.)

### Determinismus und Testbarkeit
- [ ] AK-36: Angenommen dieselbe Eingangsdatei, dasselbe Skript, dieselbe Config und derselbe Seed, wenn die Session zweimal läuft, dann sind Segmente, Übersetzungen und Lag-Werte in beiden Läufen identisch.
- [ ] AK-37: Angenommen der beschleunigte Modus (simulierte Uhr), wenn eine 60-Sekunden-Datei verarbeitet wird, dann dauert der Lauf deutlich weniger als 60 Sekunden und Segmente, Übersetzungen und Lag-Werte sind identisch mit dem Echtzeit-Lauf.
- [ ] AK-38: Angenommen ein frisch ausgechecktes Repository, wenn die Tests laufen, dann enthält es mindestens eine Beispiel-Audiodatei (20–60 s) mit deutschem Skript, Wortliste und Beispiel-Config, mit der AK-1 ohne Netzwerk und ohne GPU erfüllt wird. Das Audio darf synthetisch sein (die Fake-Erkennung liest die Wörter aus dem Skript), aber nicht von Dritten stammen (keine Lizenzfragen).

## Edge Cases
- EC-1: Eingangsdatei ohne Sprache (nur Stille): Die Session läuft bis zum Ende, erzeugt keine Segmente, schreibt leere Records mit Kopfzeilen und endet mit Exit-Code 0.
- EC-2: Eingangsdatei endet mitten in einem Wort oder Satz: Der angefangene Abschnitt wird als letztes Segment abgeschlossen, übersetzt und gesprochen.
- EC-3: Skript passt nicht zur Audiodatei (Skript länger als Audio): Wörter nach dem Ende des Audios werden ignoriert, mit einer Warnung im Log.
- EC-4: Skript-Zeiten überlappen oder sind nicht aufsteigend: Die Config gilt als ungültig (wie AK-3).
- EC-5: Segment nur aus unbekannten Wörtern: Wird mit allen Wörtern markiert durchgereicht und gesprochen (kein Fehler).
- EC-6: Ein einzelnes Wort ist länger als 5 Sekunden (z. B. gedehnt): Der Zwangsschnitt erfolgt nach dem Wort, nie mitten im Wort.
- EC-7: Alle Segmente schlagen fehl (z. B. Ausfall ab Sekunde 0): Die Session läuft bis zum Ende, alle Segmente sind `failed`, Ausgabe ist Stille, Exit-Code 0.
- EC-8: Ctrl+C während ein Segment gerade gesprochen wird: Das Segment wird in der Audio-Ausgabe an dieser Stelle abgeschnitten, steht aber mit seinem Beginn im Lag-Record.
- EC-9: Ctrl+C zweimal schnell hintereinander: Die Session endet sofort; was bis dahin geschrieben ist, bleibt lesbar (keine kaputten Dateien).
- EC-10: Record-Ordner nicht beschreibbar oder Platte voll beim Start: Die Session startet nicht (wie AK-3). Während der Session: Fehlermeldung, Session endet mit Exit-Code ungleich 0.
- EC-11: Sehr langer Rückstau (Sprachsynthese doppelt so lang wie die Rede, 60 s Eingang): Kein Segment geht verloren, die Session endet nach dem letzten gesprochenen Segment, der Lag des letzten Segments ist entsprechend groß.
- EC-12: Eingangsdatei in anderem Format oder anderer Abtastrate als erwartet: Wird umgewandelt, wenn möglich, sonst ungültige Config wie AK-3.

## Technische Anforderungen (optional)
- Läuft auf einer Linux-Maschine ohne GPU mit 16 GB RAM, ohne Netzwerk (Fake-Engines).
- Alle Akzeptanzkriterien außer AK-6 und AK-23 sind automatisiert testbar, ohne Audio-Hardware. AK-6 und AK-23 (echtes Audiogerät, Lautsprecher) werden lokal manuell geprüft; in der Factory reicht eine simulierte Eingangsquelle bzw. Ausgabe.
- Die Engine-Schnittstellen der Stufen (VAD, Erkennung, Übersetzung, Sprachsynthese) und die Kanal-Schnittstelle (Source-Audio rein, übersetztes Audio und optional Text raus) sind so gestaltet, dass Cloud-, CPU- und GPU-Engines sowie kombinierte Engines (Sprache→Text-Übersetzung, Sprache→Sprache) später ohne Umbau der Pipeline dazukommen (ADR 0001).
- Die Eingangs-Abstraktion erlaubt später Netzwerkquellen ohne Umbau.
- Lag wird von Anfang an als erstklassige Metrik behandelt: PROJ-2, PROJ-5 und PROJ-10 bauen auf den Lag-Einträgen auf.
- Logs strukturiert, mit Session, Language Channel und Segment.

## Offene Fragen
- [ ] Die Standardwerte (400 ms Pause, 5 s Zwangsschnitt, 0,5 s Mindestlänge, 4 s Zeitlimit, 14 Zeichen/s) sind Startwerte aus dem Briefing; ob sie für echte Rede passen, zeigt erst PROJ-2 mit echten Aufnahmen.

## Product Decisions
- Start per Kommandozeile mit Session-Config, keine Oberfläche: Operator-Ansicht (PROJ-5) und Listener-Seite (PROJ-4) bauen darauf auf; PROJ-1 bleibt ohne UI vollständig testbar (2026-12-16).
- Eingang Audiodatei in Echtzeit oder lokales Audiogerät: Datei für reproduzierbare Tests und das Replay-Harness, Gerät für echte Live-Tests (2026-12-16).
- Ausgabe als Audiodatei auf der Zeitachse des Eingangs, optional Lautsprecher: Ergebnis nachträglich prüfbar, ohne LiveKit (2026-12-16).
- Fake-Erkennung aus einem Skript mit Zeitangaben, inkrementell mit Satzzeichen: so lässt sich die Segmentierung realistisch und exakt testen (2026-12-16).
- Fake-Übersetzung per Wortliste de⇄en, unbekannte Wörter markiert durchgereicht: deterministisch und im Test exakt vorhersagbar (2026-12-16).
- Fake-Sprachsynthese künstlich (Töne), Dauer abhängig von der Textlänge, keine echte Stimme: exakte Timing-Tests, keine Modell-Downloads, keine Lizenzfrage (Piper ist inzwischen GPL). Echte Stimmen kommen mit PROJ-17 (2026-12-16).
- Fehler oder Zeitüberschreitung überspringt das Segment, die Session läuft weiter: Session soll nie wegen einer Stufe abbrechen; Passthrough ersetzt das Überspringen in PROJ-3 (2026-12-16).
- Strikte Reihenfolge, keine Überlappung, Rückstau wird nur gemessen: Gegenmaßnahmen sind eigenes Feature PROJ-10 (2026-12-16).
- Overhead-Budget 300 ms endbasierter Lag mit verzögerungsfreien Fake-Engines: macht den Eigenanteil der Pipeline am Lag-Ziel (Median ≤ 3 s) prüfbar (2026-12-16).
- Source und Target Language fest pro Session, beide Richtungen de⇄en, ein Language Channel, Source = Target abgelehnt: Umschalten kommt mit PROJ-5, mehrere Kanäle und Originalton mit PROJ-7 (2026-12-16).
