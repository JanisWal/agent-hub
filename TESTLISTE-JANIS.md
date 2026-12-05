# Testliste für Janis (selbst durchzugehen, vor dem öffentlichen Start)

Stand 01.12.2026. Häkchen setzen, Fundstellen ans Ende schreiben. Dinge, die nur du in der echten Welt prüfen kannst; alles andere prüfen die Tests.

## Installation und Betrieb
- [ ] Installation über den Befehl in einer frischen VM: `curl -fsSL https://raw.githubusercontent.com/JanisWal/agent-hub/main/install.sh | sudo bash` (geht erst, wenn das Repo öffentlich ist)
- [ ] Installation aus dem ZIP: Code als ZIP laden, in einen Ordner legen, entpacken, `sudo bash install.sh`
- [ ] Einrichtungsassistent bis zum ersten Projekt
- [ ] Update über den Knopf (neue Version, danach Anmeldung und Projekte noch da)
- [ ] Backup anlegen, auf einer zweiten Instanz einspielen
- [ ] Nach einem Tag ohne Nutzung wird man abgemeldet; bei täglicher Nutzung nach einer Woche

## Neues Repo
- [ ] Export ausführen (`tools/export-public.sh … --repo <besitzer>/<name> --commit`, Anleitung KONZEPT-SCHLANK.md 10), pushen, Installation per Befehl in einer frischen VM
- [ ] Ein Update einer bestehenden Instanz aus dem neuen Repo (Knopf)

## Mails
- [ ] Einladung an eine Gmail-, eine Yahoo- und eine Outlook-Adresse: im Posteingang? In den Kopfzeilen `spf=pass dkim=pass dmarc=pass`? (Hinweise: MAILS.md Abschnitt 9)
- [ ] Resend: Verfolgen von Öffnungen und Klicks ist aus; Rückläufer und Beschwerden ansehen

## Projekte
- [ ] Projekt exportieren (ZIP), auf einer zweiten Instanz oder unter einem zweiten Konto wieder importieren: Chat-Archiv, Dateien, Markdown, Code kommen an
- [ ] Ein Memory-Datei so lang machen, dass `MEMORY.2.md` entsteht; der Manager findet die Zeile oben

## Geräte (ausgiebig, mehrere Arten)
- [ ] Raspberry Pi (Debian): hinzufügen, Einrichtung durchgehen, Updates prüfen, Shell, Dateien, Logs
- [ ] Ein Linux-Server oder eine VM (Debian oder Ubuntu)
- [ ] Ein Mac (macOS, „Entfernte Anmeldung“ einschalten)
- [ ] Ein Windows-PC (OpenSSH-Server)
- [ ] Ein Linux ohne apt (Fedora oder Alpine), falls eines da ist
- [ ] Die KI kann ein Gerät nur über freigegebene Aktionen ansprechen, nie mit Schlüssel oder Passwort
- [ ] Zu viele falsche Anmeldungen bei einem Gerät: „Zu viele Versuche“ erscheint

## Netze (VPN)
- [ ] **Tailscale für Geräte von Nutzern (Zweig `tailscale`, jetzt zusammengeführt):** am besten in einem **zweiten, kostenlosen Tailnet zum Ausprobieren**, nicht in deinem Haupt-Tailnet: die Regeln aus dem Dialog **ersetzen** die bisherigen Zugriffsregeln des Tailnets. Schritte: (1) Verwaltung, „Tailscale einrichten“ (nur Owner): die Regeln in Tailscale unter „Access controls“ einsetzen. (2) Auf dem Server Tailscale installieren und `sudo tailscale up --advertise-tags=tag:hub` ausführen; läuft es schon mit anderen Einstellungen (zum Beispiel Routen), diese im Befehl wieder mit angeben. (3) In Tailscale einen OAuth-Client anlegen: Schreibrechte für „Auth Keys“ und „Devices Core“, Tag `tag:hub-device`; ID und Secret im Dialog eintragen (mit deinem Passwort). (4) Im Projekt ein Gerät anlegen, im Gerätefenster „Über Tailscale verbinden“, den Befehl auf dem Gerät ausführen (Tailscale muss dort installiert sein), „Verbindung prüfen“: die Adresse `100.…` erscheint. (5) Hostschlüssel vertrauen, Shell und Dateien ausprobieren. (6) Gerät löschen: nach etwa einer Minute ist es im Tailscale-Verwaltungsbereich weg. (7) Kontrollen: ein anderer Nutzer sieht das Gerät nicht und kann es nicht ansprechen; das Gerät selbst kann keine Verbindung zum Server oder zu anderen Geräten aufbauen.
- [ ] Tailscale auf Janis' Pi (schon eingerichtet, Subnetz-Router für das Heimnetz): nicht anfassen, bevor entschieden ist, ob dieser Tailnet für den Hub-Zugang bleibt oder ein eigener dafür kommt (die Regeln würden die Heimnetz-Routen sperren)
- [ ] Zweiter, offener VPN (Variante ohne Lizenzkosten, vom Server gehostet): sobald gebaut, dasselbe Gerät darüber erreichen (PROJEKT.md 3z)

## Noch zu bauen, bevor es hier etwas zu testen gibt
- Geräte-Shell für die KI im Programmierer-Kontext **mit Ticket** (wie bei Kerberos): Der Agent bekommt nie Schlüssel oder Passwort, er bittet den Vermittler um ein kurzes Ticket für ein freigegebenes Gerät, und nur der Vermittler verbindet (PROJEKT.md 11a, Stufe 4).
- Zweiter VPN (Headscale, NetBird oder WireGuard; Entscheidung steht aus).
- Freigabe der Projekte per Link, später Zusammenarbeit (gleiche Instanz oder verschiedene Instanzen).

## Geräte (neu, 04.12.2026)
- [ ] Gerät anlegen: die Einrichtung beginnt sofort, ohne dass das Fenster flackert
- [ ] Zugang mit Passwort bei einem echten Gerät: Schlüssel wird eingerichtet, danach geht die Konsole ohne Passwort
- [ ] Schlüssel erzeugen und selbst eintragen; eigener Schlüssel einfügen
- [ ] Konsole mit `root` oder `sudo -i`: volle Rechte
- [ ] Eigenen Skin-Hinweis in der README lesen, sobald sie steht (Open Source, eigene Verantwortung)
- [ ] Hostschlüssel: im Heimnetz ohne Frage; bei einem Gerät im Internet erscheint der Fingerabdruck mit dem Befehl zum Vergleichen
- [ ] Geteiltes Fenster ab dem Schritt „Eigenen Benutzer anlegen“: Konsole rechts, Pfeil „Übernehmen“ fügt den Befehl ein, Enter drückst du selbst
- [ ] „Mit dem neuen Benutzer verbinden“ führt zurück in den Zugang
- [ ] Texte des Assistenten lesen (Deutsch und Englisch): verständlich, kurz, ohne Semikolons

## Konsole (neu, 04.12.2026)
- [ ] Konsole eines Raspberry Pi öffnen: dunkles Fenster, Hinweiszeile „Die Verbindung ist verschlüsselt …“ einmal oben
- [ ] Tab zeigt ein Menü, graue Vorschläge aus dem Verlauf (Pfeil rechts nimmt sie), Befehle werden beim Tippen eingefärbt, Strg+R sucht den Verlauf
- [ ] Ein sehr langer Befehl bricht dort um, wo die Shell es erwartet (Fenster größer und kleiner ziehen)
- [ ] Die Konsole eines Windows- und eines Mac-Geräts: Farben stimmen (Komfort für diese Systeme ist noch nicht gebaut)
- [ ] Tipps-Knopf (Tastatur-Symbol oben rechts in der Konsole): öffnet eine ganze Ansicht, nicht nur einen Hinweis
- [ ] Langen Befehl starten (`sleep 60; echo fertig`), Browser schließen, nach einer Minute wieder öffnen: die Ausgabe ist da, `exit` beendet die Sitzung
- [ ] Text in der Konsole markieren und Strg+C: kopiert (ohne Markierung bricht es den Befehl ab)

## KI am Gerät (erst nach dem Rollout von `ai-console`)
- [ ] Gerät mit eigenem Benutzer ohne Root und ohne Docker: Verbindung testen, „KI darf hier programmieren“ einschalten (Passwort)
- [ ] Auftrag aufs Board, der am Gerät etwas ändert: der Programmierer nutzt `hub-device`, Befehle stehen im Geräteprotokoll mit Herkunft KI
- [ ] Gerät mit Benutzer root: der Schalter ist gesperrt. Benutzer mit Docker oder sudo: deutlicherer Satz vor dem Ja
- [ ] Benutzer oder Schlüssel des Geräts ändern: der Schalter ist wieder aus
- [ ] „KIs pausieren“ während eines solchen Laufs: der Lauf steht

