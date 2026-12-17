# Design: PROJ-3 Passthrough on stage failure

**Spec:** [spec.md](spec.md)

Annahmen aus der Prüfung (Issue #4): Für AK-4 kommt eine Fake-Channel-Engine ohne Stufen dazu; der Lag-Vergleich in AK-15 bezieht sich auf den endbasierten Lag bei Fake-Engines ohne Verzögerung; Hinweistöne werden mit dem Original gemischt (EC-7).

## A) Komponenten

Keine Oberfläche. Neu ist ein Zustand pro Language Channel, der um die Channel-Engine herum liegt (die Engine-Schnittstelle bleibt unverändert):

```
Session
+-- Segmentierung (wie PROJ-1)
|   +-- Erkennungsausfall (Fehler/Zeitlimit) -> Ereignis "Passthrough" in die Warteschlange
|   +-- Segmente, die während eines Erkennungsausfalls geschnitten werden, sind markiert
+-- Auslöser von außen (in PROJ-3: Fake-Auslöser zu konfigurierter Sessionzeit; später Kostengrenze)
|   +-- Ereignis "Passthrough (dauerhaft)" in die Warteschlange
+-- Language Channel
|   +-- Channel-Zeitlimit: jedes Segment muss 6 s nach seinem Schnitt fertig sein, sonst "failed"
|   +-- Warteschlange in Speaker-Reihenfolge: Segmente und Ereignisse
|   +-- Wiedergabe mit zwei Modi
|       +-- Normal: Übersetzungen spielen wie in PROJ-1
|       |   Fehlgeschlagenes Segment oder Ereignis an der Reihe -> Passthrough beginnt
|       +-- Passthrough:
|           +-- Hinweiston "Übersetzung unterbrochen" (fallend), gemischt mit dem Original
|           +-- Original live vom Eingang, an seiner Zeitposition, um -12 dB leiser
|           +-- Segmente laufen weiter durch die Engine, werden aber nicht gespielt
|           +-- Zähler erfolgreicher Segmente in Folge; bei 2: Original endet,
|               Hinweiston "Übersetzung wieder da" (steigend), dann wieder Übersetzung
+-- Records: Status "passthrough", Passthrough-Zeiträume, Markierung in der Übersetzungsdatei, Log
```

**Ablauf beim Einstieg:** Die Wiedergabe spielt alles vor dem fehlgeschlagenen Segment fertig. Ist das fehlgeschlagene Segment (oder ein Ereignis) an der Reihe, beginnt der Zeitraum genau jetzt: Ab dieser Zeitposition schreibt der Channel das Eingangs-Audio leiser in die Ausgabe, sobald es ankommt, und legt in der ersten knappen Sekunde den Hinweiston darüber. So entsteht weder eine Lücke noch eine Verzögerung des Originals.

**Was zählt für die Rückkehr:** Nur Segmente, die nach Beginn des Zeitraums geschnitten wurden. Erfolgreich (innerhalb des Channel-Zeitlimits, mit Wörtern) zählt +1. Fehlgeschlagen, oder während eines Erkennungsausfalls geschnitten, setzt den Zähler auf 0. Segmente ohne Wörter zählen nicht und brechen nichts ab (EC-8). Segmente, die beim Einstieg schon in der Warteschlange warten (Rückstau, AK-11), bekommen `passthrough` und zählen nicht. Nach einem Auslöser von außen gibt es keine Rückkehr mehr.

**Rückkehr:** Beim Erreichen der Anzahl endet das Original an der aktuellen Zeitposition, direkt danach spielt der steigende Hinweiston, direkt danach die Übersetzung dieses Segments (Status `ok`, Lag ab Beginn der Übersetzung).

## B) Datenmodell

**Neue Config-Werte** (alle optional, Standard in Klammern):
- `timeouts.channel_timeout_s` (6): Zeit ab Schnitt, bis die übersetzte Sprache eines Segments fertig sein muss; muss > 0 sein
- `passthrough.attenuation_db` (-12): Absenkung des Originals; muss ≤ 0 sein (nie verstärken)
- `passthrough.recover_after` (2): erfolgreiche Segmente in Folge für die Rückkehr; mindestens 1
- `passthrough.simulated_triggers` (leer): Liste von Auslösern von außen mit Sessionzeit `at_s` und Grund `reason`

**Neue Fake-Channel-Engine** `fake` für `engines.channel`: ohne Stufen, spricht den erkannten Text als Töne; kann wie alle Fakes Verzögerung, Ausfälle und Hänger simulieren.

**Records** (Ordner wie in PROJ-1):
- `lag.csv`: Status jetzt `ok`, `failed` oder `passthrough`. Bei `passthrough` sind die Lag-Spalten leer, `failed_stage`/`failed_reason` nennen Stufe und Grund des auslösenden Ausfalls. Das auslösende Segment selbst ist `failed`.
- `translation.txt`: Beim Ende eines Zeitraums steht eine Markierungszeile `[Passthrough 12.3–45.6 s: translation: timeout after 4 s]`, gefolgt von den Zeilen der Segmente aus diesem Zeitraum (`(passthrough)`). Damit steht die Markierung vor den betroffenen Segmenten. Die Zeilen dieser Segmente werden dafür bis zum Ende des Zeitraums zurückgehalten; `lag.csv` wird weiter sofort geschrieben.
- `session.json`: pro Language Channel eine Liste der Passthrough-Zeiträume (Beginn, Ende, Stufe, Grund, ggf. weitere Gründe), sofort beim Einstieg mit offenem Ende eingetragen und beim Ende ergänzt; dazu Anzahl Segmente mit `passthrough`, Anzahl und Gesamtdauer der Zeiträume.
- `session.log`: „passthrough started" (Stufe, Grund, Segment, Zeitposition) und „translation back" (Dauer). Keine Warnung pro Segment mehr.
- Ausgabedatei: im Zeitraum das Eingangs-Audio × Absenkung an derselben Zeitposition; in den ersten ≤ 1 s zusätzlich der Hinweiston (begrenzt auf den gültigen Pegelbereich, nie übersteuert).

Zeiten immer in Sekunden auf der Zeitachse des Eingangs.

## C) Technische Entscheidungen

- **Channel-Zeitlimit als Hülle um die Channel-Engine:** Funktioniert für jede Engine (auch künftige ohne Stufen), ohne die Engine-Schnittstelle zu ändern. Das Stufen-Limit in der Kaskade bleibt; was zuerst greift, entscheidet.
- **Eine Warteschlange für Segmente und Ereignisse:** Erkennungsausfälle und Auslöser von außen werden wie ein Segment hinten angestellt. So wird automatisch alles fertig gespielt, was vorher übersetzt war, und kein Satz wird abgeschnitten.
- **Original direkt aus dem Eingangspuffer:** Die Session hält das Eingangs-Audio schon für die Segmente vor. Die Wiedergabe liest daraus und schreibt es an derselben Zeitposition in die Ausgabe. Dadurch ist die Ausgabedatei Sample für Sample gegen den Eingang prüfbar.
- **Hinweistöne werden erzeugt, nicht als Datei mitgeliefert:** zwei kurze Sinus-Tonfolgen (fallend 1000→750 Hz, steigend 750→1000 Hz, je unter 0,5 s, weich ein- und ausgeblendet). Sie klingen deutlich anders als die Fake-Sprache (viele kurze Töne pro Sekunde).
- **Zustand pro Language Channel:** Zustand, Zähler und Zeiträume liegen in einem eigenen Baustein, den PROJ-7 pro Channel vervielfacht und PROJ-4/5 auslesen können.
- **Auslöser von außen als Aufruf:** Die Session bietet „Passthrough auslösen (Stufe, Grund)" an. In PROJ-3 nutzt das nur der Fake-Auslöser aus der Config; PROJ-6 hängt später die Kostengrenze daran.

## D) Abhängigkeiten

- Keine neuen Pakete.

## E) Backend nötig?

Nein (keine Datenbank, kein Login). Alles läuft in der bestehenden Session als Kommandozeilen-Befehl.

## Decision Log

- **Markierung in `translation.txt` vor den Segmenten des Zeitraums, Zeilen bis zum Ende zurückgehalten** | **Alternative:** Markierung erst nach den Segmenten, alles sofort schreiben | **Abwägung:** Beginn und Ende stehen erst am Ende fest; die Markierung gehört lesbar vor die betroffenen Segmente. `lag.csv` bleibt sofort aktuell (2026-12-17)
- **Nur Segmente, die nach dem Einstieg geschnitten wurden, zählen für die Rückkehr** | **Alternative:** auch der Rückstau zählt | **Abwägung:** sonst würde bei Rückstau direkt nach dem Einstieg zurückgeschaltet (zwei Töne hintereinander), und genau dieser Rückstau soll laut AK-11 verworfen werden (2026-12-17)
- **Auslöser von außen und Erkennungsausfall reihen sich hinter wartende Segmente ein** | **Alternative:** sofortiger Einstieg | **Abwägung:** keine abgeschnittenen Sätze (AK-2), und die Übersetzungen davor sind schon bezahlt bzw. fertig (2026-12-17)
- **Lag des Rückkehr-Segments zählt ab Beginn der Übersetzung, nach dem Hinweiston** | **Alternative:** Lag ab Hinweiston | **Abwägung:** Lag misst, wann Listener die Übersetzung hören. Das Rückkehr-Segment hat dadurch knapp 0,5 s mehr Lag; die folgenden Segmente sind wieder wie vor dem Ausfall (AK-15) (2026-12-17)
- **Channel-Zeitlimit unter `timeouts`, Absenkung und Rückkehr-Anzahl unter `passthrough`** | **Alternative:** alles unter `passthrough` | **Abwägung:** Zeitlimits stehen zusammen; das Channel-Limit gilt auch ohne Passthrough-Gedanken (2026-12-17)

## Umsetzung

- **Neu:** `passthrough.py` (Hinweistöne, Absenkung, Mischen, Passthrough-Zeitraum), Fake-Channel-Engine `fake` (`engines/fakes.py`), Config-Felder `timeouts.channel_timeout_s` und `passthrough.*`, Beispiel-Config `config/demo-de-en-outage.yaml`.
- **Session:** Die Warteschlange enthält jetzt Segmente und Ereignisse (Erkennungsausfall, Auslöser von außen). Die Wiedergabe hat die Modi Normal und Passthrough; im Passthrough schreibt ein eigener Task das Eingangs-Audio abgesenkt an seiner Zeitposition in die Ausgaben, sobald es ankommt. `Session.trigger_passthrough(reason)` ist der Einstieg für PROJ-6.
- **Records:** `write_passthrough`, Zeiträume in `session.json` (`passthrough_periods`, `passthrough_summary`, `passthrough`), Markierungszeile in `translation.txt`. Die Kommandozeile nennt Passthrough-Segmente und -Zeiträume in der Zusammenfassung.
- **Hinweistöne:** je zwei Sinustöne à 0,18 s mit 0,04 s Pause (0,4 s): fallend 1000→750 Hz, steigend 750→1000 Hz.
- **Abweichung / Präzisierung:** Das Rückkehr-Segment hat 0,4 s mehr Lag (der Hinweiston steht davor). Ist es länger als die Pause bis zum nächsten Segment, verschiebt sich auch das nächste Segment um höchstens diese 0,4 s; danach ist der Lag wieder exakt wie ohne Ausfall (Test zu AK-15).
- **PROJ-1-Tests angepasst:** AK-31/33 (Ausfall → Passthrough statt Überspringen), AK-16, AK-32, AK-34, EC-7 und der Hänger-Test der Erkennung; die Log-Warnung „segment failed, skipped" entfällt (AK-12).
