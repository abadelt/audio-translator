# QA-Bericht: PROJ-5 Operator view (#9)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-30 · **Commit:** Branch `factory/9` (Stand dieses Berichts)

## Ergebnis
**Produktionsreif:** Ja (mit einer manuellen Prüfung offen: AK-52, echtes Mikrofon)
- Akzeptanzkriterien: 55 von 56 automatisiert bzw. per Durchsicht bestanden, AK-52 nur manuell prüfbar (laut Spec)
- Bugs: Critical 0 · High 0 · Medium 0 · Low 0

## Akzeptanzkriterien
App, Start und Ende
- ✅ AK-1: Listener-, QR-Seite und Operator-Ansicht ohne Session erreichbar, App läuft nach Session-Ende weiter (`test_ak1_ak2_ak4_…`, E2E).
- ✅ AK-2: Zwei Sessions nacheinander ohne Neustart, je eigener Records-Ordner (`test_ak2_ak24_ak28_…`).
- ✅ AK-3: Session läuft ohne geöffnete Ansicht bis zum Ende (`test_ak3_…`), neue Ansicht zeigt den Stand (E2E Reload).
- ✅ AK-4: Ctrl+C beendet die Session geordnet, Records vollständig, Listener sehen „beendet" (`test_ak1_ak2_ak4_…` mit echtem LiveKit).
- ✅ AK-5: Befehl `session` unverändert, ohne Operator-Ansicht (`test_ak5_…`, alle PROJ-1–4-Tests grün).
- ✅ AK-6: QR-Seite zeigt vor jeder Session Adresse und WLAN aus den App-Einstellungen (`test_ak6_…`).

Zugang und Login
- ✅ AK-7: Andere Geräte bekommen 404, auch mit gültigem Login (`test_ak7_…`).
- ✅ AK-8: Mit `AT_OPERATOR_REMOTE=1` Login aus dem Netz, Warnung beim Start (`test_ak8_…`, `test_ak12_ak8_terminal_warnings`).
- ✅ AK-9: Ohne Login keine Daten, keine Steuerung, nur die Login-Seite (`test_ak9_…`, E2E).
- ✅ AK-10: Login 12 h, auch nach Neustart; Log out beendet ihn; Cookie HttpOnly/SameSite=Strict (`test_ak10_…`, E2E).
- ✅ AK-11: Falsches Passwort ohne Hinweis; nach 5 Fehlversuchen 30 s Sperre mit Wartezeit (`test_ak11_…`, E2E).
- ✅ AK-12: Fehlende oder Beispiel-Einstellungen sperren die Ansicht, Listener-/QR-Seite laufen, Hinweis im Terminal (`test_ak12_…`).
- ✅ AK-13: Anfragen fremder Websites (Origin, fehlender Header) werden abgelehnt (`test_ak13_…`).
- ✅ AK-14: Weder Passwort, Schlüssel noch Cookie in Log oder Antworten (`test_ak14_…`).

Vorbereitung
- ✅ AK-15: Config-Liste mit Name, Sprachen, Eingang, Auslieferung (`test_ak15_ak16_…`, E2E).
- ✅ AK-16: Ungültige Config mit Feld und Grund, nicht startbar (`test_ak15_ak16_…`, E2E, Screenshot).
- ✅ AK-17: Neue/geänderte Dateien gelten nach „Reload list" bzw. beim Start (`test_ak17_ak18_…`).
- ✅ AK-18: Leerer/fehlender Ordner: Pfad und Hinweis auf Beispiele (`test_ak17_ak18_…`, E2E).
- ✅ AK-19: Eingang aus der Config vorausgewählt, alle Geräte wählbar, Config-Datei unverändert (`test_ak19_ak20_…`, E2E).
- ✅ AK-20: Fehlendes Gerät „not connected", Start erst nach anderer Wahl (`test_ak19_ak20_…`, E2E).
- ✅ AK-21: Pegelanzeige ohne Session, Abfrage alle 100 ms, nichts gespeichert oder gesendet (`test_ak21_ak22_ak23_…`, E2E).
- ✅ AK-22: „No signal" nach 5 s unter −60 dBFS, „Too loud" ≥ 2 s, beide verhindern den Start nicht (`test_ak22_…`, E2E).
- ✅ AK-23: Datei als Eingang zeigt den Dateinamen statt Pegel (`test_ak21_ak22_ak23_…`, E2E).

Session steuern
- ✅ AK-24: Start mit Startprüfungen aus PROJ-4, Ansicht zeigt Zustand, Config, Sprachen, Dauer (`test_ak2_ak24_…`, E2E).
- ✅ AK-25: Fehlgeschlagene Startprüfung (LiveKit nicht erreichbar) mit Meldung, kein Rest, neuer Versuch möglich (`test_ak25_…`).
- ✅ AK-26: Stopp fragt in der Seite nach, Cancel behält die Session (`test_ak26_ak28_…`, E2E ohne Browser-Dialog).
- ✅ AK-27: Zweite Ansicht folgt Start/Stopp/Umschalten innerhalb von 2 s (E2E).
- ✅ AK-28: Zusammenfassung mit Art des Endes, Dauer, Segmenten, Passthrough, Lag wie lag.csv, Records (Tests, E2E, Screenshot).
- ✅ AK-29: Wegfallendes Gerät wird als Ursache genannt, Neustart mit anderem Eingang (`test_ak29_…`).

Source Language
- ✅ AK-30: Großer Umschalter mit beiden Sprachen, Wahl vor und während der Session (`test_ak30_…`, E2E).
- ✅ AK-31: Umschalten auf Englisch: ältere Segmente werden zu Ende gesprochen, dann Original in normaler Lautstärke (`test_ak31_ak32_ak34_…`).
- ✅ AK-32: Zurückschalten beendet das Original innerhalb 1 s, ab dem Klick wird übersetzt (`test_ak31_ak32_ak34_…`).
- ✅ AK-33: Listener sehen `Originalton` mit neutraler Zeile (`test_ak1_…_ak33_…`, E2E listener-follow).
- ✅ AK-34: Zeit zählt nicht als Passthrough/Fehler, Marker im Transkript, `source_language_switches` in session.json (`test_ak31_ak32_ak34_…`).
- ✅ AK-35: Umschalten beendet Passthrough, Rückkehr startet frisch (`test_ak35_…`).
- ✅ AK-53: „Play original audio" ohne Rückfrage, Hinweiston wie PROJ-3 (`test_ak53_ak54_ak56_…`, E2E).
- ✅ AK-54: Original bleibt trotz erfolgreicher Engines, bis „Resume translation" (`test_ak53_ak54_ak56_…`).
- ✅ AK-55: Rückkehr wie PROJ-3 nach der konfigurierten Anzahl erfolgreicher Segmente nach dem Klick (`test_ak55_…`, E2E).
- ✅ AK-56: Listener-Seite, Ansicht, Records und Log nennen den Operator als Grund (`test_ak53_ak54_ak56_…`).

Zustand und Lag
- ✅ AK-36: Kacheln für Eingang mit Pegel, VAD, Erkennung, Übersetzung, Sprachsynthese, Auslieferung, Channel (E2E, Screenshot).
- ✅ AK-37: OK/Degraded/Failed nach Regel, 60-s-Fenster (`test_ak37_stage_states`, `test_ak37_stage_outcomes_are_reported`).
- ✅ AK-38: Passthrough-Kachel mit Stufe, Grund und Dauer; bei gleicher Sprache `Original audio` (`test_ec4_ec11_ak38_…`, E2E, Screenshot).
- ✅ AK-39: Lag letztes Segment, Median und 95. Perzentil (5 min, gleiche Rechnung wie replay), Verlauf (`test_ak39_ak40_ec12_…`).
- ✅ AK-40: Normal / Warnung > 3 s / kritisch > 5 s mit Text und Symbol, nicht nur Farbe (`test_ak39_ak40_…`, Screenshot).
- ✅ AK-41: Anzahl verbundener Listener, höchstens 5 s alt, nichts gespeichert (`test_ak1_…_ak41_…` mit echtem LiveKit).
- ✅ AK-42: LiveKit-Ausfall → Auslieferung `Failed`, Session läuft, danach wieder `OK` (`test_ak42_…`).
- ✅ AK-43: Verbindungsverlust nach 5 s sichtbar, Werte veraltet, Schaltflächen gesperrt, Erholung (E2E, `format.test.ts`).

Listener-Seite folgt
- ✅ AK-44: „Die Session hat noch nicht begonnen" / „The Session hasn't started yet." (`test_ak1_…_ak44_…`, E2E).
- ✅ AK-45: Kanalliste innerhalb von 5 s ohne Neuladen (E2E listener-follow).
- ✅ AK-46: Gewählter Channel kommt in einer neuen Session innerhalb von 5 s zurück (E2E listener-follow).
- ✅ AK-47: Seite im Hintergrund holt den Stand beim Wiederanzeigen nach (E2E listener-follow).

Darstellung und Doku
- ✅ AK-48: 1280×720: Zustand, Stopp, Umschalter und alle Kacheln ohne Scrollen (E2E misst die Seitenhöhe, Screenshot).
- ✅ AK-49: axe-core (WCAG 2.2 AA) ohne Verstöße auf Login, Vorbereitung, laufender Session, Zusammenfassung; Bedienung per Tastatur (E2E).
- ✅ AK-50: Englisch, folgt hellem/dunklem Modus, keine Anfragen ins Internet (E2E prüft alle Requests).
- ✅ AK-51: `docs/venue.md` beschreibt Passwort, Start der App, Zugang von anderen Geräten mit Risiko und getrenntem Netz, Alternative `session` (Durchsicht).
- ⚠️ AK-52: Echtes Mikrofon: laut Spec nur manuell prüfbar, im Container ohne Audio-Hardware nicht getestet. Der Weg (sounddevice) ist derselbe wie in PROJ-1.

## Edge Cases
- ✅ EC-1: Gleichzeitiges Starten ergibt genau eine Session (`test_ec1_…`).
- ✅ EC-2: Schnelles Hin- und Herschalten: der letzte Klick gilt (`test_ec2_…`).
- ✅ EC-3: Login endet während der Session: Session läuft weiter, Ansicht verlangt das Passwort und zeigt danach den Stand (E2E).
- ✅ EC-4: Config-Datei während der Session gelöscht: Session läuft unberührt weiter (`test_ec4_ec11_ak38_…`).
- ✅ EC-5: Ausgestecktes Gerät vor dem Start: Neuladen der Liste stimmt, Pegel meldet das fehlende Gerät (`test_ak21_ak22_ak23_…`).
- ✅ EC-6: Audio-Unterstützung fehlt: Ursache und Abhilfe in der Ansicht, Configs mit Datei gehen weiter (`test_ec6_…`).
- ✅ EC-7: Config ohne Auslieferung: Kachel `Off`, Listener sehen weiter „noch nicht begonnen" (`test_ak2_ak24_ak28_…`).
- ✅ EC-8: Adresse/Port/WLAN in der Session-Config werden als „gilt nicht" angezeigt (`test_ec8_…`).
- ✅ EC-9: Nach Neustart läuft keine Session, nichts startet von selbst (`test_ec9_…`).
- ✅ EC-10: Stopp während des Starts hinterlässt keine halbe Session (`test_ec10_…`).
- ✅ EC-11: Lange Stille: Eingang „No signal", Stufen bleiben `OK` (`test_ec4_ec11_ak38_…`).
- ✅ EC-12: Ohne Segment zeigen Lag und Verlauf „–" (`test_ak39_ak40_ec12_…`, `format.test.ts`).
- ✅ EC-13: „Play original audio" im Fehler-Passthrough: kein zweiter Zeitraum, kein zweiter Ton (`test_ec13_…`).
- ✅ EC-14: Umschalten bei von Hand eingeschaltetem Original (`test_ec14_…`).
- ✅ EC-15: „Resume translation" hebt nur den Grund „Operator" auf (`test_ec15_…`).
- ✅ EC-16: Bei gleicher Sprache oder ohne Session ist „Play original audio" nicht verfügbar (`test_ec16_…`, `test_ak30_…`, Screenshot).

## Bugs
Keine offenen.

Aus dem Review am 2026-12-31 behoben (mit Tests, die vorher rot waren):
- **Ein- und ausgesteckte echte Geräte (AK-20, EC-5, AK-29):** PortAudio las die Geräteliste nur beim ersten Zugriff. Jetzt wird PortAudio bei „Reload devices", bei der Prüfung vor dem Start und während der Pegelanzeige eines fehlenden Geräts neu initialisiert, nur wenn kein Stream offen ist und nie aus zwei Threads zugleich (`test_operator_devices.py`, 8 Tests mit nachgebildetem `sounddevice`-Modul, auch Start → Gerät weg → Gerät wieder da → neuer Start).
- **Sprachumschalter während des Starts einer späteren Session (AK-30):** Der Klick ging an die vorige, beendete Session. Jetzt gilt er für die startende Session (`test_ak30_language_while_the_second_session_starts`).
- **Andere Schreibweisen des Pfads (AK-7):** `//operator.html`, `/%2e/operator.html`, `/OPERATOR.html` lieferten die Seite an andere Geräte. Jetzt wird der Pfad normalisiert geprüft und zusätzlich die tatsächlich ausgelieferte Datei (`test_ak7_other_spellings_of_the_operator_page_get_404`).

Aus der Abnahme (Runde 2) behoben:
- **„Reload devices" bei laufender Pegelanzeige (AK-20, EC-5):** Die Pegelvorschau eines vorhandenen Geräts hielt einen Stream offen, deshalb wurde die Liste nie neu eingelesen. Jetzt schließt „Reload devices" ohne laufende Session zuerst die Vorschau, liest die Liste neu ein, und die nächste Pegelabfrage öffnet die Vorschau wieder. Eine laufende Session wird nie unterbrochen (3 neue Tests in `test_operator_devices.py`: Gerät eingesteckt, nicht gewähltes Gerät ausgesteckt, Reload während der Session; jeweils `closed_by_terminate == 0`).

Aus dem Test mit echtem Mikrofon am 2026-12-31 (Review-Punkte 4 und 5) behoben:
- **Originalton und Hinweiston gingen bei verzögertem Eingang verloren (AK-31, AK-53):** Der Originalton wurde an der Stelle des Eingangs auf der Session-Uhr geschrieben. Kam der Eingang mehr als 0,1 s später (`LEAD_S`), hatte die Listener-Auslieferung diese Stelle schon als Stille gesendet und verwarf alles, auch den Hinweiston. Jetzt folgt der Originalton dem Eingang mit dessen Verzögerung: höchstens 0,05 s hinter der Session-Uhr, die Verzögerung wächst nur, wenn der Eingang später kommt, und das Beenden wartet nicht mehr auf den Eingang. Für Dateien und simulierte Geräte ändert sich nichts. Tests: `test_device_timing.py`, Originalton bei 50/110/150/300 ms vollständig bei der Auslieferung, Hinweiston bei 110/300 ms vollständig (ohne Fix ab 110 ms rot).
- **Rückstand echter Geräte wuchs und wurde nie aufgeholt (AK-52):** Die Zeit des Eingangs kam allein aus der Zahl der Samples. Jetzt gleicht eine Zeitachse jeden Block mit seiner Ankunftszeit ab (im Callback gemessen): Die Verzögerung des Geräts wird mit dem ersten Block übernommen, verlorene Zeit (verlorene Blöcke, zu langsame Uhr) wird mit Stille aufgefüllt, ein zu schnelles Gerät verliert ein paar Samples. Die eingefügte Stille zählt nie als „behind real time", die Übersetzung läuft weiter. Im Log stehen Callback-Probleme (`audio input problem`, z. B. input overflow, höchstens alle 10 s mit Anzahl), jede aufgefüllte Lücke und jedes Verwerfen. Tests mit nachgebildetem Gerät, das verzögert liefert, Blöcke verliert und 2 % zu langsam läuft, dazu 600 ms Verzögerung in einer ganzen Session (Segmente werden gesprochen, kein „behind real time") und eine Rechnung für einen 90-Minuten-Vortrag (200 ppm zu langsam, 400 verlorene Blöcke, Jitter).

Während der Entwicklung gefundene und behobene Probleme: Login-Ansicht zeigte kurz die Vorbereitung vor dem ersten Zustand (jetzt „Loading…"), Import-Kreis zwischen App und Operator-API.

## Sicherheit
- Operator-Pfade standardmäßig nur von der Maschine selbst (sonst 404, auch mit gültigem Cookie).
- Login-Cookie HMAC-signiert, HttpOnly, SameSite=Strict, 12 h; Passwortvergleich in konstanter Zeit; Sperre nach 5 Fehlversuchen für 30 s.
- Schreibende Anfragen brauchen den Header `X-Operator-Request: 1` und eine passende Origin (Schutz gegen fremde Websites).
- Beispielwerte aus `.env.example` werden als „nicht gesetzt" behandelt; Passwort, Secret und Cookies erscheinen in keinem Log und keiner Antwort.
- Config-Auswahl nur über IDs aus der Liste (kein freier Pfad), keine Pfadangaben aus dem Browser.
- Restrisiko (dokumentiert in `docs/venue.md`): Mit `AT_OPERATOR_REMOTE=1` läuft der Login über HTTP im lokalen Netz; Empfehlung getrenntes Netz.

## Automatisierte Tests
- Python: 289 Tests grün (nach dem Test mit echtem Mikrofon: +16 in `test_device_timing.py`; nach der Abnahme Runde 2: +3; nach dem Review: +10, `test_operator_devices.py` 8, je 1 in `test_operator_api.py` und `test_operator_control.py`)
- Python (erster Stand): 260 Tests grün (neu: `test_operator_session.py` 12, `test_operator_api.py` 17, `test_operator_control.py` 20, `test_operator_livekit.py` 3); ruff, mypy strict sauber.
- Frontend: Vitest 29 grün, svelte-check 0 Fehler, ESLint sauber, Build ok.
- E2E (Playwright, echter LiveKit-Server, Fake-Engines, simulierte Geräte): 42 grün, davon `operator.spec.ts` 12 und `listener-follow.spec.ts` 2; alle PROJ-4-Tests weiter grün.

## Screenshots
Im Pull Request (Login, Vorbereitung, laufende Session, gleiche Sprache, Zusammenfassung, Listener-Seite 375 px).
