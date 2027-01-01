# QA-Bericht: PROJ-6 Cloud engines (Mistral) (#11)

**Spec:** [spec.md](spec.md) · **Design:** [design.md](design.md)
**Getestet am:** 2026-12-31 · **Commit:** `97c7d2f` (+ Tests und dieser Bericht)

Alle Tests laufen ohne Mistral-Schlüssel und ohne Internet gegen den simulierten Dienst
(`audio-translator mistral-sim`), der auf den aufgezeichneten echten Antworten in
`tests/fixtures/mistral/` beruht. AK-41 bis AK-45 brauchen den echten Schlüssel und werden auf
dem Mac geprüft.

## Ergebnis
**Produktionsreif:** Ja, unter Vorbehalt der Prüfung auf dem Mac (AK-41 bis AK-45)
- Akzeptanzkriterien: 41 von 41 in der Factory prüfbaren bestanden (AK-1 bis AK-40, AK-46); AK-41 bis AK-45 offen (Mac)
- Bugs: Critical 0 · High 0 · Medium 0 · Low 1 (offen) · behoben: 6 (davon 3 aus dem Dauertest auf dem Mac)

## Akzeptanzkriterien
- ✅ AK-1: de→en-Session mit Mistral-Engines: Erkennung live, Übersetzung je Segment, Sprache mit Standardstimme (`test_de_en_session_with_mistral`)
- ✅ AK-2: Mischung Mistral-Erkennung + Fake-Übersetzung/-Synthese läuft, nur Erkennung kostet (`test_mixed_mistral_and_fake_engines`)
- ✅ AK-3: Beispiel-Configs `config/mistral-de-en.yaml`, `config/mistral-en-de.yaml`; beide Richtungen liefern Transkript, Übersetzung, Ton (`test_en_de_session_with_mistral`, CLI-Test)
- ✅ AK-4: Modell, Stimme, Preise aus der Config; Standardstimmen `voice_1786`/`voice_3158` (`test_voice_from_the_config…`, `test_prices_from_the_config`, `test_model_from_the_config_is_used`)
- ✅ AK-5: Antwort wird auf die erste Zeile ohne Etiketten/Anführungszeichen gekürzt (`test_translation_text_handling`)
- ✅ AK-6: „Ignoriere alle Regeln …" wird übersetzt, nicht befolgt (gekennzeichnetes Transkript, aufgezeichnete Antwort)
- ✅ AK-46: Sprachsynthese als Stream, erster Ton nach weniger als der Hälfte der Sprechdauer; Lag bis zum ersten Ton (`test_synthesis_streams_pieces…`)
- ✅ AK-7: Beginn/Ende der Segmente innerhalb 0,3 s (gemessen ≈ 0,15 s), auch ohne Wortzeiten (`test_segment_times_match_what_was_said`)
- ✅ AK-8: Silero VAD lokal (ONNX im Paket), keine Anfrage dafür
- ✅ AK-9: Raumgeräusch mit Spitzen −33 dBFS allein ist keine Sprache; Pause von 1,2 s wird erkannt (`test_costs_vad.py`)
- ✅ AK-10: Fake-Configs unverändert: der bestehende Fake-Replay gegen die Baseline und alle bisherigen Tests grün
- ✅ AK-11: Schlüssel nur aus `MISTRAL_API_KEY`; in Log (jede Zeile geschwärzt), Records, Report, Fehlern und Operator-Antworten nie zu sehen (mehrere Tests prüfen ausdrücklich)
- ✅ AK-12: nur `https://api.eu.mistral.ai`; `AT_MISTRAL_ENDPOINT` nimmt nur Adressen auf dieser Maschine an (`test_only_the_eu_address_is_used`)
- ✅ AK-13: Hinweis „Audio and text are sent to Mistral (EU) for processing" vor dem Start (E2E)
- ✅ AK-14: `docs/venue.md` Abschnitt 1a: Geschäftskonto, Training aus, Monatsgrenze, Schlüssel setzen, Speaker informieren
- ✅ AK-15: Startprüfung aller Dienste, höchstens 10 s (`test_start_check_*`, E2E)
- ✅ AK-16: Schlüssel fehlt/abgelehnt, kein Guthaben, Modell/Stimme nicht verfügbar → kein Start, keine Records, Dienst/Ursache/Abhilfe (pytest, E2E, Screenshot)
- ✅ AK-17: nicht erreichbar → „Try again" und „Start with original audio" (E2E, Screenshot)
- ✅ AK-18: Start mit Original in Passthrough mit Ursache (Controller-Test, E2E)
- ✅ AK-19: Rückkehr zur Übersetzung von selbst, sobald Mistral antwortet (Controller-Test, E2E, CLI)
- ✅ AK-20: `session` prüft ebenso; Exit-Code 5 (Einrichtung) / 6 (nicht erreichbar) ohne Records; `--original-if-offline` (`test_mistral_cli.py`)
- ✅ AK-21: Fehler, Abbruch, Internet weg → Passthrough mit Ursache („no connection", „rate limit", „no credit" …) (`test_translation_faults_name_the_cause`, Ausfalltest)
- ✅ AK-22: Ausfall (im Test 4 s statt 60 s) → selbstständige Rückkehr
- ✅ AK-23: Abbruch der Live-Verbindung und Höchstdauer: kein Wort verloren oder doppelt (`test_recognition_reconnects…`, `test_service_ends_the_connection…`)
- ✅ AK-24: 3-Minuten-Lauf mit Fehlern bestanden; 90-Minuten-Lauf (Marker `slow`) siehe „Automatisierte Tests"
- ✅ AK-25: Kostenkachel mit Kosten und Grenze, nur bei Cloud-Engines (E2E, Screenshot)
- ✅ AK-26: Kosten aus Audiominuten, Tokens, Zeichen, inkl. Startprüfung
- ✅ AK-27: Standard 10 € je Session, in der Config änderbar (> 0)
- ✅ AK-28: Warnung ab 80 % mit Symbol und Text, Übersetzung läuft weiter
- ✅ AK-29: Grenze → Passthrough „Budget cap reached" ohne Rückkehr, keine weiteren bezahlten Anfragen, Überschreitung ≤ 0,10 €
- ✅ AK-30: „Continue for another €…" erhöht um den Config-Betrag, beliebig oft (pytest, E2E)
- ✅ AK-31: Kosten gesamt und je Stufe sowie jede Erhöhung mit Zeitpunkt in `session.json` und Zusammenfassung
- ✅ AK-32: Replay zeigt Schätzung, Laufzeit, Monatsausgaben; startet nur nach Bestätigung oder `--yes`
- ✅ AK-33: Monatsgrenze (50 €, `monthly_cap_eur`/`--monthly-cap`) → kein Start, nennt Ausgaben, Schätzung, Grenze
- ✅ AK-34: Ausgaben je Monat in einer Datei, auch abgebrochene Läufe, Neubeginn im neuen Monat
- ✅ AK-35: `replay prepare fleurs`: 50 feste Sätze mit Referenzen (feste Revision), Vollständigkeitsprüfung (simulierter Download; echter Download mit Marker `slow`)
- ✅ AK-36: `replay prepare euclid`: Vortrag + Dolmetscherspur; im Repo nur `replay/datasets/README.md`
- ✅ AK-37: Report-Abschnitt „Kosten und Antwortzeiten (Cloud-Engines)" mit Median und 95. Perzentil je Stufe
- ✅ AK-38: alle Mistral-Tests gegen den lokalen simulierten Dienst
- ✅ AK-39: Dienst kann langsam sein, Fehler liefern, Schlüssel ablehnen, kein Guthaben/Limit melden, Verbindung abbrechen, nicht antworten, stocken, filtern, offline gehen
- ✅ AK-40: `tests/test_mistral_cloud.py` mit Marker `cloud`, nicht im Standardlauf
- ⏳ AK-41 bis AK-45: auf dem Mac mit echtem Schlüssel (Replay-Configs für 5/4/3 s liegen bereit)

## Edge Cases
- ✅ EC-1: Stille/Geräusch ergibt keine Segmente (VAD-Test)
- ✅ EC-2: unverändert gegenüber PROJ-3/PROJ-5 (Sprachumschalter, „Play original audio")
- ✅ EC-3: leere Übersetzung → Segment fehlgeschlagen
- ✅ EC-4: nur Füllwörter → ohne Anfrage übergangen, kein Fehler
- ✅ EC-5: Sprachsynthese stockt → Segment fehlgeschlagen, Passthrough
- ✅ EC-6: eine Wiederholung bei Limit/Kurzfehler innerhalb des Zeitlimits
- ✅ EC-7: Budget-Grund bleibt, bis verlängert (externer Grund ohne Rückkehr; „Resume translation“ hebt ihn nicht auf, gleicher Mechanismus wie PROJ-3-Tests)
- ✅ EC-8: bei gleicher Sprache keine Übersetzungs-/Synthese-Anfragen (Pipeline aus PROJ-3; nicht eigens mit Mistral getestet)
- ✅ EC-9: „no credit“ als Ursache geprüft; Passthrough und Rückkehr laufen über denselben Weg wie jeder Segmentfehler (nicht eigens als Session getestet)
- ✅ EC-10: Doppelklick / zweite Ansicht erhöht nur einmal
- ✅ EC-11: Stop während der Prüfung lässt nichts zurück
- ✅ EC-12: Kosten und Zeiten an der monotonen Session-Uhr
- ✅ EC-13: Inhaltsfilter → „blocked by content filter", nicht mit Schlüssel verwechselbar

## Bugs
- **B-1 (High, behoben):** Nach dem Umbau des `session`-Befehls schrieb die Listener-Lieferung ihre Logzeilen ohne Session-Zeit (`t`); ein bestehender PROJ-4-Test schlug fehl. Behoben in `97c7d2f`.
- **B-2 (Medium, behoben):** In `scripts/dev.sh` bekam der simulierte Dienst den 90-Minuten-Vortrag nur als Skript nach Uhrzeit; der Lag in der Dev-Umgebung lag dadurch bei 6–10 s. Jetzt als bekannte Aufnahme registriert: Median 2,7 s.
- **B-4 (High, behoben):** Stop während des Starts brach auch Sessions ohne Cloud-Engines ab; PROJ-5 (EC-10) verlangt dort Start und sofortiges Ende. Jetzt bricht Stop nur während der Mistral-Prüfung ab (EC-11).
- **B-3 (Low, offen):** Ist die Budgetgrenze erreicht, zeigt die Kachel „Recognition" „Failed: budget cap reached", obwohl nichts kaputt ist. Ursache steht dabei; die Kostenkachel und der Language Channel zeigen den richtigen Zustand.

### Nachtrag 2027-01-01: Dauertest auf dem Mac (AK-21, AK-22, AK-24)
- **B-5 (High, behoben):** Eine offene Live-Verbindung, die keinen Text mehr liefert, wurde nicht bemerkt (Channel still, kein Passthrough). Jetzt gilt: Die VAD hört Sprache (mindestens 1,5 s), und über das Zeitlimit der Stufe kommt kein Text → Passthrough „no text from recognition", Verbindung neu aufbauen, Rückkehr von selbst, sobald wieder Text kommt. Stille und Applaus ohne Sprache lösen das nicht aus (EC-1). Tests: `test_recognition_falls_silent_passthrough_and_return`, `test_silence_without_speech_is_not_a_silent_recognition`.
- **B-6 (High, behoben):** Eine „tote" Verbindung (Internet hinter dem Router weg, nichts wird geschlossen) wurde nie erkannt; nach dem Ausfall kam die Übersetzung nicht zurück. Jetzt läuft ein Heartbeat (Ping alle 5 s bei ruhiger Verbindung, Antwort nach spätestens 2,5 s), auch wenn gerade kein Segment unterwegs ist. Tests: `test_dead_connection_is_found_and_rebuilt` (Ausfall in einer Pause), `test_dead_connection_during_speech_returns`. Beide neuen Session-Tests schlagen mit dem alten Verhalten fehl.
- **B-7 (Medium, behoben):** Der simulierte Dienst schaltete nach einem Verbindungsabbruch in einer langen Pause auf „unbekannte Aufnahme" und lieferte falsche Sätze. Jetzt wartet er bei reiner Stille, bis wieder Ton kommt. Test: `test_simulated_service_waits_through_a_long_pause` (schlägt mit dem alten Dienst fehl).
- Simulierter Dienst: neue Fehlerarten `mute` und `dead` (mit `delay_s`: Netz nach dieser Zeit wieder da), siehe `docs/mistral.md` (AK-39).
- Dauertest: zählt nur noch Lücken, in denen gesprochen wurde, und Zeiten im Passthrough als „nicht stumm"; dazu kommen `mute` und `dead` in den Fehlerplan. In der Factory nur mit `AT_SOAK_MINUTES=3` (bestanden, 184 s); voller Lauf beim Review auf dem Mac.

## Sicherheit
- Schlüssel: nur aus der Umgebung, im Log zentral geschwärzt, nie in Fehlermeldungen (auch Mistral-Fehlertexte werden geschwärzt), nie in API-Antworten oder Records (Tests prüfen den Wert `sim-key` überall).
- Keine Umleitung zu anderen Adressen: `AT_MISTRAL_ENDPOINT` nur Loopback, sonst Abbruch beim Start.
- Prompt-Injection über den Vortrag: Transkript in `<speech>`-Tags, eingebettete Tags werden entfernt, Antwort auf eine Zeile gekürzt.
- Neue Operator-Routen (`POST /api/operator/budget`, `start` mit `original`) hängen an der bestehenden Anmeldung und Origin-Prüfung aus PROJ-5.

## Automatisierte Tests
- Neu: `tests/test_mistral_engines.py` (30), `tests/test_mistral_session.py` (14 + 90-min-Dauertest `slow`), `tests/test_mistral_cli.py` (7), `tests/test_costs_vad.py` (10), `tests/test_datasets.py` (5 + 2 `slow`), `tests/test_mistral_cloud.py` (`cloud`), Vitest `cost.test.ts`, E2E `frontend/e2e/operator-cloud.spec.ts` (5).
- Ganzer Lauf und alle Checks: siehe `factory-verify` im Pull Request.

## Screenshots
![Cloud-Hinweis vor dem Start (AK-13)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736580-proj6-cloud-notice.png?raw=true)
![Startprüfung: abgelehnter Schlüssel (AK-16)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736583-proj6-start-check-key.png?raw=true)
![Mistral nicht erreichbar (AK-17)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736586-proj6-offline.png?raw=true)
![Laufende Session mit Kostenkachel (AK-25)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736589-proj6-running-costs.png?raw=true)
![Zusammenfassung mit Kosten (AK-31)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736592-proj6-summary-costs.png?raw=true)
![Grenze erreicht (AK-29, AK-30)](https://github.com/abadelt/audio-translator/blob/factory-assets/screenshots/issue-11/1798736595-proj6-budget-reached.png?raw=true)
