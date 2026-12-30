# PROJ-3: Passthrough on stage failure

**Status:** Planned
**Erstellt:** 2026-12-17

_Begriffe wie **Session**, **Segment**, **Language Channel**, **Passthrough**, **Lag** sind in [`GLOSSARY.md`](../../GLOSSARY.md) definiert. Hintergrund: [Briefing](../../docs/briefing.md) §4 (Zuverlässigkeit: „A Session never goes silent") und §6 (Fake-Engines simulieren Ausfälle)._

## Abhängigkeiten
- PROJ-1: Session pipeline with fake engines (Session per Kommandozeile, Fake-Engines mit simulierten Ausfällen und Hängern, Records, Ausgabedatei auf der Zeitachse des Eingangs)

## User Stories
- Als Listener möchte ich bei einem Ausfall der Übersetzung den Speaker im Original hören statt Stille, damit ich dem Vortrag weiter folgen kann.
- Als Listener möchte ich hören, wann die Übersetzung aussetzt und wann sie wieder einsetzt, damit ich verstehe, warum ich plötzlich das Original höre.
- Als Listener möchte ich, dass die Übersetzung nach einem Ausfall von selbst wieder einsetzt, ohne dass ich Übersetzungen von längst Gesagtem nachgereicht bekomme.
- Als Operator möchte ich, dass eine hängende Engine die Session nie verstummen oder endlos laufen lässt, damit eine Veranstaltung nicht an einer einzelnen Engine scheitert.
- Als Entwickler möchte ich in den Records und im Log sehen, wann, wie lange und warum ein Language Channel in Passthrough war, damit ich Ausfälle auswerten kann (auch im Replay-Report, später in der Operator-Ansicht).

## Außerhalb des Umfangs
- Fallback-Engine (Umschalten auf eine zweite Engine statt Passthrough): erst sinnvoll, wenn es zwei echte Engines gibt (PROJ-6, PROJ-17, PROJ-13); spätere Erweiterung.
- Gesprochene Hinweise in der Target Language („Die Übersetzung ist unterbrochen"): die Fake-Stimme kann das nicht; kommt mit einer echten Stimme (PROJ-17 oder später). PROJ-3 nutzt Hinweistöne.
- Anzeige des Passthrough-Zustands auf der Listener-Seite (PROJ-4) und in der Operator-Ansicht mit Gesundheit pro Stufe (PROJ-5). PROJ-3 liefert dafür nur Records und Log.
- Kostengrenze für Cloud-Engines (PROJ-6). PROJ-3 stellt nur sicher, dass Passthrough von außen ausgelöst werden kann (AK-20).
- Mehrere Language Channels (PROJ-7). Dass ein Ausfall von Übersetzung oder Sprachsynthese nur den betroffenen Channel trifft, wird mit PROJ-7 geprüft.
- Lag-Steuerung (Verdichten, Beschleunigen, harte Rückstau-Grenze): PROJ-10.

## Akzeptanzkriterien

### Einstieg in Passthrough
- [ ] AK-1: Angenommen ein Language Channel übersetzt normal, wenn ein Segment fehlschlägt (Übersetzung oder Sprachsynthese mit Fehler oder Zeitüberschreitung), dann geht der Channel in Passthrough, sobald dieses Segment an der Reihe wäre gespielt zu werden; das Segment selbst steht als `failed` mit Stufe und Grund im Lag-Record.
- [ ] AK-2: Angenommen vor dem fehlgeschlagenen Segment liegen bereits übersetzte Segmente in der Warteschlange, wenn der Fehler bekannt wird, dann werden diese zuerst vollständig gespielt; kein Satz wird mitten im Satz abgeschnitten.
- [ ] AK-3: Angenommen das Zeitlimit für den Channel (Standard 6 s ab Schnitt des Segments), wenn die übersetzte Sprache eines Segments bis dahin nicht fertig ist, dann gilt das Segment als `failed` mit Grund Zeitlimit, auch wenn die Engine später noch antwortet; die späte Antwort wird verworfen.
- [ ] AK-4: Angenommen eine Language-Channel-Engine, die nie antwortet (Fake-Engine mit simuliertem Hänger, ohne Stufen), wenn die Session läuft, dann geht der Channel spätestens 6 s nach dem Schnitt des ersten betroffenen Segments in Passthrough, die Session läuft bis zum Ende des Eingangs weiter und endet normal mit Exit-Code 0 (Carry-over aus dem PROJ-1-Review).
- [ ] AK-5: Angenommen das bestehende Zeitlimit pro Stufe aus PROJ-1, wenn das Zeitlimit für den Channel hinzukommt, dann gelten beide: Eine Stufe, die ihr Limit überschreitet, lässt das Segment sofort fehlschlagen; das Channel-Limit begrenzt die Gesamtzeit pro Segment.

### Was Listener hören
- [ ] AK-6: Angenommen ein Channel geht in Passthrough, wenn das passiert, dann hört man zuerst den Hinweiston „Übersetzung unterbrochen", danach das Original-Audio des Speakers ohne Verzögerung (an seiner eigenen Zeitposition auf der Zeitachse des Eingangs), um den konfigurierten Wert leiser (Standard −12 dB).
- [ ] AK-7: Angenommen eine beendete Session mit Passthrough, wenn die Ausgabedatei des Channels geprüft wird, dann entspricht sie im Passthrough-Zeitraum (nach dem Hinweiston) dem Eingangs-Audio an derselben Zeitposition, abgesenkt um den konfigurierten Wert.
- [ ] AK-8: Angenommen die Hinweistöne, wenn sie gespielt werden, dann sind „Übersetzung unterbrochen" und „Übersetzung wieder da" deutlich voneinander und von Sprache unterscheidbar (z. B. fallende und steigende Tonfolge) und jeweils höchstens 1 s lang.
- [ ] AK-9: Angenommen ein Channel in Passthrough, wenn die Session weiterläuft, dann gibt es keine Stille außer der Stille im Original selbst; zwischen Hinweiston und Original liegt keine hörbare Lücke.

### Während Passthrough
- [ ] AK-10: Angenommen ein Channel in Passthrough, wenn neue Segmente geschnitten werden, dann werden sie weiter an die Engines geschickt, ihre Ergebnisse aber nicht gespielt (Ausnahme AK-13); sie stehen im Lag-Record mit Status `passthrough`, leeren Lag-Spalten und Grund.
- [ ] AK-11: Angenommen beim Einstieg in Passthrough warten bereits übersetzte Segmente hinter dem fehlgeschlagenen in der Warteschlange, wenn Passthrough beginnt, dann werden sie nicht nachträglich gespielt, sondern bekommen den Status `passthrough`.
- [ ] AK-12: Angenommen ein Channel in Passthrough, wenn weitere Segmente fehlschlagen, dann bleibt der Channel in Passthrough, und das Log schreibt keine Warnung pro Segment (nur Einstieg und Rückkehr, AK-18).

### Rückkehr zur Übersetzung
- [ ] AK-13: Angenommen ein Channel in Passthrough, wenn 2 Segmente nacheinander (Anzahl konfigurierbar) innerhalb des Channel-Zeitlimits erfolgreich übersetzt sind, dann wird das zweite davon wieder als Übersetzung gespielt (Status `ok` mit Lag); unmittelbar davor endet das Original und der Hinweiston „Übersetzung wieder da" erklingt. Das erste erfolgreiche Segment bleibt `passthrough`.
- [ ] AK-14: Angenommen ein Channel in Passthrough mit Ausfällen im Wechsel (z. B. jeder zweite Aufruf schlägt fehl), wenn die Session läuft, dann bleibt der Channel in Passthrough, bis die konfigurierte Anzahl erfolgreicher Segmente direkt nacheinander erreicht ist; er wechselt nicht bei jedem Segment hin und her.
- [ ] AK-15: Angenommen ein Ausfall der Übersetzung von Sekunde 10 bis 20 (simuliert), wenn die Session eine Datei mit Skript verarbeitet, dann ist der Channel ab dem ersten betroffenen Segment in Passthrough und spielt nach der Rückkehr wieder normale Übersetzungen; nach der Rückkehr ist der Lag wieder so wie vor dem Ausfall (± 50 ms im beschleunigten Modus), weil kein Rückstau nachgeholt wird.

### Records und Log
- [ ] AK-16: Angenommen eine beendete Session, wenn der Lag-Record geöffnet wird, dann hat weiterhin jedes Segment genau einen Eintrag, Status ist `ok`, `failed` oder `passthrough`, und bei `passthrough` stehen Stufe und Grund des auslösenden Ausfalls.
- [ ] AK-17: Angenommen eine beendete Session mit Passthrough, wenn ihre Records geöffnet werden, dann gibt es pro Language Channel eine Liste der Passthrough-Zeiträume mit Beginn, Ende, auslösender Stufe und Grund (Zeiten auf der Zeitachse des Eingangs), und die Session-Zusammenfassung nennt Anzahl und Gesamtdauer der Zeiträume.
- [ ] AK-18: Angenommen ein Channel geht in Passthrough und kehrt zurück, wenn das Log geöffnet wird, dann steht dort „Passthrough begonnen" mit Session, Language Channel, Stufe und Grund und „Übersetzung wieder da" mit Dauer des Zeitraums.
- [ ] AK-19: Angenommen ein Passthrough-Zeitraum, wenn die Übersetzungsdatei geöffnet wird, dann steht an der richtigen Stelle eine Markierungszeile mit Beginn, Ende, Stufe und Grund (z. B. `[Passthrough 12.3–45.6 s: translation: timeout after 4 s]`).

### Auslöser von außen und gemeinsame Stufen
- [ ] AK-20: Angenommen ein Auslöser von außerhalb des Channels (in PROJ-3 ein Fake-Auslöser zu einer konfigurierten Sessionzeit, mit eigenem Grund, z. B. „Kostengrenze"), wenn er auslöst, dann geht der Channel ohne fehlgeschlagenes Segment in Passthrough, bleibt darin bis zum Ende der Session (keine automatische Rückkehr) und Records und Log nennen den Grund.
- [ ] AK-21: Angenommen die Erkennung schlägt fehl (Fehler oder Zeitüberschreitung bei einem Aufruf), wenn das passiert, dann geht der Channel in Passthrough mit Stufe `recognition`, sobald die vorher übersetzten Segmente gespielt sind; Segmente, die während des Ausfalls geschnitten werden, bekommen `passthrough`.
- [ ] AK-22: Angenommen die Erkennung fällt von Sekunde 10 bis 15 aus, wenn sie danach wieder antwortet, dann kehrt der Channel nach den konfigurierten erfolgreichen Segmenten zurück wie in AK-13 (ersetzt das Verhalten von PROJ-1 AK-34, bei dem die Rede still fehlte).
- [ ] AK-23: Angenommen die Sprachaktivitätserkennung schlägt fehl, wenn das passiert, dann bleibt es beim Verhalten aus PROJ-1 (Sprache annehmen, Warnung im Log), und der Channel geht nicht in Passthrough.

### Config und Ende der Session
- [ ] AK-24: Angenommen eine Config, wenn sie geladen wird, dann sind Channel-Zeitlimit, Absenkung des Originals (in dB) und Anzahl erfolgreicher Segmente für die Rückkehr einstellbar; fehlt einer der Werte, gilt der Standard (6 s, −12 dB, 2); ungültige Werte (Zeitlimit ≤ 0, Absenkung > 0 dB, Anzahl < 1) werden beim Start mit Meldung abgelehnt (Exit-Code 2 wie in PROJ-1).
- [ ] AK-25: Angenommen ein Channel ist bei Ende des Eingangs noch in Passthrough, wenn die Session endet, dann endet der Zeitraum mit dem Ende der Session, die Session gilt als normal beendet und der Exit-Code ist 0.
- [ ] AK-26: Angenommen ein Channel in Passthrough, wenn der Entwickler Ctrl+C drückt, dann endet die Session wie in PROJ-1, der offene Passthrough-Zeitraum wird mit dem Zeitpunkt des Abbruchs abgeschlossen und steht in den Records.
- [ ] AK-27: Angenommen dieselbe Datei, Config (inklusive simulierter Ausfälle) und derselbe Seed, wenn die Session zweimal im beschleunigten Modus läuft, dann sind Passthrough-Zeiträume, Segment-Status und Ausgabedatei identisch.
- [ ] AK-28: Angenommen ein frisch ausgechecktes Repository, wenn die Tests laufen, dann enthält es eine Beispiel-Config mit simuliertem Ausfall (de→en), mit der Einstieg in Passthrough, Original-Audio und Rückkehr ohne Netzwerk und Audio-Hardware vorgeführt werden können.
- [ ] AK-29: Angenommen die Beispiel-Config mit simuliertem Ausfall und ein lokaler Lautsprecher als Ausgabe, wenn die Session in Echtzeit läuft, dann sind Hinweistöne, leiseres Original und Rückkehr der Übersetzung live zu hören. (Lokal manuell geprüft.)

### Replay-Report (Carry-over zu PROJ-2)
- [ ] AK-30: Angenommen ein Replay-Lauf mit Passthrough, wenn der Report geöffnet wird, dann zeigt die Lag-Übersicht pro Language Channel, pro Aufnahme und gesamt die Anzahl `passthrough`-Segmente in einer eigenen Spalte; sie zählen weder als `failed` (auch nicht im Anteil `failed`) noch in den Lag.
- [ ] AK-31: Angenommen ein Replay-Lauf mit Passthrough, wenn der Report geöffnet wird, dann zeigt ein Abschnitt „Passthrough" auf denselben Ebenen Anzahl, Gesamtdauer und Anteil der Zeiträume an der Audiodauer und listet jeden Zeitraum mit Aufnahme, Beginn, Ende, Dauer, Stufe und Grund; die Ergebnisdatei enthält dieselben Angaben. Ohne Passthrough steht dort „Kein Passthrough.".
- [ ] AK-32: Angenommen eine Baseline aus der Zeit vor PROJ-3 (ohne Passthrough-Angaben), wenn ein Lauf damit verglichen wird, dann gelten ihre Passthrough-Zahlen als 0. Passthrough-Zahlen zeigen nur den Unterschied und zählen nicht als Verschlechterung.
- [ ] AK-33: Angenommen eine Grenze `passthrough_max_pct` in der Run-Config (optional, Anteil der Audiodauer in Passthrough), wenn sie überschritten wird, dann nennt der Report sie mit Soll und Ist und der Harness endet mit Exit-Code ungleich 0, auch wenn kein Segment `failed` ist (z. B. Ausfall der Erkennung). Für die beiden Fake-Testsätze gilt 0.

## Edge Cases
- EC-1: Ausfall ab Sekunde 0, alle Segmente schlagen fehl: Der Channel ist von Anfang bis Ende in Passthrough, die Ausgabe ist der Hinweiston und danach das ganze Original leiser, Exit-Code 0 (ersetzt PROJ-1 EC-7, wo die Ausgabe Stille war).
- EC-2: Ausfall genau im letzten Segment: Passthrough beginnt, spielt das Original bis zum Ende des Eingangs, Zeitraum endet mit der Session.
- EC-3: Rückkehr-Bedingung erfüllt, aber das Segment kommt erst nach Ende des Eingangs: Es wird noch als Übersetzung gespielt wie jedes letzte Segment in PROJ-1; der Zeitraum endet unmittelbar davor.
- EC-4: Ein neuer Ausfall direkt nach der Rückkehr: neuer Passthrough-Zeitraum mit eigenem Eintrag; die Zeiträume überlappen nie.
- EC-5: Auslöser von außen (AK-20), während der Channel wegen eines Ausfalls schon in Passthrough ist: kein zweiter Zeitraum und kein zweiter Hinweiston; ab dann gibt es keine automatische Rückkehr mehr, Records nennen beide Gründe.
- EC-6: Original-Audio mit Pegel nahe Vollaussteuerung: wird nur abgesenkt, nie verstärkt; keine Übersteuerung in der Ausgabedatei.
- EC-7: Rede, die während des Passthrough-Einstiegs vom Hinweiston überdeckt wird: Das Original läuft unter dem Hinweiston weiter (gemischt oder kurz verdeckt), es wird nicht verzögert nachgeholt.
- EC-8: Segment ohne erkannte Wörter (nur Geräusch) während Passthrough: zählt nicht als erfolgreiches Segment für die Rückkehr, bricht aber eine Folge erfolgreicher Segmente auch nicht ab.
- EC-9: Channel-Zeitlimit kürzer als das Zeitlimit pro Stufe: erlaubt; dann greift das Channel-Limit zuerst, mit Hinweis im Log beim Start.
- EC-10: Session ganz ohne Segmente (nur Stille): kein Passthrough, Ausgabe Stille wie in PROJ-1.

## Technische Anforderungen (optional)
- Alle Akzeptanzkriterien außer AK-29 sind automatisiert testbar, ohne Audio-Hardware und ohne Netzwerk, mit den Fake-Engines aus PROJ-1 (simulierte Fehler, Verzögerung, Hänger).
- Die Engine-Schnittstelle aus PROJ-1 bleibt unverändert: Passthrough und Channel-Zeitlimit funktionieren für jede Language-Channel-Engine, auch für künftige ohne Stufen (PROJ-13).
- Der Passthrough-Zustand ist pro Language Channel geführt, damit mehrere Channels (PROJ-7) unabhängig voneinander ausfallen können.
- Zustand und Zeiträume sind so festgehalten, dass Operator-Ansicht (PROJ-5), Listener-Seite (PROJ-4) und Replay-Report (PROJ-2) sie lesen können.
- Ersetzt das Verhalten aus PROJ-1 AK-31 und AK-33 (fehlgeschlagenes Segment wird übersprungen, danach normal weiter), AK-34 (Rede fehlt während eines Erkennungsausfalls) und EC-7 (Stille bei Totalausfall); die bestehenden Tests dazu werden angepasst.

## Offene Fragen
- [ ] Standardwerte 6 s Channel-Zeitlimit, −12 dB und 2 erfolgreiche Segmente sind Startwerte; ob sie im Saal passen, zeigt der erste Test mit echten Engines und echter Beschallung.

## Product Decisions
- Passthrough als Modus mit Live-Original statt Ersatz nur des fehlgeschlagenen Segments: Bei einem längeren Ausfall würde sonst jedes Segment erst das Zeitlimit abwarten, und bei Ausfällen im Wechsel würden Listener ständig zwischen den Sprachen springen (2026-12-17).
- Einstieg schon beim ersten fehlgeschlagenen Segment: Stille ist für Listener das Schlimmste (2026-12-17).
- Rückkehr erst nach 2 erfolgreichen Segmenten nacheinander, konfigurierbar: verhindert Hin-und-her-Schalten bei wackligen Engines (2026-12-17).
- Original live und um −12 dB leiser, Rückstau wird verworfen: Listener hören, was gerade gesagt wird, und bekommen nach der Rückkehr keine veralteten Übersetzungen (2026-12-17).
- Hinweistöne statt gesprochener Hinweise: Die Fake-Stimme kann keine Ansage sprechen; gesprochene Hinweise kommen mit einer echten Stimme (2026-12-17).
- Channel-Zeitlimit von 6 s ab Schnitt, zusätzlich zum Zeitlimit pro Stufe: Carry-over aus dem PROJ-1-Review; eine hängende Channel-Engine darf die Session nicht verstummen oder endlos laufen lassen (2026-12-17).
- Passthrough-Einstieg erst, wenn das fehlgeschlagene Segment an der Reihe ist: Bereits übersetzte Sätze werden nicht abgeschnitten (2026-12-17).
- Neuer Status `passthrough` im Lag-Record, Passthrough-Zeiträume pro Channel in den Records, Markierung in der Übersetzungsdatei, Exit-Code 0: Passthrough ist gewolltes Verhalten, kein Fehler, muss aber für Auswertung und Operator-Ansicht nachvollziehbar sein (2026-12-17).
- Erkennungsausfall schickt den Channel in Passthrough (Erkennung läuft einmal pro Session, also später alle Channels); Ausfall der Sprachaktivitätserkennung nicht, weil die Übersetzung weiter funktioniert (2026-12-17).
- Keine Fallback-Engine in PROJ-3, aber Passthrough von außen auslösbar: Fallback braucht zwei echte Engines; der Auslöser von außen ist die Grundlage für die Kostengrenze in PROJ-6 (2026-12-17).
