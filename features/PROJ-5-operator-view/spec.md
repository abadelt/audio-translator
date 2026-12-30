# PROJ-5: Operator view

**Status:** Planned
**Erstellt:** 2026-12-30

## Abhängigkeiten
- PROJ-1 (Session pipeline with fake engines): Session, Session-Config, Records, Lag je Segment
- PROJ-3 (Passthrough on stage failure): Passthrough-Zustand und Ursache, Wiedergabe des Originals
- PROJ-4 (Listener page): Listener-Seite, QR-Seite, Startprüfungen, Auslieferung über LiveKit

## User Stories
- Als Operator möchte ich eine vorbereitete Session im Browser auswählen, starten und stoppen, damit ich während der Veranstaltung kein Terminal brauche.
- Als Operator möchte ich vor dem Start den Audio-Eingang wählen und am Pegel sehen, ob Ton ankommt, damit ich nicht mit dem falschen Mikrofon beginne.
- Als Operator möchte ich auf einen Blick sehen, ob jede Stufe arbeitet und wie groß der Lag ist, damit ich Probleme vor dem Publikum bemerke.
- Als Operator möchte ich mit einem Klick die Source Language umschalten, wenn der Speaker wechselt, damit Listener keinen Unsinn hören.
- Als Operator möchte ich von Hand auf das Original umschalten, wenn die Übersetzung zwar läuft, aber Unsinn ergibt, damit nicht jeder Listener das selbst bemerken und lösen muss.
- Als Operator möchte ich, dass niemand aus dem Publikum die Session steuern kann.
- Als Listener möchte ich auch vor dem Beginn und nach einer Pause die richtige Seite sehen, damit ich den QR-Code nur einmal scannen muss.

## Außerhalb des Umfangs
- Session-Configs im Browser anlegen oder bearbeiten (außer der Wahl des Audio-Eingangs).
- Frühere Sessions und Transkripte ansehen, herunterladen oder löschen: PROJ-19.
- Übersetzung in beide Richtungen und mehrere Language Channels: PROJ-7. Solange die Source Language gleich der Target Language ist, wird nichts erkannt, übersetzt oder transkribiert.
- Automatische Erkennung der Source Language: PROJ-12.
- Das Original als eigene Wahl für einzelne Listener („Original" in der Kanalliste): PROJ-7.
- Kosten und Budgetgrenze: PROJ-6. Termbase laden: PROJ-9. Ausgabe auf Soundkarten-Kanäle wählen: PROJ-8.
- HTTPS: PROJ-18.
- Benutzerkonten, Rollen, Passwort im Browser ändern.
- Mehrere gleichzeitige Sessions auf einer Maschine.
- Benachrichtigungen per Ton, E-Mail oder Handy; automatischer Neustart einer abgebrochenen Session.
- Bedienung auf dem Handy: Die Ansicht ist für einen Laptop ausgelegt.

## Akzeptanzkriterien

### Dauerhaft laufende Web-App
- [ ] AK-1: Angenommen die Web-App wurde gestartet, wenn keine Session läuft, dann sind Listener-Seite, QR-Seite und Operator-Ansicht erreichbar, und die App läuft nach dem Ende einer Session weiter.
- [ ] AK-2: Angenommen die Web-App läuft, wenn der Operator nacheinander zwei Sessions startet und stoppt, dann laufen beide ohne Neustart der App, und jede hat ihren eigenen Records-Ordner.
- [ ] AK-3: Angenommen eine über die Operator-Ansicht gestartete Session, wenn alle Browserfenster des Operators geschlossen werden, dann läuft sie weiter, und eine neu geöffnete Ansicht zeigt nach dem Login den aktuellen Zustand.
- [ ] AK-4: Angenommen eine laufende Session, wenn die Web-App mit Ctrl+C beendet wird, dann endet die Session geordnet wie beim Befehl `session`: Records sind vollständig, und Listener sehen „Die Session ist beendet".
- [ ] AK-5: Angenommen der bisherige Befehl `audio-translator session --config …`, wenn er benutzt wird, dann verhält er sich wie vor PROJ-5, auch ohne Operator-Passwort, und bietet keine Operator-Ansicht an.
- [ ] AK-6: Angenommen keine laufende Session, wenn die QR-Seite geöffnet wird, dann zeigt sie bereits die endgültige Adresse und, falls in den Einstellungen der App hinterlegt, das WLAN, sodass sie vor Beginn projiziert oder gedruckt werden kann.

### Zugang
- [ ] AK-7: Angenommen die Standardeinstellung, wenn die Operator-Ansicht oder eine ihrer Schnittstellen von einem anderen Gerät im Netz aufgerufen wird, dann antwortet die App mit 404, auch mit richtigem Passwort oder gültigem Login; Listener-Seite und QR-Seite bleiben erreichbar.
- [ ] AK-8: Angenommen der Zugriff aus dem Netz ist in den Einstellungen eingeschaltet, wenn ein anderes Gerät die Operator-Ansicht aufruft, dann erscheint der Login, und die App hat beim Start im Terminal vor der unverschlüsselten Übertragung gewarnt.
- [ ] AK-9: Angenommen kein Login, wenn irgendeine Operator-Seite oder -Schnittstelle aufgerufen wird, dann gibt sie weder Daten zur Session preis noch lässt sie sich steuern; im Browser erscheint die Login-Seite.
- [ ] AK-10: Angenommen das richtige Passwort, wenn der Operator es eingibt, dann öffnet sich die Ansicht, und der Login gilt 12 Stunden, auch nach einem Neustart der App; „Log out" beendet ihn sofort in diesem Browser.
- [ ] AK-11: Angenommen ein falsches Passwort, wenn es eingegeben wird, dann erscheint eine Meldung ohne Hinweis auf das richtige; nach 5 Fehlversuchen in Folge nimmt die App 30 s lang keinen Versuch an und zeigt die Wartezeit.
- [ ] AK-12: Angenommen `OPERATOR_PASSWORD` oder `SESSION_SECRET` fehlt oder hat noch den Beispielwert, wenn die App startet, dann laufen Listener- und QR-Seite, die Operator-Ansicht ist gesperrt, und Terminal sowie Operator-Seite (auf der Maschine selbst) nennen die fehlende Einstellung.
- [ ] AK-13: Angenommen ein eingeloggter Operator, wenn eine fremde Website im selben Browser versucht, die Session zu steuern, dann lehnt die App das ab.
- [ ] AK-14: Angenommen Logins und Fehlversuche, wenn Log, Records und Antworten der App geprüft werden, dann enthalten sie weder Passwort noch Schlüssel oder Login-Daten.

### Session vorbereiten
- [ ] AK-15: Angenommen Session-Configs im Config-Ordner (einstellbar, Standard `config/`), wenn keine Session läuft, dann zeigt die Ansicht sie als Liste mit Name, Source und Target Language und Audio-Eingang; YAML-Dateien ohne Abschnitt `session` erscheinen nicht.
- [ ] AK-16: Angenommen eine ungültige Config im Ordner, wenn die Liste angezeigt wird, dann steht sie dort mit Feld und Grund und lässt sich nicht starten; die übrigen Configs sind benutzbar.
- [ ] AK-17: Angenommen eine neue oder geänderte Datei im Ordner, wenn der Operator die Liste neu lädt oder die Session startet, dann gilt der aktuelle Stand der Datei, ohne Neustart der App.
- [ ] AK-18: Angenommen ein leerer oder fehlender Config-Ordner, wenn die Ansicht geöffnet wird, dann nennt sie den Pfad und verweist auf die Beispiele.
- [ ] AK-19: Angenommen eine gewählte Config, wenn der Operator den Audio-Eingang öffnet, dann sind der Eingang aus der Config (vorausgewählt) und alle angeschlossenen Aufnahmegeräte wählbar; die Wahl gilt für die nächste Session und ändert die Datei nicht.
- [ ] AK-20: Angenommen ein in der Config genanntes Gerät ist nicht angeschlossen, wenn die Config gewählt wird, dann ist es als „not connected" gekennzeichnet, und ein Start ist erst mit einem vorhandenen Eingang möglich.
- [ ] AK-21: Angenommen ein gewähltes Aufnahmegerät, wenn keine Session läuft, dann zeigt eine Pegelanzeige den Ton mit höchstens 0,5 s Verzögerung; der Ton wird dabei weder gespeichert noch an Engines oder Listener gegeben.
- [ ] AK-22: Angenommen die Pegelanzeige, wenn 5 s lang kein Ton über −60 dBFS ankommt, dann steht dort „No signal"; bei Übersteuerung steht dort für mindestens 2 s „Too loud". Beides verhindert den Start nicht.
- [ ] AK-23: Angenommen eine Datei als Eingang, wenn sie gewählt ist, dann zeigt die Ansicht vor dem Start den Dateinamen statt der Pegelanzeige.

### Starten und stoppen
- [ ] AK-24: Angenommen eine gültige Auswahl, wenn der Operator „Start session" klickt, dann laufen die Startprüfungen aus PROJ-4, und die Session läuft; die Ansicht zeigt Zustand, Name der Config, Sprachen und laufende Dauer.
- [ ] AK-25: Angenommen eine Startprüfung schlägt fehl (z. B. LiveKit nicht erreichbar, falsche Schlüssel, simulierte Uhr), wenn der Operator startet, dann erscheint innerhalb von 10 s die Meldung mit Ursache und Abhilfe, es entstehen keine Records, und ein neuer Versuch ist möglich.
- [ ] AK-26: Angenommen eine laufende Session, wenn der Operator „Stop session" klickt, dann fragt die Ansicht in der Seite selbst nach (kein Browser-Dialog); erst die Bestätigung beendet die Session geordnet, „Cancel" ändert nichts.
- [ ] AK-27: Angenommen zwei offene Operator-Ansichten, wenn in einer gestartet, gestoppt oder umgeschaltet wird, dann zeigt die andere das innerhalb von 2 s; gleichzeitiges Starten ergibt genau eine Session.
- [ ] AK-28: Angenommen eine Session ist zu Ende (gestoppt, Eingang zu Ende oder Fehler), wenn die Ansicht offen ist, dann zeigt sie eine Zusammenfassung: Art des Endes, bei Fehlern die Ursache, Dauer, Segmente gesamt / gesprochen / fehlgeschlagen / Passthrough, Dauer in Passthrough, Lag (Median und 95. Perzentil) und den Pfad der Records. Sie bleibt bis zum nächsten Start sichtbar.
- [ ] AK-29: Angenommen der Audio-Eingang fällt während der Session weg, wenn die Session dadurch endet, dann nennt die Ansicht das Gerät als Ursache, und der Operator kann mit demselben oder einem anderen Eingang neu starten, ohne die App neu zu starten.

### Source Language umschalten
- [ ] AK-30: Angenommen eine gewählte Config, wenn die Ansicht offen ist, dann zeigt sie oben einen großen Umschalter mit den beiden Sprachen der Config; die Source Language der Config ist aktiv, und umschalten geht vor und während der Session mit einem Klick ohne Rückfrage.
- [ ] AK-31: Angenommen eine laufende Session de→en, wenn der Operator auf Englisch umschaltet, dann werden Segmente aus der Zeit vor dem Klick noch zu Ende gesprochen, und danach hören Listener das Original live in normaler Lautstärke, ohne Hinweiston.
- [ ] AK-32: Angenommen das Original läuft wegen gleicher Sprache, wenn der Operator auf Deutsch zurückschaltet, dann endet das Original innerhalb von 1 s, und alles ab dem Klick Gesprochene wird wieder übersetzt; nichts wird doppelt übersetzt.
- [ ] AK-33: Angenommen das Original läuft wegen gleicher Sprache, wenn ein Listener zuhört oder neu dazukommt, dann zeigt seine Seite innerhalb von 2 s `Originalton` mit einer neutralen Zeile, dass der Speaker gerade diese Sprache spricht (nicht „Übersetzung unterbrochen" und nicht in Warnfarbe).
- [ ] AK-34: Angenommen das Original läuft wegen gleicher Sprache, wenn Operator-Ansicht und Records geprüft werden, dann zählt die Zeit nicht als Passthrough und nicht als Fehler, es entstehen keine Segmente, und die Records enthalten jeden Wechsel mit Zeitpunkt und Sprache.
- [ ] AK-35: Angenommen ein Channel in Passthrough, wenn der Operator auf die Target Language umschaltet, dann endet das Passthrough und das Original läuft in normaler Lautstärke; nach dem Zurückschalten beginnt der Channel mit Übersetzung und geht nur bei einem neuen Fehler wieder in Passthrough.

### Original von Hand einschalten
- [ ] AK-53: Angenommen eine laufende Session mit laufender Übersetzung, wenn der Operator „Play original audio" klickt, dann geht der Channel ohne Rückfrage in Passthrough: Das gerade gesprochene Segment wird beendet, wartende Segmente werden nicht mehr gesprochen, dann folgen Hinweiston und Original wie in PROJ-3. Die Schaltfläche heißt danach „Resume translation".
- [ ] AK-54: Angenommen der Operator hat das Original eingeschaltet, wenn die Engines weiter erfolgreich arbeiten, dann bleibt der Channel in Passthrough, bis der Operator „Resume translation" klickt; es gibt keine automatische Rückkehr.
- [ ] AK-55: Angenommen der Operator klickt „Resume translation", wenn danach die in PROJ-3 konfigurierte Anzahl von Segmenten nacheinander erfolgreich ist (nur Segmente, die nach dem Klick beginnen, zählen), dann kehrt der Channel wie in PROJ-3 AK-13 zur Übersetzung zurück; bis dahin läuft das Original, und die Ansicht zeigt, dass die Rückkehr läuft.
- [ ] AK-56: Angenommen von Hand eingeschaltetes Original, wenn Listener-Seite, Operator-Ansicht, Records und Log geprüft werden, dann zeigt die Listener-Seite `Originalton` mit der Zeile, dass die Übersetzung unterbrochen ist, und die anderen nennen einen Passthrough-Zeitraum mit dem Grund „Operator".

### Zustand und Lag
- [ ] AK-36: Angenommen eine laufende Session, wenn die Ansicht offen ist, dann zeigt sie Kacheln für Eingang (mit Pegel), VAD, Erkennung, Übersetzung, Sprachsynthese, Auslieferung an Listener und den Language Channel, jede mit Symbol und Text für ihren Zustand; Änderungen erscheinen innerhalb von 2 s ohne Neuladen.
- [ ] AK-37: Angenommen eine Stufe, wenn ihr Zustand bestimmt wird, dann gilt: `Failed`, wenn ihr letzter Aufruf fehlgeschlagen ist (auch durch Zeitüberschreitung); `Degraded`, wenn der letzte erfolgreich war, in den letzten 60 s aber einer fehlgeschlagen ist; sonst `OK`. Bei `Failed` und `Degraded` steht der letzte Grund auf der Kachel.
- [ ] AK-38: Angenommen der Channel ist in Passthrough, wenn die Ansicht offen ist, dann zeigt seine Kachel `Passthrough` mit auslösender Stufe, Grund und bisheriger Dauer; läuft das Original wegen gleicher Sprache, steht dort `Original audio` ohne Warnfarbe.
- [ ] AK-39: Angenommen gesprochene Segmente, wenn die Ansicht offen ist, dann zeigt die Kachel des Channels den Lag des letzten Segments, Median und 95. Perzentil der letzten 5 Minuten und eine Verlaufslinie über diese Zeit; die Werte stimmen mit `lag.csv` (Beginn zu Beginn) überein.
- [ ] AK-40: Angenommen der Lag des letzten Segments, wenn er angezeigt wird, dann ist er bis 3 s normal, über 3 s als Warnung und über 5 s als kritisch gekennzeichnet, nicht nur durch Farbe.
- [ ] AK-41: Angenommen eine Auslieferung an Listener, wenn die Ansicht offen ist, dann zeigt sie die Anzahl der gerade verbundenen Listener, höchstens 5 s alt, und keine weiteren Angaben zu ihnen; die Anzahl wird nicht in den Records gespeichert.
- [ ] AK-42: Angenommen LiveKit fällt während der Session aus, wenn die Ansicht offen ist, dann zeigt die Kachel der Auslieferung innerhalb von 5 s `Failed`; die Session läuft weiter, und nach der Rückkehr steht dort wieder `OK`.
- [ ] AK-43: Angenommen die Ansicht verliert die Verbindung zur App, wenn 5 s vergangen sind, dann zeigt sie das deutlich an, kennzeichnet die Werte als veraltet und sperrt die Schaltflächen; sie verbindet sich von selbst wieder und zeigt dann den aktuellen Zustand.

### Listener vor, zwischen und nach Sessions
- [ ] AK-44: Angenommen seit dem Start der App lief noch keine Session, wenn ein Listener die Seite öffnet, dann sieht er „Die Session hat noch nicht begonnen" / „The Session hasn't started yet".
- [ ] AK-45: Angenommen ein Listener sieht diese Meldung, wenn die Session startet, dann zeigt die Seite innerhalb von 5 s ohne Neuladen die Kanalliste.
- [ ] AK-46: Angenommen ein Listener hatte einen Channel gewählt und sieht „Die Session ist beendet", wenn eine neue Session mit diesem Channel startet, dann zeigt die Seite innerhalb von 5 s die Hörseite mit „Übersetzung hören"; Ton beginnt erst nach dem Antippen. Gibt es den Channel nicht mehr, erscheint die Kanalliste.
- [ ] AK-47: Angenommen ein Handy war gesperrt oder die Seite im Hintergrund, während die Session gewechselt hat, wenn der Listener die Seite wieder ansieht, dann zeigt sie innerhalb von 5 s den aktuellen Stand.

### Darstellung und Anleitung
- [ ] AK-48: Angenommen ein Bildschirm von 1280×720 Pixeln, wenn eine Session läuft, dann sind Sitzungszustand, Stopp-Schaltfläche, Sprachumschalter und alle Kacheln ohne Scrollen sichtbar.
- [ ] AK-49: Angenommen Login-Seite und Operator-Ansicht, wenn eine automatische Prüfung der Barrierefreiheit läuft, dann meldet sie keine Verstöße gegen WCAG 2.2 AA; alles ist mit der Tastatur bedienbar, und Zustandswechsel werden Screenreadern gemeldet.
- [ ] AK-50: Angenommen die Operator-Ansicht, wenn sie geladen wird, dann ist sie auf Englisch, folgt dem hellen oder dunklen Modus des Systems und lädt nichts aus dem Internet.
- [ ] AK-51: Angenommen die Anleitung `docs/venue.md`, wenn der Operator ihr folgt, dann kommt er über die Operator-Ansicht zu einer laufenden Session; sie nennt das Setzen des Passworts, den Zugriff aus dem Netz mit Risiko und der Empfehlung eines getrennten Netzes, und den Befehl `session` als Alternative.

### Manuell geprüft
- [ ] AK-52: Angenommen ein echtes Mikrofon oder Mischpult an der Maschine, wenn der Operator es wählt, dann bewegt sich die Pegelanzeige beim Sprechen, und die Session benutzt dieses Gerät.

## Edge Cases
- EC-1: Doppelklick auf „Start session" oder zwei Operatoren gleichzeitig: genau eine Session; der zweite Versuch zeigt den laufenden Zustand.
- EC-2: Schnelles Hin- und Herschalten der Source Language: Der letzte Klick gilt, der Channel bleibt nicht stumm hängen.
- EC-3: Der Login läuft während einer Session ab: Die Session läuft weiter, die Ansicht verlangt das Passwort und zeigt danach den aktuellen Stand.
- EC-4: Die Config-Datei wird während der Session geändert oder gelöscht: Die laufende Session bleibt unberührt.
- EC-5: Ein Aufnahmegerät wird vor dem Start aus- oder eingesteckt: Nach dem Neuladen der Geräteliste stimmt die Auswahl; die Pegelanzeige meldet das fehlende Gerät statt stehen zu bleiben.
- EC-6: Die Audio-Unterstützung ist nicht installiert oder das Betriebssystem verweigert den Zugriff aufs Mikrofon: Die Ansicht nennt Ursache und Abhilfe; Configs mit Datei als Eingang bleiben benutzbar.
- EC-7: Die Config liefert nicht an Listener aus: Die Session läuft, die Kachel zeigt `Off`, und Listener sehen weiter „Die Session hat noch nicht begonnen" bzw. „Die Session ist beendet".
- EC-8: Adresse, Port oder WLAN stehen auch in der Session-Config: In der Web-App gelten die Einstellungen der App, weil QR-Seite und Adresse schon vor der Session feststehen; die Ansicht weist auf Abweichungen hin.
- EC-9: Die App stürzt ab oder der Rechner startet neu: Nach dem Neustart läuft keine Session; die Ansicht startet nichts von selbst.
- EC-10: Der Operator stoppt, während noch gestartet wird: Der Start wird abgebrochen oder abgeschlossen und dann gestoppt; es bleibt keine halb gestartete Session zurück.
- EC-11: Lange Stille in einer laufenden Session (Pause): Die Kachel des Eingangs zeigt „No signal" als Hinweis, der Zustand der Stufen bleibt `OK`.
- EC-12: Noch kein Segment gesprochen: Lag und Verlauf zeigen „–" statt 0.
- EC-13: „Play original audio", während der Channel wegen eines Fehlers schon in Passthrough ist: kein zweiter Zeitraum und kein zweiter Hinweiston; ab dann keine automatische Rückkehr, die Records nennen beide Gründe (wie PROJ-3 EC-5).
- EC-14: Umschalten auf die Target Language, während das Original von Hand eingeschaltet ist: Das Original läuft wie in AK-31 in normaler Lautstärke; nach dem Zurückschalten gilt abweichend von AK-35 wieder das von Hand eingeschaltete Passthrough, bis der Operator „Resume translation" klickt.
- EC-15: „Resume translation" bei einem weiteren Auslöser von außen (PROJ-3 AK-20, später die Budgetgrenze aus PROJ-6): Der Klick hebt nur den Grund „Operator" auf; der Channel bleibt wegen des anderen Grundes in Passthrough, und die Ansicht nennt ihn.
- EC-16: Läuft das Original wegen gleicher Sprache oder keine Session, ist „Play original audio" nicht verfügbar.

## Technische Anforderungen (optional)
- Login mit einem Passwort aus `OPERATOR_PASSWORD` und signiertem Cookie (`SESSION_SECRET`), wie in `docs/stack.md`.
- Alle Akzeptanzkriterien außer AK-52 sind automatisiert testbar, ohne Audio-Hardware, mit Fake-Engines und simuliertem Audiogerät.
- Die Pegelanzeige und die Ansicht dürfen den Lag einer laufenden Session nicht messbar erhöhen.
- Aufbau, Farben und Komponenten nach `docs/design-system.md`.

## Offene Fragen
- [ ] Die Werte für „No signal" (−60 dBFS, 5 s), Fenster für `Degraded` (60 s) und Lag-Statistik (5 Minuten) sind Startwerte und werden bei der ersten Veranstaltung überprüft.

## Product Decisions
- Vorbereitete Configs auswählen, im Browser nur den Audio-Eingang ändern: Engines und Zeitlimits werden in Ruhe vorher festgelegt, der angeschlossene Eingang steht oft erst vor Ort fest (2026-12-30).
- Pegelanzeige vor dem Start: Ein falscher oder stummer Eingang fällt auf, bevor das Publikum etwas merkt (2026-12-30).
- Spricht der Speaker die Target Language, hören Listener das Original in normaler Lautstärke: So arbeitet auch ein Dolmetscher, und Listener hören keinen Unsinn. Es ist kein Fehler und zählt nicht als Passthrough. PROJ-7 erweitert das auf mehrere Channels (2026-12-30).
- Operator-Ansicht standardmäßig nur auf der Maschine selbst, aus dem Netz nur auf Wunsch: Ohne HTTPS könnten andere im WLAN Passwort oder Login mitlesen (2026-12-30).
- Passwort auch auf der Maschine selbst: Der Laptop kann unbeaufsichtigt sein (2026-12-30).
- Nach der Session nur eine Zusammenfassung; Ansehen und Löschen früherer Sessions wird PROJ-19: Das braucht während der Veranstaltung niemand, und PROJ-5 bleibt überschaubar (2026-12-30).
- Listener-Seiten folgen dem Wechsel von Sessions selbst, Ton beginnt erst nach Antippen: Automatischer Ton ist auf gesperrten Handys nicht zuverlässig und kann nach langer Pause überraschen (2026-12-30).
- Der Operator kann das Original von Hand einschalten: Das automatische Passthrough erkennt nur Fehler und Zeitüberschreitungen, keine unsinnige Übersetzung. Listener, die die Source Language nicht verstehen, können das selbst schlecht beurteilen, und ein Klick hilft allen. Zurück geht es nur von Hand, weil nur der Operator beurteilen kann, ob die Übersetzung wieder stimmt (2026-12-30).
- Stoppen braucht eine Bestätigung, Umschalten der Sprache und auf das Original nicht: Stoppen beendet die Session für alle, Umschalten muss schnell gehen und lässt sich sofort zurücknehmen (2026-12-30).
- Der Befehl `session` bleibt unverändert: für Tests, Entwicklung und als Ausweichweg (2026-12-30).
