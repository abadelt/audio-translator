# PROJ-4: Listener page

**Status:** Planned
**Erstellt:** 2026-12-30

## Abhängigkeiten
- PROJ-1 (Session pipeline with fake engines): Session, Session-Config, Ausgaben
- PROJ-3 (Passthrough on stage failure): Passthrough-Zustand des Language Channels

## User Stories
- Als Listener möchte ich einen QR-Code scannen und ohne Login und App die Übersetzung auf meinem Handy hören, damit ich dem Vortrag in meiner Sprache folgen kann.
- Als Listener möchte ich sehen, ob ich die Übersetzung oder das Original höre oder ob die Verbindung weg ist, damit ich weiß, woran ich bin.
- Als Listener möchte ich, dass der Ton nach einem kurzen Verbindungsabbruch von selbst weiterläuft, damit ich nicht ständig aufs Handy schauen muss.
- Als Operator möchte ich eine fertige Seite mit QR-Code projizieren oder ausdrucken, damit das Publikum ohne Erklärung hineinfindet.
- Als Operator möchte ich vor Beginn erfahren, wenn die Auslieferung nicht funktioniert, damit ich es nicht erst vom Publikum höre.
- Als Operator möchte ich auf der Veranstaltungsmaschine prüfen können, ob sie rund 200 Listener schafft.

## Außerhalb des Umfangs
- Session im Browser starten und stoppen, dauerhaft laufende Web-App, Anzeige „Session hat noch nicht begonnen", Anzahl der Listener: PROJ-5.
- HTTPS (z. B. mit Let's Encrypt) und Bildschirm wach halten (geht im Browser nur mit HTTPS): PROJ-18.
- Mehrere echte Language Channels und „Sprache wechseln" im Betrieb: PROJ-7. Die Kanalliste ist schon für mehrere Einträge ausgelegt.
- Untertitel: PROJ-11. Oberfläche in fr und nl: mit M2.
- Hinweis „Warten auf den Speaker" oder Hintergrundgeräusch in Sprechpausen.
- Nachholen von Übersetzungen, die während eines Verbindungsabbruchs verpasst wurden.
- Lautstärkeregler auf der Seite (dafür gibt es die Tasten am Handy).
- Zugangsschutz: Wer im Netz der Veranstaltung ist, darf zuhören.
- Einrichtung des WLANs am Veranstaltungsort (nur Hinweise in der Anleitung).

## Akzeptanzkriterien

### Start der Session mit Auslieferung
- [ ] AK-1: Angenommen eine Session-Config mit eingeschalteter Auslieferung an Listener, wenn `audio-translator session --config …` startet, dann ist die Listener-Seite für die Dauer der Session erreichbar und der Language Channel wird über LiveKit ausgeliefert.
- [ ] AK-2: Angenommen eine Session-Config ohne eingeschaltete Auslieferung (Standard, alle bisherigen Configs), wenn die Session läuft, dann verhält sie sich wie bisher und braucht weder LiveKit noch Netzwerk.
- [ ] AK-3: Angenommen eingeschaltete Auslieferung und ein nicht erreichbarer LiveKit-Server, wenn der Befehl startet, dann endet er innerhalb von 10 s mit einem Exit-Code ungleich 0 und einer Meldung, die Adresse und Abhilfe nennt; es entstehen keine Records.
- [ ] AK-4: Angenommen eingeschaltete Auslieferung und fehlende oder nicht zum LiveKit-Server passende Schlüssel, wenn der Befehl startet, dann endet er wie in AK-3 mit einer Meldung, die die Schlüssel als Ursache nennt, ohne deren Werte auszugeben.
- [ ] AK-5: Angenommen eingeschaltete Auslieferung und beschleunigter Modus (`--fast` oder simulierte Uhr), wenn der Befehl startet, dann bricht er vor dem Start mit der Meldung ab, dass die Auslieferung Echtzeit braucht.
- [ ] AK-6: Angenommen der Port der Seite ist schon belegt, wenn der Befehl startet, dann bricht er vor dem Start mit einer Meldung ab, die den Port nennt.
- [ ] AK-7: Angenommen keine Adresse in der Config, wenn der Befehl startet, dann ermittelt er die Netzwerkadresse der Maschine selbst (nicht `localhost`) und verwendet sie für Seite, QR-Code und Verbindung zu LiveKit. Gibt es mehrere mögliche Adressen, nennt er alle und die gewählte.
- [ ] AK-8: Angenommen eine Adresse in der Config, wenn der Befehl startet, dann wird genau diese verwendet.
- [ ] AK-9: Angenommen eingeschaltete Auslieferung, wenn die Session gestartet ist, dann stehen im Terminal die Adresse der Listener-Seite, die Adresse der QR-Seite und ein QR-Code der Listener-Seite.

### QR-Seite
- [ ] AK-10: Angenommen eine laufende Session, wenn der Operator die QR-Seite öffnet, dann zeigt sie einen großen QR-Code der Listener-Seite, die Adresse als Text und eine kurze Anleitung auf Deutsch und Englisch.
- [ ] AK-11: Angenommen WLAN-Name und Passwort in der Config, wenn die QR-Seite geöffnet wird, dann zeigt sie zusätzlich, als ersten Schritt gekennzeichnet, einen QR-Code zum Verbinden mit dem WLAN sowie Name und Passwort als Text.
- [ ] AK-12: Angenommen keine WLAN-Angaben in der Config, wenn die QR-Seite geöffnet wird, dann erscheint kein WLAN-Bereich.
- [ ] AK-13: Angenommen die QR-Seite, wenn sie auf 1920×1080 angezeigt oder auf eine A4-Seite gedruckt wird, dann passt sie ohne Scrollen auf eine Seite, und die QR-Codes sind dunkel auf hellem Grund.
- [ ] AK-14: Angenommen die QR-Codes der Seite, wenn sie maschinell gelesen werden, dann ergeben sie genau die Adresse der Listener-Seite bzw. die WLAN-Daten, auch bei Sonderzeichen im WLAN-Namen oder Passwort.

### Auswählen und Hören
- [ ] AK-15: Angenommen eine laufende Session, wenn ein Listener die Seite öffnet, dann sieht er ohne Login die Liste der Language Channels, jeweils mit Sprachname in der eigenen Sprache und Kürzel (z. B. „English", EN), auch wenn es nur einen gibt.
- [ ] AK-16: Angenommen die Kanalliste, wenn der Listener einen Channel antippt, dann erscheint die Hörseite mit Channel-Name, dem Hinweis, Kopfhörer zu benutzen, und einer großen Schaltfläche „Übersetzung hören"; es spielt noch kein Ton.
- [ ] AK-17: Angenommen die Hörseite, wenn der Listener „Übersetzung hören" antippt, dann hört er innerhalb von 3 s den Channel an der Live-Position, der Status ist `Live`, und die Schaltfläche heißt „Übersetzung stoppen".
- [ ] AK-18: Angenommen ein hörender Listener, wenn er „Übersetzung stoppen" antippt, dann ist innerhalb von 0,5 s kein Ton mehr zu hören; ein erneutes Starten setzt an der Live-Position ein, nichts wird nachgeholt.
- [ ] AK-19: Angenommen nur ein Language Channel, wenn die Hörseite offen ist, dann gibt es keine Schaltfläche „Sprache wechseln"; bei mehreren Channels (im Test simuliert) erscheint sie als zweite, weniger auffällige Schaltfläche und führt zur Kanalliste.
- [ ] AK-20: Angenommen ein Browser auf Deutsch oder Englisch, wenn die Seite geöffnet wird, dann ist die Oberfläche in dieser Sprache; bei jeder anderen Browsersprache auf Englisch.
- [ ] AK-21: Angenommen ein Bildschirm von 360×640 Pixeln, wenn der Listener die Seite benutzt, dann sind Channel-Name, Status und Hauptschaltfläche ohne Scrollen sichtbar und die Schaltflächen mindestens 56 px hoch.
- [ ] AK-22: Angenommen die Listener-Seite und die QR-Seite, wenn eine automatische Prüfung der Barrierefreiheit läuft, dann meldet sie keine Verstöße gegen WCAG 2.2 AA; Statuswechsel werden Screenreadern gemeldet, und jeder Status hat Symbol und Text.

### Status
- [ ] AK-23: Angenommen ein hörender Listener, wenn der Speaker pausiert, dann bleibt der Status `Live` und der Ton ist still.
- [ ] AK-24: Angenommen ein hörender Listener, wenn der Channel in Passthrough geht, dann wechselt der Status innerhalb von 2 s auf `Originalton` mit einer Zeile, dass die Übersetzung unterbrochen ist und das Original läuft; nach der Rückkehr innerhalb von 2 s wieder auf `Live`.
- [ ] AK-25: Angenommen ein Channel in Passthrough, wenn ein Listener neu dazukommt, dann zeigt die Seite von Anfang an `Originalton`.
- [ ] AK-26: Angenommen die Seite zeigt `Live` oder `Originalton`, wenn der Browser den Ton anhält (z. B. Anruf, andere App), dann läuft er danach von selbst weiter, oder die Seite zeigt wieder „Übersetzung hören"; sie zeigt nie `Live`, während die Wiedergabe angehalten ist.

### Verbindungsabbruch und Ende
- [ ] AK-27: Angenommen ein hörender Listener, wenn sein Handy die Verbindung verliert, dann zeigt die Seite spätestens nach 5 s `Verbindung verloren` und versucht es ohne Zutun weiter; ist das Netz wieder da, hört er innerhalb von 10 s ohne Antippen wieder die Live-Position.
- [ ] AK-28: Angenommen eine laufende Session, wenn der LiveKit-Server ausfällt, dann laufen Übersetzung, Records und andere Ausgaben ohne Unterbrechung weiter, und das Log hält Ausfall und Rückkehr je einmal fest.
- [ ] AK-29: Angenommen der LiveKit-Server ist nach einem Ausfall wieder da, wenn höchstens 15 s vergangen sind, dann wird der Channel wieder ausgeliefert, und verbundene Seiten spielen ohne Antippen an der Live-Position weiter.
- [ ] AK-30: Angenommen hörende Listener, wenn die Session endet (Ende des Eingangs oder Ctrl+C), dann zeigen ihre Seiten innerhalb von 5 s „Die Session ist beendet" statt `Verbindung verloren`. Beim Ende des Eingangs wird vorher der letzte Ton vollständig ausgeliefert.

### Verzögerung, Last und Datenschutz
- [ ] AK-31: Angenommen App, LiveKit und ein Test-Listener auf derselben Maschine, wenn eine Session läuft, dann liegen zwischen Ausgabe eines Tons durch die Session und Empfang beim Listener im Median höchstens 500 ms.
- [ ] AK-32: Angenommen eine laufende Session, wenn der dokumentierte Lasttest-Befehl gestartet wird, dann verbindet er simulierte Listener (Standard 200, 5 Minuten, beides einstellbar) und berichtet Anzahl verbunden, dauerhaft ausgefallen und Audioverlust in Prozent. Bestanden (Exit-Code 0) ist er nur, wenn alle verbunden sind, keiner dauerhaft ausfällt und der Verlust unter 1 % liegt.
- [ ] AK-33: Angenommen die Standard-Checks, wenn sie laufen, dann prüfen sie den Lasttest-Befehl nur mit wenigen Listenern und kurzer Dauer.
- [ ] AK-34: Angenommen ein Listener, wenn er verbunden ist, dann kann er nur zuhören: Er kann weder Ton noch Daten senden und sieht keine anderen Listener.
- [ ] AK-35: Angenommen Listener haben die Seite benutzt, wenn Log und Records geprüft werden, dann enthalten sie keine IP-Adressen, Gerätekennungen oder andere Listener-Daten; die Seite setzt keine Cookies und lädt nichts aus dem Internet.

### Betrieb bei einer Veranstaltung
- [ ] AK-36: Angenommen eine Maschine im Netz der Veranstaltung, wenn der Operator der Anleitung im Repository folgt, dann laufen LiveKit und App mit eigenen Schlüsseln und sind von Handys im selben Netz erreichbar. Die Anleitung nennt die nötigen Ports, den Lasttest und Hinweise zum WLAN (professionelle Access Points, Test vor Ort, nur Gast-WLAN auf der QR-Seite).
- [ ] AK-37: Angenommen die bekannten Entwicklungsschlüssel von LiveKit, wenn die Session für das Netzwerk (nicht nur `localhost`) ausliefern soll, dann bricht der Befehl vor dem Start mit einer Meldung ab.

### Manuell geprüft
- [ ] AK-38: Angenommen ein iPhone (Safari) und ein Android-Handy (Chrome) im selben WLAN, wenn der QR-Code gescannt und die Übersetzung gestartet wird, dann ist der Ton über Kopfhörer zu hören.
- [ ] AK-39: Angenommen dieselben Handys, wenn der Bildschirm 10 Minuten gesperrt ist, dann läuft der Ton ohne Unterbrechung weiter.

## Edge Cases
- EC-1: Ein Handy ist nicht im Netz der Veranstaltung: Die Adresse ist nicht erreichbar, das kann die Seite nicht abfangen. Darum steht das WLAN auf der QR-Seite als erster Schritt.
- EC-2: Die Seite wird geöffnet, bevor der Speaker spricht: Status `Live`, Stille.
- EC-3: Die Seite wird neu geladen: Der Listener landet wieder in der Kanalliste; ein Antippen zum Starten ist nötig, weil Browser Ton sonst nicht erlauben.
- EC-4: Der Listener stoppt während eines Verbindungsabbruchs: Es wird nicht weiter versucht, und nach der Rückkehr des Netzes startet kein Ton von selbst.
- EC-5: Die Session endet, während ein Handy keine Verbindung hat: Es zeigt weiter `Verbindung verloren`.
- EC-6: Der Browser unterstützt die nötige Audiotechnik nicht: verständliche Meldung statt einer Seite ohne Funktion.
- EC-7: Dieselbe Seite in mehreren Tabs oder auf mehreren Geräten: jeder zählt als eigener Listener.
- EC-8: Die Session bricht mit einem Fehler ab (z. B. Eingang verloren): Listener sehen „Die Session ist beendet"; Gründe stehen nur im Log.
- EC-9: Kein Netzwerk an der Maschine und keine Adresse in der Config: Der Befehl bricht vor dem Start mit einer Meldung ab, die die Einstellung nennt.

## Technische Anforderungen (optional)
- Auslieferung über einen selbst betriebenen LiveKit-Server, einfaches HTTP, ohne Internet nutzbar.
- Alle Akzeptanzkriterien außer AK-36, AK-38 und AK-39 sowie dem vollen Lasttest aus AK-32 sind automatisiert testbar, ohne Audio-Hardware, mit Fake-Engines.
- Statustexte: `Live`, `Originalton` / `Original audio`, `Verbinde …` / `Connecting…`, `Verbindung verloren` / `Connection lost`. Farben und Aufbau nach `docs/design-system.md`.

## Offene Fragen
- [ ] Läuft der Ton bei gesperrtem Bildschirm ohne HTTPS auf iPhone und Android zuverlässig weiter (AK-39)? Falls nicht, wird PROJ-18 vorgezogen.
- [ ] Kann die Software Factory in ihren Checks einen echten LiveKit-Server starten? Falls nicht, müssen die Kriterien mit echter Audio-Auslieferung lokal geprüft und im QA-Bericht so ausgewiesen werden.
- [ ] Die Werte für Verzögerung (500 ms), Wiederverbinden (10 s / 15 s) und Audioverlust (1 %) sind Startwerte.

## Product Decisions
- Der Befehl `session` liefert die Seite mit aus, solange die Session läuft: PROJ-4 bleibt klein und ist ohne Operator-Ansicht nutzbar; die dauerhaft laufende Web-App kommt mit PROJ-5 (2026-12-30).
- Einfaches HTTP: Reines Hören braucht im Browser kein HTTPS, und es braucht keine Domain und kein Zertifikat. HTTPS folgt als PROJ-18; selbst signierte Zertifikate scheiden wegen der Warnseite aus (2026-12-30).
- LiveKit-Fehler beim Start brechen ab, im Betrieb nicht: Der Operator soll Probleme beim Aufbau bemerken, und eine laufende Veranstaltung soll nicht an der Auslieferung scheitern (2026-12-30).
- Nach einem Abbruch geht es live weiter, Verpasstes wird nicht nachgeholt: Sonst würden Listener dauerhaft hinterherhinken (2026-12-30).
- Sprechpausen sind still und haben keinen eigenen Hinweis: Das Publikum sitzt normalerweise im selben Raum und sieht, dass der Speaker pausiert (2026-12-30).
- QR-Seite zum Projizieren oder Drucken, WLAN-Code nur auf Wunsch: Ohne WLAN nützt der Link nichts; das Passwort ist für alle im Raum sichtbar, darum nur für Gast-WLANs (2026-12-30).
- „Übersetzung stoppen" ist die Hauptschaltfläche, „Sprache wechseln" erscheint nur bei mehreren Channels: Stoppen braucht jeder, etwa wenn der Kopfhörer herausrutscht (2026-12-30).
- Die Kanalliste erscheint auch bei nur einem Channel: Listener sehen, welche Sprache sie hören werden, und der Ablauf ändert sich mit PROJ-7 nicht (2026-12-30).
- Lasttest mit 200 Listenern nur von Hand auf der Veranstaltungsmaschine: Nur dort ist das Ergebnis aussagekräftig, und die Checks bleiben schnell (2026-12-30).
