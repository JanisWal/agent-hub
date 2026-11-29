# Agent-Hub – Übergabe an einen neuen Chat

Stand: 29.11.2026 (Backup neu: zwei Arten, Speicherort, neues Fenster; davor HTTPS im gate, Assistent überarbeitet); davor 28.11.2026 (gate und Update-Knopf); davor 22.11.2026 abends (die Kette der Agenten neu gebaut); davor 21.11.2026 (ChatGPT, API-Schlüssel neben dem Abo, weitere KIs; davor 20.11.2026: Durchsicht des ganzen Systems und Umbau der KI-Pakete) · Zweck: Einstieg in einen neuen Chat. Quelle der Wahrheit: `PROJEKT.md` („Auf einen Blick“, Fahrplan in 11a), `PROTOKOLL.md` (alle Änderungen, neueste zuerst), `KONZEPT-AGENTEN.md` (9.2a Werkzeuge je KI, 9.3a Pakete je Rolle), `DESIGN.md`, `CLAUDE.md`. Die vorige Übergabe (bis 19.11.2026) liegt in `archiv/CHAT-ZUSAMMENFASSUNG-2026-11-19.md`.

## 29.11.2026: Backup neu (`restore-copy`, `update-text`, `backup-kinds`)

- `restore-copy` (Schalter „Umzug | Kopie“) war kurz live und ist durch `backup-kinds` ersetzt; `update-text`: sachliche Update-Texte (Janis: Texte professionell, nicht umgangssprachlich; gemerkt).
- **Endgültig (Janis: keine Übergangslösung, keine Rücksicht auf bestehende Backups):** zwei Arten, **Daten + Einstellungen** (`agent-hub-backup-…`, regelmäßig immer diese) und **Nur Daten** (`agent-hub-data-…`), gleicher Schlüssel. Einspielen erkennt die Art selbst: Nur Daten lässt Adresse, Tunnel, Mail und die Einstellungen der Verwaltung des Servers; im Assistenten geht die Einrichtung danach weiter. Format 2, ältere Dateien werden abgelehnt.
- **Neues Fenster „Backup“:** eine Spalte; Regelmäßiges Backup als Kapsel Stunde | Minute | Wochentage, Zusätzlicher Speicherort, Jetzt sichern mit Inhalt; Liste mit „Herunterladen“, „Wiederherstellen“, „Datei einspielen“; Schlüssel eingeklappt unten; Einspielen als zweite Ansicht. Einheitlich: Kapseln für Auswahl, Glasknöpfe für Aktionen, keine Links, kein Häkchen. Gemeinsame Bausteine neu: `.capsule` (app.css), `ui.fold` (auch für die Anleitungen des Assistenten).
- **Zusätzlicher Speicherort:** ein Laufwerk, das der Server selbst unter /mnt oder /media eingehängt hat; der Hub hängt nichts ein, dafür die Anleitung „Laufwerk anschließen“ (allgemein Linux, Befehle zum Kopieren). Jedes Backup wird nach `<Laufwerk>/agent-hub-backups/` kopiert, ein abgezogenes Laufwerk wird nie beschrieben.
- Geprüft: Runner- und Web-Tests, Vorschau im Browser (Desktop und Handy). Offen: ein echtes Laufwerk an Janis' Server; das alte Stick-Backup des Live-Pi (`deploy/backup.sh`, Timer) geht, sobald ein neues Backup einmal echt eingespielt wurde (den Timer abschalten braucht `sudo`).

## 28./29.11.2026: Eigene öffentliche IP und Assistent (`probe-reason`, `origin-cert`, `setup-polish`)

- **Gebaut:** HTTPS im gate mit Cloudflares Origin-Zertifikat für Server mit eigener IP (Janis' VM unter `hub2.janis-home.de`); Adressprüfung nennt den Grund; Assistent breit mit Anleitung rechts, Glas-Karten, Feder-Anleitungen, Feldfehler mit Text, Zertifikat bleibt stehen.
- **Ursache des „antwortet nicht“ am 28.11.2026:** Cloudflare blockte die Prüfung des Hubs (User-Agent `Python-urllib`, 403); behoben im Code, in Cloudflare war nichts falsch.
- **Cloudflare für `hub2` (so richtig):** A-Eintrag mit oranger Wolke, Origin-Zertifikat, Configuration Rule nur für `hub2` (Custom filter expression, Hostname equals) mit SSL „Full (strict)“, Origin Rule nur bei anderem Port als 443. Keine Regel mit „All incoming requests“.
- **Janis' nächster Schritt:** VM mit `uninstall.sh` entfernen, frisch installieren, Assistenten erneut durchgehen; weitere Punkte zu Design und Ablauf sammeln.
- **Offen:** der ganze Weg über das echte Cloudflare mit dem neuen Stand (Janis' Test); Merkliste 3t (System-Einstellungen ordnen), 3v (Einrichtung nur aus privaten Netzen), 3w (Releases, Glocke, automatische Updates).

## 28.11.2026: gate, Wartungsseite und Update-Knopf (`gate`, `update-button`)

- **Gebaut:** Dienst `gate` (nginx) vor dem Hub mit Wartungsseite; „Neu starten“ und „Anhalten“ betreffen nur die Container dahinter. Zeile „Version“ in Verwaltung › System mit „Nach Updates suchen“ und „Aktualisieren“ (hubctl `update`, Rückfall auf die alte Version, Protokoll zum Kopieren).
- **Wichtig für jeden Chat:** Vorerst ist **jeder Commit auf `main` ein Update** für Janis' VM (Claude hat keinen Zugriff auf die VM). Nur Fertiges nach `main`. Später Releases, Glocke, Schalter für automatisch (PROJEKT.md Merkliste 3w).
- **Für Janis:** einmal auf der VM `git clone --depth 1 https://github.com/JanisWal/agent-hub.git /tmp/hub-neu` und `sudo bash /tmp/hub-neu/update.sh`; danach kommen neue Versionen per Knopf. Scheitert ein Update, das Protokoll unter der Zeile kopieren und Claude geben.
- **Offen:** ein echtes Update auf der VM ist noch nicht gelaufen.

## 27.11.2026, abends: Installationsskript, Einrichtungsassistent, neues Backup (`backup-zip`)

- **Gebaut:** `install.sh` (Einstieg) mit Schritten `deploy/steps/NN-*.sh`, `update.sh`; Assistent `/setup` (ohne Einrichtungscode: nur ohne Owner, nur im Heimnetz, 60 Minuten nach dem Start); Backup Format 1 `agent-hub-backup-….zip.age` (ZIP, age, Wiederherstellungsschlüssel), Aufträge `host_jobs` über `runner/hubctl.py`, Dialog „Backup“ in der Verwaltung (Schlüssel, Uhrzeit, Jetzt sichern, Liste, Herunterladen, Einspielen). Einzelheiten: PROJEKT.md Abschnitt 3 und 9, PROTOKOLL.md.
- **Für Janis zum Testen:** in der Verwaltung „Backup“ öffnen, Schlüssel erstellen und sichern, „Jetzt sichern“, herunterladen; auf einem zweiten Gerät ZIP des Repos entpacken, `sudo bash install.sh`, im Browser „Backup einspielen“.
- **Offen:** echte Installation auf frischer Hardware; Einspielen auf einem zweiten Server; das alte Stick-Backup erst entfernen, wenn das neue einmal echt eingespielt wurde; Anzeige „Hub“/„Gerät“ (Merkliste 3o); „Nach Updates suchen“ in der Oberfläche, VPN-Schritt, Wahl einer Festplatte für Backups (3s).

## In einem Satz

Selbst gehostetes Verwaltungstool auf einem Raspberry Pi 4B, live unter `https://hub.janis-home.de`: Projekte, Board für Software, je Projekt ein Manager-Chat, Agentenkette (Programmierer, Tests, Prüfer, Freigabe, Doku), Dateiablage, Geräte über einen Vermittler. Repo `JanisWal/agent-hub` (privat), `main` = Produktiv.

## Was am 20.11.2026 passiert ist

- **Durchsicht** von Doku und Code mit echten Zahlen aus der Datenbank: Programmierer im Schnitt 108 000 Eingabe-Tokens je Lauf, Tester 109 000, Prüfer 62 000; 6 von 19 Aufgaben eskaliert, keine wegen eines schwachen Modells (leerer Arbeitsordner, weil der Code in der Ablage lag; kein Node; Folgepunkte nach einer Eskalation).
- **Gebaut und live** (Einzelheiten in PROTOKOLL.md, oberster Eintrag): Zugangsdaten nur bei klarer Ablehnung löschen; nach Lesen im Web warten neue Board-Punkte auf das Ja; Gateway nur mit nötigen Pfaden; Tester und Prüfer ohne Internet; Diff für Tester, Prüfer und Freigabe; `hub-test.sh` führt der Hub selbst aus; Node im Agenten-Image; Eskalation hält die Folgepunkte an; **Pakete je Rolle** (`web/app/prompts.py`); **Werkzeuge je KI im Katalog**; Erinnerung per Abschnitt; englische Namen der Erinnerungsdateien; Ansichten `/files` zwischengespeichert; jeder Runner-Auftrag meldet sein Ende; Altlasten entfernt; CLAUDE.md nach Themen geordnet; Änderungsprotokoll in PROTOKOLL.md.
- **Entschieden von Janis:** Automatik aus dem Chat bleibt (ohne Bestätigung); Schlüssel werden bei Ablehnung gelöscht, nie wenn der Server sie nicht lesen kann; jede KI soll anbindbar sein, mit eigenem Werkzeug oder Ersatz vom Hub (Kacheln Claude, Mistral, ChatGPT, „Eigene KI“).
- **Bewusst nicht gemacht:** WAL-Modus für SQLite (das Backup als root ließe Dateien zurück, die der Web-Dienst nicht öffnen kann; stattdessen 15 s Wartezeit). PROJEKT.md weiter verdichten (nur mechanisch geteilt, kein Inhalt gelöscht).

## Was am 21.11.2026 dazukam (Auftrag von Janis, alles in einem Deploy)

- **ChatGPT über Codex** (`chatgpt`): Anmeldung mit dem ChatGPT-Konto per Gerätecode, ohne API; Tokens erneuert nur der Runner; Läufe mit Ticket-Hülle über Gateway 3133. **Modell-Listen** täglich von jeder KI selbst, je Nutzer (auch Claude: keine Modelle mehr fest im Code). **Werkzeug-Prüfung:** Ersatz vom Hub nur, wenn das Programm ein Werkzeug dreimal in Folge lesbar nicht nennt; Fehler im Lauf zählen nie (Schutz davor, dass ein Fehler von uns dauerhaft den Ersatz einschaltet).
- **API-Schlüssel neben dem Abo** (`api-option`): zweigeteilter Verknüpfen-Dialog bei Claude und ChatGPT (links Abo, rechts Schlüssel mit Modus „Wenn das Abo leer ist“ / „Immer statt Abo“ / „Aus“, Bereich, Tagesgrenze, Hinweis „Kann Zusatzkosten verursachen“ ohne Preis). Wechsel nur Abo → Schlüssel derselben KI, nie zurück, dann die nächste KI.
- **Weitere KIs** (`more-ais`): bis zu acht je Nutzer mit eigenem Namen, offene Kachel „Weitere KI“ bleibt stehen, Platzhalter Gemini und GitHub Copilot. KIs in fremden Netzen später über VPN: Plan in PROJEKT.md 4 („KIs in fremden Netzen“).
- **Verwalten, Kopieren, Adressen** (`ai-manage`, nachts nach Janis' Rückmeldung): „Verknüpft“ öffnet den Dialog mit beiden Hälften (Abo und Schlüssel einzeln trennbar, gespeicherter Schlüssel ausgegraut), „Trennen“ in der Zeile trennt beides; Werkzeuge erst beim Ausklappen; „Als Standard“ ohne Neuladen, die Schublade bleibt offen; lange Auswahllisten nicht mehr von der Nachbarkachel abgeschnitten; Codes, Schlüssel und Befehle mit einem Klick kopierbar, Bedientext nicht markierbar (Regel in CLAUDE.md); statt „KI im Heimnetz“ **freigegebene Adressen** (Owner gibt Host und Port im Netz des Servers frei, für alle Konten oder eines, so auch für einen Kollegen).
- Beim Testen gefunden und behoben: Gateway 3133 nahm auch ein bloßes Abo-Ticket an; jetzt gilt die Hülle nur für das Abo, das bloße Ticket nur für einen Schlüssel.
- **Noch nie echt gelaufen:** ChatGPT-Anmeldung und -Lauf (braucht Janis' Anmeldung), Go-Abo, Anthropic `/v1/models` mit dem Abo-Token, ein API-Schlüssel gegen Anthropic oder OpenAI, eine weitere KI gegen eine echte API.

**Erkenntnisse aus diesem Chat (für spätere Entscheidungen):**
- Abo und API liefern dieselben Modelle und dieselbe Qualität bei gleichem Tokenverbrauch. Unterschiede: Kosten nach Verbrauch, keine Wochengrenze, sauberere Nutzungsbedingungen für Automatisierung, Schlüssel ohne Ablauf, alle Modelle, Ausgabengrenze beim Anbieter.
- Das Chat-Format von OpenAI ist der gemeinsame Standard fast aller Anbieter (auch Gemini und Anthropic per Kompatibilitätsadresse, lokal Ollama, LM Studio, vLLM); Unterschiede bei Werkzeugaufrufen, Bildern, Denkstufe. Ein eigener Adapter lohnt nur bei einem Programm mit eigenen Werkzeugen und Abo-Anmeldung (Gemini CLI, GitHub Copilot CLI).
- Codex ist das Programm, die Modelle sind die GPT-Familie; das normale Chat-Backend von ChatGPT ist keine Schnittstelle für fremde Programme. Ob das Go-Abo Codex enthält, ist widersprüchlich dokumentiert; ohne Freigabe lehnt der Server ab (Meldung „Abo ohne Codex“). Sich als die Desktop-App auszugeben scheidet aus (vorgetäuschte Programmkennung). Codex verbindet sich standardmäßig per WebSocket; mit eigenem Anbieter-Eintrag (`supports_websockets = false`) nimmt es einfache Anfragen, nimmt die Ticket-Hülle an und erneuert nicht selbst (mit Schein-Server erprobt). `--with-access-token` braucht ein Agenten-JWT, für Privatkonten unbrauchbar.
- Eigene Werkzeuge der KIs sind fast immer besser und sparsamer (darauf trainiert, im zwischengespeicherten Teil des Pakets); der Ersatz des Hubs kostet je Schritt 1000 bis 2000 Tokens mehr, die Textform am meisten.
- Netz: Die KI eines Kollegen bei ihm zu Hause ist vom Server aus nicht erreichbar; öffentlich erreichbar (eigener Tunnel, https) braucht sie keine Freigabe. Im Netz des Servers gibt der Owner einzelne Adressen frei (Host und Port, für alle Konten oder eines), nie das ganze Netz.

## Umgesetzt am 21.11.2026, nachts (`robust-loop`, nach Janis' Taschenrechner-Test)

Fehlerarten an einer Stelle mit den echten Meldungen (der „5-hour limit“ wurde nicht erkannt); Läufe weichen wie der Chat auf Schlüssel und nächste KI aus; eine erschöpfte KI pausiert. Die Agentenkette erledigt alles zur Aufgabe Gehörende selbst, legt nur Fehler außerhalb und neue Funktionen an, Umgebungsprobleme werden Hinweise unter „Wartet auf dich“, Doppelte werden erkannt (Board und Fragen), Fragen beendeter Aufgaben verschwinden, saubere Aufgaben werden nach der Selbstständigkeit des Managers selbst zusammengeführt. Code-Download im Programmierer-Tab. Testbrowser `hub-browser` (am Pi erprobt). Alle Grenzen, die nur vom kleinen Pi kommen, sind Einstellungen in der Verwaltung. Auswahllisten schweben über allen Kacheln; „Verknüpft“ ohne Knopf-Optik. GitHub: `main` war aktuell; veraltete Branches aufgeräumt.

## Am 22.11.2026 (`polish-ui`)

Chat-Punkte starten sofort (Regel „im Web gelesen“ aufgehoben); keine Obergrenze je Antwort; keine Wackel-Schleife mehr (Regel und Test); Projekttitel klickbar; Trenner rasten ein; Statuskachel kompakt, selbst auffrischend, „neu schreiben“ ohne Limit und neben Läufen, alle 2 Minuten bei laufender Arbeit; KI je Rolle über Pillen; Notschalter „KIs pausieren“; Dateibetrachter ohne Fokus-Ring.

- **Live seit 22.11.2026** (`main` 012c69d, Backup `hub-2026-11-22-before-polish-ui.db`; Runner, Web, Egress und die drei Lauf-Images neu; Tabelle `run_stops` da).
- **Vor dem Deploy gefunden:** Eine Status-Runde konnte den Platz einer Frage im Manager-Chat nehmen (die Frage wartete eine Abfrage länger, die nächste bekam „busy“). Jetzt gehen Fragen vor. Sieben Tests passten nicht mehr zum neuen Stand und sind angepasst; die Fallen stehen in PROJEKT.md 9 („Fallen beim Testen“).
- **Offen:** Die neuen Teile auf der Live-Seite durchklicken (Einrasten der Trenner, drehender Status-Pfeil, KI-Pillen mit Seitenrad und Ziehen, „KIs pausieren“ und „KIs fortfahren“ an einem echten Lauf, Titel als Knopf); einen Status während eines echten Laufs alle 2 Minuten beobachten.

## Am 22.11.2026, abends: die Kette der Agenten neu gebaut (`chain`, live)

- **Befund vorher** (echte Datenbank, 24 Aufgaben): 7 von 10 Eskalationen waren Merge-Konflikte, die nie lösbar waren (der Branch holte `main` nie nach); mehrere Aufgaben eines Projekts liefen parallel; kleine Updates liefen vor den großen, auf denen sie aufbauen (Prüfer wandte sechsmal zu Recht ein); eine fehlende `RESULT:`-Zeile eskalierte; Läufe endeten nach 20 Minuten, Tickets nach einer Stunde.
- **Janis' Ablauf, so gebaut** (KONZEPT-AGENTEN.md 10): Manager fragt im Chat und legt Punkte aufs Board; das Board ist die Warteschlange, der Programmierer nimmt Punkte selbst (sie verlassen das Board); Programmierer → Tests → Tester → Prüfer, jeder Mangel zurück, danach die ganze Kette neu; ok des Prüfers → Merge → Doku, **keine Freigabe**. Rückfragen der Rollen erst zum Manager (entscheidet nach Selbstständigkeit oder fragt dich einfach und mit Vorschlag), Handarbeit nach „Für dich“, festgefahrene Aufgaben als Entscheidung (Weiter mit Hinweis, So übernehmen, Abbrechen). Mac bleibt vorgesehen (`needs`). Läufe ohne festes Zeitlimit (Stillstand 15 min, Höchstdauer 4 h), Pause friert ein, Runner-Neustart verliert nichts.
- **Live seit 22.11.2026** (`main` b433167, Backup `hub-2026-11-22-before-chain.db`; Web, Runner, Egress neu, Lauf-Images unverändert). Tests: 703 Web (vor den letzten Korrekturen; die betroffenen Module danach grün), 197 Runner, HTTP-Test mit zwei Konten, Probe der Migration an einer Kopie, Vorschau mit Beispieldaten im Browser angesehen.
- **Echter Lauf** im Projekt „Agenten-Test“ (Aufgabe 25, `--count` für primes.py): Programmierer (Claude) 41 s, Tests 23 grün, Tester und Prüfer (ChatGPT), Merge, Doku, fertig in knapp 2 Minuten.
- **Nach der Migration bei dir:** 11 alte Aufgaben warten als Entscheidung (Projekt 1: 5, 8, 9; Taschenrechner 10, 11, 15–19; Kassenbuch 23), Hinweis „Aufgabe von vor dem Umbau“. „Weiter“ holt `main` in den Branch und löst die alten Konflikte über den Programmierer; „Abbrechen“ legt den Punkt in den Papierkorb. 5 alte Umgebungshinweise stehen jetzt in „Für dich“.

**Danach (`roles-on`, live):** Tester, Prüfer und Manager immer an; „Gerade“ in einer Zeile; „Worauf achten“ als Markdown (Datei hineinziehen, Pfeil zum Herunterladen, nur für den Prüfer); Status-Pfeil dreht rund; Trenner rasten fein an jeder Zeile ein und nach einem Neuladen wieder an derselben Stelle. Janis' erste Eindrücke und alle Einzelheiten: KONZEPT-AGENTEN.md 10.9. **Verbrauchsbuch für Tokens** (Janis: „alles dokumentieren, dann so umsetzen, wie du es für richtig hältst“), **live** (`main` d4e395d): `ai_usage` mit einer Zeile je KI-Aufruf, auch beendete und abgebrochene Läufe (aus dem Stream), Zwischenspeicher getrennt, die bisherigen Zahlen übernommen (203 Läufe, 43 Chat-Antworten, Summen gleich); Anzeige je KI in der Schublade (beim Ausklappen) und je Rolle in den Tabs. Bekannte Lücke: ein beendeter Vibe-Lauf zählt 0. Einzelheiten KONZEPT-AGENTEN.md 10.10. Beim Deploy standen 6 Aufgaben als Entscheidung offen (Projekt 1: 5, 8, 9; Taschenrechner 15, 18; Kassenbuch 23).

**Danach (`self-reliant`):** Janis' Rückmeldung: beim Kassenbuch bestanden die Rollen auf einer CSV und einer Skizze, die es nicht gibt; beim Taschenrechner sollte er selbst im Browser prüfen. Ursache in den Regeln (`<env>` nannte „Dateien hochladen“, Tester und Prüfer sollten fehlende Dateien melden; der Prüfer ohne Werkzeuge machte aus „nicht visuell geprüft“ Einträge in „Für dich“; der Manager empfahl Prüfen von Hand). Jetzt: eigene Probe statt fehlender Datei, Sichtprüfung per Screenshot durch die Rollen, `<env>` nur für die echte Welt. Einzelheiten KONZEPT-AGENTEN.md 10.11.

**Danach (`chrome-fixes`):** Janis hat Claude in Chrome eingerichtet; ab jetzt wird jede Änderung an der Oberfläche dort mit seiner Anmeldung aus Nutzersicht angesehen. Erster Rundgang fand: Status nach dem Ende einer Aufgabe kam nie (Tagesgrenze von den Arbeitsrunden aufgebraucht), „Gerade“ zweizeilig bei 1470 px, Seite springt 12 px zwischen Reitern, Zahlen englisch formatiert, „Wartet auf …“ abgeschnitten. Alles behoben (PROTOKOLL.md). In „Für dich“ beim Taschenrechner standen 11 Einträge des Prüfers, alle von der Art, die `self-reliant` abstellt.

**Danach (`live-update`):** ein Weg für alles Aktualisieren in `core.js` (`swap` gebündelt und nur Geändertes, `act` faltet sofort weg, `live` als einziger Zeitgeber); Board, Rollen-Tabs, Status, „Für dich“, Prüfungen und Startseite umgestellt (PROTOKOLL.md).

**Danach:** LAN-Kabel am Server: Tunnel hing (zwei Wege ins Netz), Neustart des Tunnel-Containers half. Später Stillstand von 22:40 bis 22:58 durch blockierte Speicherkarte (PROJEKT.md 11, erster Punkt); Seite danach wieder normal.

## Was als Nächstes ansteht

0. **Die 11 alten Entscheidungen** durchgehen (siehe oben). Noch nie echt gelaufen: eine Rückfrage über den Manager, „Für dich“ mit `RESULT: blocked`, Pause an einem langen Lauf, Konfliktauflösung durch den Programmierer, ein Lauf über 15 Minuten.
1. **`polish-ui` live prüfen:** Trenner, Status-Pfeil, Pillen, Notschalter an einem echten Lauf, Titel (siehe oben).
1. **Echte Probe mit Janis:** ChatGPT anmelden (Gerätecode), eine Chat-Frage und ein Agentenlauf, Modell-Liste ansehen; optional ein API-Schlüssel und eine weitere KI (z. B. ein lokales Ollama, dessen Adresse unter „Freigegebene Adressen“ steht).
2. Das Aussehen in Hell und am Handy prüfen; ein echter Lauf mit dem Testbrowser.
3. **Taschenrechner (aufgeräumt am 21.11.2026, Backup `hub-2026-11-21-before-board-tidy.db`):** 38 Punkte im Papierkorb des Boards (Umgebung, überholt, doppelt), die eskalierte Umgebungs-Aufgabe abgebrochen, die Funde zum Feinschliff in Vorschlag Nr. 81 zusammengefasst. Bei Janis: sechs Freigaben (Aufgaben 10, 11, 15, 16, 18, 19; 19 überschneidet sich mit 15, 16 und 18), eine Eskalation (17, Tests), die Frage des Programmierers an Aufgabe 11, Vorschlag 76 (Prozent-Semantik) und 81.
3. Weitere KI: Modell aus `GET /models` als Auswahl statt Eintippen; Bilder; Werkzeuge je KI auf `/admin` umschaltbar.
4. **Diff in der Oberfläche** bei der Freigabe (Daten liegen schon in `agent_tasks.diff`).
5. Ein echter Lauf mit `hub-test.sh` in einem JavaScript-Projekt und ein echter Prüfer-Lauf ohne Werkzeuge.
6. Die 6 eskalierten Aufgaben in den Testprojekten aufräumen.
7. Ein neues Tab-Symbol (Vorschläge liegen bei Janis).
8. Später: Adapter für Gemini und GitHub Copilot; KIs und Geräte in fremden Netzen über Tailscale (PROJEKT.md 4).

## Wie Claude hier arbeitet

Deutsch antworten, kurz erklären, keine Verständnisfragen am Ende; erst Schnittstelle, dann Code; kleinste Lösung; ein Thema pro Commit, ein Branch pro Aufgabe; Routine ohne Rückfrage. Tests immer mit leerem `/data`; Diagnosebefehle geben nie Geheimnisse aus. Arbeitsplatz Mac: Klon vom Pi im Scratchpad, Tests mit `~/wtcl.sh <branch>` (Web) und `~/rtcl.sh <branch>` (Runner) auf dem Pi (eigene Worktrees `~/hub-test-cl`, `~/hub-test-clr`).
