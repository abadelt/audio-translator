# Design: PROJ-1 Session pipeline with fake engines

**Spec:** [spec.md](spec.md)

Entscheidungen aus der Prüfung (Issue #1): **1A** (Pausen-Segmente: endbasierter Lag ≤ Pausenlänge + 300 ms, sonst ≤ 300 ms) und **2A** (Lag-Werte exakt gleich zwischen zwei Läufen mit simulierter Uhr, zwischen Echtzeit-Läufen bzw. Echtzeit und beschleunigt ± 50 ms pro Segment).

## A) Komponenten

Keine Oberfläche. Eine Session läuft als Kommandozeilen-Befehl in einem Prozess:

```
audio-translator session --config <session.yaml> [--fast] [--records-dir <ordner>]
+-- Session-Config laden und prüfen (alles, bevor irgendetwas angelegt wird)
+-- Session
|   +-- Uhr (echte Uhr oder simulierte Uhr für den beschleunigten Modus)
|   +-- Eingang (Audiodatei in Echtzeit | lokales Audiogerät | simuliertes Audiogerät)
|   +-- Segmentierung
|   |   +-- Sprach-Erkennung von Pausen (VAD-Stufe: Fake aus Skript oder Energie-basiert)
|   |   +-- Spracherkennung (Erkennungs-Stufe: Fake liest Wörter aus dem Skript)
|   |   +-- Schnittregeln: Satzzeichen, Pause ≥ 400 ms, Zwangsschnitt nach 5 s, Mindestlänge 0,5 s
|   +-- Language Channel (einer pro Session, z. B. "en")
|   |   +-- Kanal-Engine "Kaskade": Übersetzung (Fake: Wortliste) → Sprachsynthese (Fake: Töne)
|   |   +-- Zeitlimit pro Stufe (Standard 4 s), Fehler → Segment wird übersprungen
|   |   +-- Wiedergabe in Speaker-Reihenfolge, ohne Überlappung
|   |       +-- Ausgabe: Audiodatei auf der Zeitachse des Eingangs
|   |       +-- optional: Lautsprecher (echt oder simuliert)
|   +-- Records (fortlaufend geschrieben)
+-- Ende: Datei zu Ende verarbeitet, Ctrl+C oder Fehler (Exit-Code)
```

Ablauf eines Segments: Eingang liefert 20-ms-Audiostücke → Erkennung meldet fertige Wörter (frühestens zu ihrem Ende im Skript) → Segmentierung schneidet → das Segment wird sofort und unabhängig von anderen übersetzt und vertont → die Wiedergabe spielt die Segmente streng in Speaker-Reihenfolge ab und trägt beim Start der Wiedergabe den Lag ein.

## B) Datenmodell

**Session-Config** (YAML-Datei, von Pydantic geprüft):
- Source und Target Language (`de` oder `en`, nicht gleich), Seed, Uhr (`realtime` oder `simulated`)
- Eingang: Typ (`file`, `device`, `simulated_device`) mit Pfad bzw. Gerätename
- Segmentierung: Pausenlänge (Standard 400 ms), Zwangsschnitt (5 s), Mindestlänge (0,5 s)
- Zeitlimit pro Stufe (Pflichtfeld, in den Beispiel-Configs 4 s)
- Engine pro Stufe (VAD, Erkennung, Übersetzung, Sprachsynthese): Name plus eigene Einstellungen, z. B. Skript, Wortliste, Zeichen pro Sekunde, simulierte Verzögerung, Jitter, Ausfälle, Hänger
- Ausgabe: Audiodatei (immer), Lautsprecher optional
- Record-Ordner (Standard `$AT_DATA_DIR` oder `./data/sessions`)

Dateipfade in der Config gelten relativ zum Ordner der Config-Datei.

**Skript für die Fake-Erkennung** (YAML): Liste von Wörtern mit Start, Ende und Text inklusive Satzzeichen, Zeiten aufsteigend und ohne Überlappung.

**Wortliste** (YAML): deutsches Wort → englisches Wort. Für en→de wird sie umgedreht. Groß-/Kleinschreibung spielt beim Nachschlagen keine Rolle, ausgegeben wird die Schreibweise aus der Wortliste.

**Records pro Session**, ein eigener Ordner `<record-ordner>/<datum-uhrzeit>-<nr>/`:
- `transcript.txt`: Kopfzeile, dann pro Segment Nummer, Zeitspanne beim Speaker, erkannter Text
- `translation.txt`: Kopfzeile, dann pro Segment Nummer, Zeitspanne, Übersetzung (bei Fehler ein Vermerk)
- `lag.csv`: Kopfzeile, dann pro Segment genau eine Zeile: Nummer, Start und Ende beim Speaker, Schnittgrund, Beginn der übersetzten Sprache, Lag start- und endbasiert, Status `ok`/`failed`, Stufe und Grund bei `failed`. Alle Zeiten in Sekunden auf der Zeitachse des Eingangs.
- `output-<sprache>.wav`: Audio-Ausgabe des Language Channels, 16 kHz mono
- `session.json`: Eckdaten der Session und wie sie endete
- `session.log`: strukturiertes Log (JSON) mit Session, Language Channel und Segment

Jede Zeile wird sofort geschrieben und auf die Platte gebracht. Nichts wird nachträglich geändert.

Beispieldaten im Repo unter `samples/`: synthetisches deutsches und englisches Beispiel-Audio (je ca. 30 s, selbst erzeugt, keine Lizenzfragen) mit Skript, Wortliste, dazu Beispiel-Configs unter `config/`.

## C) Technische Entscheidungen

- **Eine Uhr für alles, austauschbar:** Die Pipeline fragt die Zeit immer bei der asyncio-Ereignisschleife. Im beschleunigten Modus ersetzt eine Ereignisschleife mit simulierter Zeit die echte Uhr: Sie springt sofort zum nächsten fälligen Zeitpunkt, statt zu warten. Damit laufen dieselbe Pipeline, dieselben Zeitlimits und dieselben Verzögerungen ohne Änderung schneller als Echtzeit und mit exakt gleichen Lag-Werten bei gleichem Seed (AK-36/37).
- **Engine-Verträge zuerst:** Jede Stufe (VAD, Erkennung, Übersetzung, Sprachsynthese) und der Language Channel selbst haben eine feste Schnittstelle. Die Pipeline kennt nur diese Schnittstellen; welche Engine dahinter steckt, entscheidet die Config über ein Verzeichnis der Engines (eingebaute Namen oder ein Python-Importpfad). So kommen Cloud-, CPU- und GPU-Engines oder kombinierte Engines später ohne Umbau dazu (ADR 0001).
- **Kanal-Engine bekommt Audio und Text:** Ein Segment enthält den erkannten Text und den passenden Ausschnitt des Eingangs-Audios. Die Kaskade nutzt den Text, eine spätere Sprache→Sprache-Engine kann das Audio nutzen.
- **Gemeinsames Verhalten aller Fake-Engines:** Zusatzverzögerung, Jitter (mit Seed), Ausfall bei jedem n-ten Aufruf, Ausfall ab bzw. zwischen Sekunden, Hängen, außerdem gezielte Verzögerung/Ausfall/Hänger bei einzelnen Aufrufen. Für die Erkennung zählt jedes 20-ms-Audiostück als Aufruf; was während eines Ausfalls fertig wird, geht verloren (AK-34).
- **Pausen kommen von der VAD-Stufe:** Eine Pause gilt erst als Pause, wenn wirklich 400 ms keine Sprache war. Nur die Erkennung zu fragen, würde zu früh schneiden, wenn das nächste Wort schon läuft, aber noch nicht fertig erkannt ist.
- **Segmente parallel, Wiedergabe streng geordnet:** Jedes Segment wird sofort in einer eigenen Aufgabe übersetzt und vertont, damit ein langsames Segment die folgenden nicht aufhält. Die Wiedergabe wartet auf das jeweils nächste Segment in Speaker-Reihenfolge; ist es übersprungen, geht es ohne Warten weiter. Ein Rückstau wird nur gemessen (AK-21).
- **Wiedergabe in kleinen Stücken (50 ms) im Takt der Uhr:** So entsteht die Ausgabedatei auf der Zeitachse des Eingangs, ein Lautsprecher kann live mitspielen, und bei Ctrl+C wird ein gerade gesprochenes Segment an genau dieser Stelle abgeschnitten (EC-8).
- **Records als einfache Textdateien:** Wie in `docs/stack.md` vorgesehen, keine Datenbank. Der Lag-Record als CSV ist für PROJ-2 direkt auswertbar.
- **Audioformat:** WAV, intern 16 kHz mono 16 bit. Andere WAV-Varianten (Stereo, andere Abtastrate, 8/24/32 bit) werden beim Laden umgewandelt; andere Formate gelten als ungültige Config.
- **Audiogeräte über `sounddevice` (optional):** Das echte Gerät und der echte Lautsprecher brauchen PortAudio und sind nur lokal prüfbar (AK-6, AK-23). In Tests und in der Factory gibt es ein simuliertes Audiogerät (spielt eine Datei wie ein Gerät ab und kann gezielt „verschwinden", AK-35) und einen simulierten Lautsprecher.
- **Ende der Session:** Dateiende → letztes Segment abschließen, alle offenen Segmente fertig sprechen, Exit 0. Ctrl+C → Eingang stoppt sofort, laufende Wiedergabe wird abgeschnitten, noch nicht gesprochene Segmente werden als `failed` (Stufe `session`) eingetragen, Exit 0 in deutlich unter 2 s. Zweites Ctrl+C → sofortiger Abbruch, Dateien bleiben lesbar. Gerät verschwunden oder Schreibfehler → klare Meldung, Exit 3. Ungültige Config → Exit 2.

## D) Abhängigkeiten

- `pyyaml`: YAML-Configs, Skripte und Wortlisten lesen (bisher nur indirekt installiert, jetzt direkt)
- `types-PyYAML` (nur Entwicklung): Typen für mypy
- `sounddevice` als optionales Extra `audio`: echtes Audiogerät und Lautsprecher (nicht Teil der Standard-Installation, damit Tests ohne Audio-Hardware laufen)

## E) Backend nötig?

Nein im Sinne von Datenbank, Login oder API. Es ist reine Pipeline-Logik im Python-Paket, gestartet per Kommandozeile. Der bestehende Web-Server bleibt unverändert (`audio-translator` ohne Unterbefehl startet ihn weiterhin).

## Decision Log

- **Simulierte Uhr als eigene Ereignisschleife** | **Alternative:** eigene Uhr-Klasse, die jede Wartestelle kennt | **Abwägung:** Die Ereignisschleife deckt automatisch auch Zeitlimits und Verzögerungen ab und hält den Pipeline-Code frei von Test-Sonderwegen; dafür dürfen im beschleunigten Modus keine Hintergrund-Threads laufen (die Fakes brauchen keine). (2026-12-16)
- **Pausen über die VAD-Stufe statt aus Wortabständen** | **Alternative:** Schnitt, sobald 400 ms kein neues Wort kam | **Abwägung:** Ohne VAD würde mitten in langen Wörtern falsch geschnitten. (2026-12-16)
- **Lag-Record als CSV** | **Alternative:** JSON Lines | **Abwägung:** CSV hat eine Kopfzeile (EC-1 verlangt Kopfzeilen auch bei leeren Records) und lässt sich in jeder Tabellenkalkulation öffnen. (2026-12-16)
- **Bei Ctrl+C nicht gesprochene Segmente als `failed` eintragen** | **Alternative:** weglassen | **Abwägung:** „Pro Segment genau ein Eintrag" bleibt erfüllt und der Abbruch ist im Record sichtbar. (2026-12-16)
- **Zeitlimit als Pflichtfeld** | **Alternative:** stiller Standardwert 4 s | **Abwägung:** AK-3 verlangt, dass ein fehlendes Zeitlimit den Start verhindert; die Beispiel-Configs setzen 4 s. (2026-12-16)
- **Ein Wort, das vom Dateiende abgeschnitten wird, gehört noch zum letzten Segment** (mit Ende = Dateiende) | **Alternative:** verwerfen | **Abwägung:** EC-2 verlangt, den angefangenen Abschnitt abzuschließen; Wörter, die erst nach dem Dateiende beginnen, werden mit Warnung ignoriert (EC-3). (2026-12-16)

## Umsetzung

Gebaut wie geplant, im Python-Paket `src/audio_translator/`:
- `config.py` (Session-Config), `errors.py`, `clock.py` (echte und simulierte Uhr), `logs.py` (JSON-Logs)
- `audio.py` (WAV lesen/umwandeln/schreiben), `inputs.py` (Datei, simuliertes Gerät, Audiogerät), `outputs.py` (Ausgabedatei, Lautsprecher), `devices.py`
- `engines/`: Verträge (`base.py`), Fake-Verhalten (`behavior.py`), Fake-Engines und Energie-VAD (`fakes.py`), Kaskade (`cascade.py`), Verzeichnis (`registry.py`)
- `segmentation.py`, `records.py`, `session.py`, `cli.py` (`audio-translator session …`), `samples.py` (erzeugt die Beispieldaten)
- Beispieldaten in `samples/` (de und en, je ca. 45 s), Beispiel-Configs in `config/`, Beschreibung aller Felder in `config/README.md`

Abweichungen und Präzisierungen:
- **VAD-Vertrag liefert den Sprachanteil eines Audiostücks** (Beginn und Ende), nicht nur „Sprache ja/nein". Nur so ist die 400-ms-Grenze genau messbar; mit einem reinen Ja/Nein pro 20-ms-Stück wäre eine Pause von genau 400 ms nicht sicher von 390 ms zu unterscheiden.
- **Pausen- und Zeitfenster der Fakes** beziehen sich auf die Session-Zeit (= Zeitachse des Eingangs).
- **Zweites Ctrl+C** beendet sofort mit Exit-Code 0, Status `aborted` in `session.json`.
- **Beispieltexte** sind so gewählt, dass alle Schnittarten vorkommen (Satzzeichen, Pause, Zwangsschnitt, Zusammenlegen kurzer Stücke) und AK-27 in beiden Richtungen hält. Die englische Probe ist die Wort-für-Wort-Übersetzung der deutschen und wird etwas langsamer gesprochen, weil ihre deutsche Übersetzung mehr Zeichen hat.
- Echte Audiogeräte (AK-6, AK-23) laufen über das optionale Extra `audio` (`sounddevice`); in der Factory nicht prüfbar.
