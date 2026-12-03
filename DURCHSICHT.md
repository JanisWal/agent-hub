# Durchsicht vor 0.1.1000

Stand 30.11.2026, geprüft am Code von `main` 2e7e657. **Umgesetzt und live mit `main` 0ff1fab:** die Punkte 1 bis 7 sowie A und B nach Empfehlung (Janis: „Ja, alles umsetzen“). Die Beschreibungen unten zeigen den Stand davor. Nur im Projektordner, nicht im Repo (enthält Fehler, die noch offen sind). Belege: Wegwerf-Tests auf dem Pi mit leerem Datenordner und ohne echte KI; die Testdatei ist wieder gelöscht.

## Stand je Bereich

| Bereich | Stand |
|---|---|
| Ungenutzter Code und Texte (ganzes Programm) | erste Suche fertig und einzeln nachgeprüft; Datenbankspalten nur grob |
| Agentenkette (Aufgabe, Läufe, Fragen, „Für dich“, Zusammenführen) | durchgesehen, Funde behoben und live |
| KI-Verbindungen und Anmeldung | durchgesehen, K1 bis K4 behoben und live (`main` cbe51a0) |
| Chat, Erinnerung, KI-Pakete, Status | durchgesehen, Funde N1, N2 unten (KI-Pakete: nur die Mandantentrennung beim Zusammenbauen geprüft, die Anweisungstexte nicht neu bewertet) |
| Dateien (Ablage, Routen, Ansicht für Läufe, Ordner-Vorschlag) | durchgesehen, Fund N3 |
| Geräte, Vermittler, Tailscale | offen |
| Konten, Anmeldung, Rechte, Passwort-Link | durchgesehen, kein Fund; jede ändernde Route hat eine Prüfung |
| Anfragen von außen (Größe) | Fund N4 |
| Backup, Wiederherstellung, Update | teilweise gelesen (Sichern, Prüfen, Einspielen, Update); Fund N5. Einrichtungs-Assistent und Installationsschritte offen |
| Runner (übrige Teile, darin `jobnet` und `sandbox`) | offen |
| Oberfläche | offen |
| Doppeltes und gemeinsame Bausteine | zuletzt, nach den Bereichen |

## Eindeutig (Fehler oder Totes, Verhalten bleibt wie gedacht)

1. **Endlosschleife bei abgelehnter Anmeldung.** Der Hub erkennt mehr Ablehnungen als der Runner. Erkennt nur der Hub sie, gilt die KI weiter als verbunden, der Lauf wartet „auf eine KI“ und startet sofort wieder. Beleg: 20 von 20 Malen derselbe Lauf, Aufgabe ohne Halt (Beispieltext, 403 zur Anmeldung). Lösung in `agents._wait_for_an_ai`: nur warten, wenn gerade wirklich keine KI den Lauf nehmen kann, sonst der normale Weg (einmal neu, dann entscheidet der Nutzer).
2. **Endlosschleife mit API-Schlüssel ohne Guthaben.** Die KI ruht, der Lauf bleibt aber auf dem Schlüssel und wird trotzdem sofort genommen. Beleg: 20 von 20 Malen. Lösung an derselben Stelle: ein wartender Lauf geht zurück auf den Normalweg und wartet damit die Ruhezeit ab.
3. **Tagesgrenze des Schlüssels zählt falsch.** Sie rechnet aus `agent_runs` und `chat_messages`, wo der Verbrauch beim Wechsel mitwandert. Beleg: Das Abo verbraucht 51.000 Tokens, der Schlüssel noch keinen; gegen seine Grenze von 40.000 zählen 51.000, er ist gesperrt. Laut Code geht es auch andersherum (Verbrauch des Schlüssels fällt beim Wechsel der KI heraus). Lösung: aus dem Verbrauchsbuch zählen, eine Abfrage statt zwei.
4. **Doppelte Meldung, doppelter Verbrauch.** Geht die Antwort des Hubs verloren, meldet der Runner noch einmal. Beleg: ein Lauf, zwei Einträge im Verbrauchsbuch. Gehört vor Punkt 3. Lösung: dieselbe Meldung eines Laufs zählt einmal.
5. **Warten auf nichts.** Ist die Liste „Für dich“ voll (200, Erledigtes zählt mit), wartet eine Aufgabe auf null Einträge. Beleg: Halt `todo`, 0 offene Einträge. Laut Code gleich bei Fragen, wenn schon 10 offen sind. Lösung: Gibt es nichts zu erwarten, entscheidet der Nutzer.
6. **„Wo es steht“ geht verloren.** Der Hinweis für den nächsten Lauf wird beim Abholen gelöscht. Beleg: erster Versuch mit Hinweis, nach Neustart des Runners ohne. Laut Code gleich beim Wechsel der KI. Lösung: erst löschen, wenn ein Lauf ein Ergebnis geliefert hat.
7. **Ungenutztes.**
   - Nirgends benutzt: `codex.API_BASE`, `codex.NoCodex`, `hubctl._sha256`, `agents.PURPOSES`, `ai_link.STATUSES`, `claude_link.STATUSES`, `credentials.exhausted`, `memory.MEMORY_FILES`, `status.RUNNING`, `usage.EMPTY`, `files.TABLE`.
   - Nur von Tests benutzt: `tokens.lookup`, `agents.get_task`, `board.create_suggestion`, `claude_link.is_connected`, `files.append_chunk`, `memory.read_memory`, `todos.open_count`.
   - `prompts.ALLOWED`: nur ein Test liest es. Was eine Rolle darf, erzwingt der Code selbst (aus einem Arbeitslauf werden nur Fehler und neue Funktionen fürs Board, Fragen und `<env>` gelesen). Konstante weg, Satz in CLAUDE.md anpassen.
   - 18 Texte in beiden Sprachen: `dev_ai_password_info dev_connection dev_done_updates_install dev_keygen_info dev_lan_wait dev_login dev_pass_none dev_power_off dev_setup_info dev_wiz_use_password devices_edit devices_key devices_key_edit devices_key_new devices_key_remove files_folder_name manager_files_hint upd_log`.
   - Unsichtbares Zeichen (BOM) am Anfang von `web/app/__init__.py`.

## Deine Entscheidung

**A. Mac-Punkte halten das ganze Projekt an.** Der Manager soll Apple-Teile mit `needs="mac"` markieren, das Mac-Programm gibt es noch nicht. Beleg: Der Mac-Punkt wird zur Aufgabe, kein Lauf startet, ein später angelegter Fehler bleibt liegen, bis man abbricht.
Empfehlung: die Mac-Markierung ganz entfernen, bis das Mac-Programm gebaut wird. Apple-Code entsteht dann ohne Testlauf, der Tester meldet „nicht prüfbar“, du prüfst über „Für dich“. Andere Wahl: Mac-Punkte bleiben auf dem Board liegen und die übrigen laufen weiter.

**B. Konfliktbehandlung für einen Fall, den es nicht gibt.** `main` ändert nur das Zusammenführen einer Aufgabe, und je Projekt läuft nur eine Aufgabe (`take_next`). Ein Konflikt kann so nicht entstehen. Der Code dafür (Holen von `main`, Marker, eigener Text an den Programmierer, Rückweg nach gescheitertem Zusammenführen; geschätzt 80 Zeilen plus Tests) hat außerdem eine Lücke: Nach einem abgebrochenen Lauf prüft niemand die Marker erneut.
Empfehlung: entfernen. Zusammengeführt wird nur geradeaus; ginge das je nicht, entscheidet der Nutzer. Das hebt die Entscheidung vom 22.11.2026 auf („Vor jedem Lauf holt der Runner main in den Branch“), deshalb deine Wahl.

## Beim Ausrollen gefunden

- Meine Aussage zu B, ein Konflikt könne nicht entstehen, gilt nicht für alte Daten: Auf dem Pi hat Projekt 1 noch drei offene Aufgaben von vor dem 22.11.2026 (Nr. 5, 8, 9). Nr. 9 ist `main` voraus und lässt sich übernehmen. Danach ließen sich Nr. 5 und 8 nach einem „Weiter“ nicht mehr zusammenführen. Bei beiden ist nichts gespeichert: abbrechen und den Punkt aus dem Papierkorb zurückholen, dann beginnt er auf dem neuen Stand. Neue Installationen kennen den Fall nicht; kein Code dafür.

## So lassen

- Die Entscheidung nach einem gescheiterten Zusammenführen zeigt auch das Feld „Hinweis für den Programmierer“, das dort nichts bewirkt, und „So übernehmen“ tut dasselbe wie „Weiter“. Der Fall ist sehr selten.

- Fragt der Hub wegen der fehlenden Zeile `RESULT:` nach, geht „nichts geändert“ für diese Runde verloren. Spätestens nach 6 Rückgaben entscheidet ohnehin der Nutzer.
- Geht genau dieser Nachfrage-Lauf verloren, entscheidet der Nutzer sofort. Selten und ohne Schaden.

## Schon geplant, nicht Teil dieser Liste

- Einmalige Umwandlungen alter Daten in `db._prepare` (rund 170 Zeilen), Tabelle `power_requests`, Spalte `devices.lan_ok`: nach dem Update von Pi und VM.
- Altes Stick-Backup (3 Skripte): nach einer echten Wiederherstellung.
- Entwicklerdateien (`integration_*`, `preview_*`, `upload_engine/`, Skill-Ordner): beim Veröffentlichen.

---

# Bereich KI-Verbindungen und Anmeldung (30.11.2026, `main` 0ff1fab)

Gelesen: `ai_link`, `claude_link`, `aichoice`, `credentials`, `models`, `netaddresses`, `toolcheck`, ihre zwei Routen und im Runner Anmeldung, Schlüsselprüfung, Modell-Listen und Token-Ablage. Nicht nachgestellt: eine echte Anmeldung bei einem Anbieter.

## Eindeutig (alle vier behoben und live seit 01.12.2026; unten der Stand davor)

K1. **„Erneuern“ der Claude-Anmeldung kann die noch gültige löschen.** Wer in den letzten 30 Tagen auf „Erneuern“ geht, die Anmeldung startet und das Fenster schließt, schickt „Trennen“. Beleg: vorher `expiring` und nutzbar, danach nicht verbunden, und der Runner soll das gespeicherte Token löschen. Dazu gilt Claude schon während der Erneuerung (bis 10 Minuten) als nicht nutzbar, obwohl die alte Anmeldung laut Modulbeschreibung weiter gelten soll (belegt). Laut Code gilt dasselbe kurz beim Tausch eines API-Schlüssels. Lösung: Schließen bricht nur die neue Anmeldung ab; solange die alte gilt, zählt sie.

K2. **Bereich des API-Schlüssels wird bei der Wahl der KI nicht beachtet.** Beleg, jeweils ohne Abo: Schlüssel „nur Chat“, ein Agentenlauf startet trotzdem als `claude` über das nicht vorhandene Abo; Schlüssel „nur Agenten“, eine Chat-Frage ebenso. Der Auftrag scheitert dann an der fehlenden Anmeldung. Lösung: Abholen von Läufen und Chat fragen beide „darf diese KI einen Auftrag dieser Art nehmen“.

K3. **Zwei Ergebnisse meldet der Runner nur einmal** (laut Code): Ergebnis der Claude-Anmeldung und der Schlüsselprüfung. Startet der Hub in dem Moment neu, steht dort „nicht verbunden“, obwohl der Runner den Zugang gespeichert hat. Dazu fängt die ChatGPT-Anmeldung einen Fehler nicht ab (Server ohne Tresorschlüssel) und begänne dann bis zum Zeitlimit immer neu. Lösung: der vorhandene Baustein zum wiederholten Melden, und den Fehler mitfangen.

K4. **Kleines:** „Trennen“ für die offene Kachel „Weitere KI“ endet in einem Serverfehler (belegt; die Oberfläche schickt das nicht). In `KEY_STATES` und `CLAUDE_STATES` wird der dritte Wert nie gelesen. Ein Kommentar in `ai_link` beschreibt noch die alte Regel „Heimnetz nur für den Owner“ statt der Adressliste.

## Deine Entscheidung

C. **`claude_link` und `ai_link` zusammenlegen?** Beide führen den Zustand einer Verbindung, Claude mit eigener Tabelle und wegen deren Fremdschlüssel mit einer zweiten Tabelle zum Löschen (`claude_wipes`). Zusammen gäbe es eine Stelle für „verbunden, wird geprüft, abgelaufen, wird gelöscht“; K1 kommt aus genau diesem Unterschied. Dagegen: Die Claude-Anmeldung (Link, Code, ein Jahr gültig) bleibt eigen, die Ersparnis ist mäßig (geschätzt 80 bis 120 Zeilen), und es braucht eine Umwandlung laufender Anmeldungen. Ab 0.1.1000 müsste dieser Umwandlungscode für immer bleiben.
Empfehlung: nicht vor der Beta. K1 und K2 einzeln beheben.

## So lassen

- Wer innerhalb von etwa 2 Sekunden nach „Trennen“ neu verbindet und abbricht, kann einen alten Rest behalten. Das Fenster ist zu kurz, um es von Hand zu treffen.
- Wer nur einen API-Schlüssel hat (kein Abo), für den holt der Runner keine eigene Modell-Liste. Er sieht die mitgelieferte und die von anderen Konten des Servers.
- Der Runner wartet beim Start einer Claude-Anmeldung bis zu 30 Sekunden auf den Link und macht so lange nichts Neues. Anmeldungen sind selten.
- Beim API-Schlüssel werden die Einstellungen auch gespeichert, wenn der neue Schlüssel als falsch geformt abgelehnt wird. Es sind die, die der Nutzer gewählt hat.

---

# Durchsicht, während du nicht erreichbar warst (01.12.2026, `main` cbe51a0)

**Nichts davon ist live.** Alle Korrekturen liegen auf dem Zweig `review-fixes` (Stand b1514d2, 5 Commits, nur Web, keine Datenbankänderung). Belege: Wegwerf-Tests auf dem Pi mit leeren Testdaten, ohne echte KI.

**Geprüft:** 835 Web-Tests grün (Stand mit N1 bis N4); für N5 danach die 25 Tests des Moduls grün, derselbe neue Test scheitert auf dem Live-Stand. In der Vorschau im Browser: Dateistück 8 und 32 MB, Backup-Stück 8 MB und Memory-Text 1000 KB gehen durch, ein 6-MB-Formular wird mit 413 abgewiesen. Ein Stück über der Servergrenze meldet „unterbrochen“ (409), auf dem Live-Stand genauso; der Browser schickt keins. Nicht geprüft: Datei auf ein echtes Gerät laden, der Weg durch `gate` und Cloudflare.

**Ausrollen:** vorbereitet als `~/deploy-fixes.sh` auf dem Pi (prüft, dass nichts läuft, sichert die Datenbank, baut nur den Web-Dienst).

## Behoben auf `review-fixes`, wartet auf dein Ja

N5. **Mein Fehler von gestern: alte Backups ließen sich nicht mehr auf einer Neuinstallation einspielen.** Der Hub hält ein Backup für „neuer“, wenn es eine Spalte enthält, die er nicht kennt. Mit der Mac-Markierung habe ich zwei Spalten aus dem Schema genommen; Pi und VM behalten sie. Das hätte auch den geplanten Umzug des Pi gestoppt. Lösung: `db.RETIRED` nennt entfernte Spalten an einer Stelle. **Das brauchen auch die später geplanten Löschungen** (`lan_ok`, `power_requests`). Live betrifft es nur das Einspielen auf einer Neuinstallation; Pi und VM sichern und spielen auf sich selbst weiter normal ein.

N1. **Chat: bezahlter Schlüssel trotz freiem Abo (kann Geld kosten).** Wechselt eine Frage zur nächsten KI, wanderte die Markierung „über den API-Schlüssel“ mit. Beleg: Claude-Abo leer, Claude-Schlüssel leer, dann lief die Frage über den ChatGPT-Schlüssel, obwohl das ChatGPT-Abo frei war. Nur wer bei mehreren KIs Schlüssel hat. Lösung: Die nächste KI beginnt auf ihrem Normalweg.

N4. **Ohne Anmeldung ließ sich die Platte des Servers füllen.** Beleg: 48 MB als Anhang am Anmeldeformular, ohne Anmeldung: Der Hub las alles, schrieb 47 MB in eine temporäre Datei und lehnte erst dann ab; eine Grenze gab es nicht. Über Cloudflare sind es höchstens 100 MB je Anfrage (Grenze des freien Tarifs, nicht von mir geprüft), mehrere gleichzeitig gehen; bei einem Server mit eigener IP wie der VM gibt es auch diese Grenze nicht. Daten sind nicht in Gefahr, nur die Erreichbarkeit. Mein erster Verdacht (Arbeitsspeicher bei normalen Formularen) war falsch, dort bricht die Bibliothek selbst nach 2 MB ab. Lösung an einer Stelle (`web/app/bodylimit.py`): 4 MB je Anfrage; größer nur auf den fünf Wegen, die es brauchen, der Geräte-Upload (bis 200 MB) nur mit Anmeldung. Nach der Korrektur: Abbruch nach 4 MB. **Sicherheitsrelevant, deshalb besonders ansehen.** Nicht geprüft: echter großer Upload im Browser (Dateien, Backup einspielen, Datei auf ein Gerät); die Grenzen dieser Wege sind aus ihren eigenen Werten übernommen.

N2. **Sehr große Memory-Datei:** Ist `MEMORY.md` größer als 1 MB (nur durch Hochladen möglich), stürzte das Speichern jeder Chat-Antwort mit Änderung daran ab; die Frage blieb „läuft“, der Verbrauch wurde je Versuch erneut gezählt (belegt: 2 Versuche, 2 Einträge). Lösung: Die Änderung gilt als „passt nicht“, die Datei bleibt.

N3. **Upload in einen gerade gelöschten Ordner:** Die Datei meldete „fertig“, war weder in der Ablage noch im Papierkorb zu sehen und verschwand mit „Papierkorb leeren“ endgültig (belegt). Lösung: Sie landet oben, wie eine wiederhergestellte Datei. **Kleine Verhaltenswahl:** Alternative wäre, sie mit dem Ordner in den Papierkorb zu legen.

## Deine Entscheidung

D. **Eine Chat-Frage darf nur 2000 Zeichen lang sein.** Deine Regel für Fehlerlisten (alle Mängel auf einmal melden, nichts geht verloren) stößt daran bei langen Listen. Empfehlung: auf 8000 anheben. Kostet nur dann mehr, wenn wirklich so viel geschrieben wird.

E. **(Erledigt durch deine Klarstellung vom 01.12.: ein besseres Format darf alte Backups ausschließen; kein Umwandlungscode nötig. Auch das Gegenargument bei C entfällt.)** **Backups und Versionen.** `hubctl` lehnt heute jedes ältere Backup-Format ab (`old`). Ab 0.1.1000 soll jedes Backup in jede neuere Version passen (deine Entscheidung). Dafür muss beim Versions-Schritt eine Umwandlung an diese Stelle. Kein Handlungsbedarf jetzt, nur festgehalten.

## So lassen

- Zitiert der Manager in einer Antwort wörtlich die Schreibweise `<memory>…</memory>`, ersetzt das die Memory-Datei. Die alte Fassung bleibt als Version erhalten.
- Ein eigener Ordner mit dem Namen `INDEX.md` oder `LINKS.md` ganz oben würde die Dateiansicht der KI für dieses Projekt scheitern lassen. Sehr unwahrscheinlich.
- Während der Ersteinrichtung liest „Backup einspielen“ ein Stück erst ganz und prüft dann die Größe. Mit N4 ist auch das begrenzt.

## Noch nicht durchgesehen

Geräte, Vermittler und Tailscale (Zugriffsregeln des Vermittlers wurden am 30.11. geändert und geprüft, der Rest nicht), Einrichtungs-Assistent und Installationsschritte, übriger Runner (`egress`, `jobnet` und `sandbox` sind vom 30.11.), Oberfläche, Doppeltes und gemeinsame Bausteine.

---

# Verschlüsselung zwischen Browser und Server (01.12.2026, Janis' Auftrag)

Geprüft: Code von `gate`, Web-Dienst und Vermittler sowie die Live-Seite von außen (`curl`, `openssl`). Nachgestellt, wo es ging.

## Was stimmt (belegt)
- Zwischen Browser und Cloudflare: gültiges Zertifikat (Let's Encrypt über Cloudflare), TLS 1.2 und 1.3, HTTP/2; Cookie `Secure`, `HttpOnly`, `SameSite=Lax`; HSTS für ein Jahr, CSP, `nosniff`, `X-Frame-Options`, `no-store` auf Seiten.
- Von Cloudflare zum Pi: der Tunnel (`cloudflared`) verbindet **ausgehend** und verschlüsselt; keine offenen Ports am Router. Der Pi selbst hört im Heimnetz nur auf SSH (Port 22); der Hub-Port 8000 ist nur auf dem Pi selbst erreichbar (belegt mit einem Verbindungsversuch vom Mac).
- Innerhalb des Servers laufen `gate`, Web-Dienst, Runner und Vermittler unverschlüsselt über Docker-Netze auf **demselben Rechner**. Das ist vertretbar; wer root auf dem Server hat, hat ohnehin alles.
- Verschlüsselung im Browser für Geräte-Geheimnisse (Schlüssel, Passwörter) gibt es: WebCrypto (AES-256-GCM, der Schlüssel mit RSA-OAEP 3072 und SHA-256 an den Vermittler), dort sofort mit age versiegelt. Cloudflare und der Web-Dienst sehen davon nur Chiffretext. **Grenze:** Den öffentlichen Schlüssel und das Skript liefert derselbe Weg; wer ihn aktiv verändert (Cloudflare, ein gehackter Web-Dienst), könnte einen eigenen Schlüssel unterschieben. Der Schutz gilt gegen Mitlesen, Protokolle und eine Kopie der Datenbank, nicht gegen einen aktiven Mittelsmann.
- Die Shell zu Geräten (WebSocket) prüft Sitzung, Herkunft (`HUB_BASE_URL`) und Freigabe.
- Server mit eigener IP: Zugang über die HTTPS-Tür mit Cloudflare-Ursprungszertifikat (`Full (strict)`), nur von Cloudflare-Adressen; unverschlüsselter Zugang aus dem Internet wird abgelehnt, sobald die HTTPS-Tür bewiesen funktioniert (vom 30.11.).

## Lücken
**V1. `http://` wurde ausgeliefert (belegt).** `http://hub.janis-home.de/login` lieferte das Anmeldeformular (200) und nahm ein Passwort an (401 auf eine falsche Probe). Wer die Adresse mit `http://` aufruft, schickt das Passwort bis Cloudflare im Klartext; der Hub hielt jede Anfrage durch den Tunnel für HTTPS (`HUB_SECURE_COOKIE=1`). **Korrektur gebaut** (`web/app/deps.py` `arrived_plain`, Zweig `transport`): Anfragen, die Cloudflare als „http“ meldet, werden bei GET auf `https://` umgeleitet und sonst abgewiesen. Wirkt nur, wenn Cloudflare die Angabe (`X-Forwarded-Proto`, `CF-Visitor`) im Tunnel mitgibt; **das sehe ich erst nach dem Ausrollen**, das Ausrollen prüft es sofort und nimmt sich bei einer Umleitungsschleife selbst zurück.
**V2. Cloudflare akzeptiert noch TLS 1.0 und 1.1 (belegt mit `openssl`).** Das ist eine Einstellung deines Cloudflare-Kontos, die ich nicht ändern kann: *SSL/TLS → Edge-Zertifikate → Minimale TLS-Version: 1.2*. Dort auch **„Immer HTTPS verwenden“** einschalten (doppelt hält besser, auch für andere Wege als diesen Hub).

## Was sich nicht beheben lässt (und was man tun kann)
**Cloudflare entschlüsselt alles** (Passwörter, Chat, Dateien, pasted API-Schlüssel, der Code der Claude-Anmeldung). Das ist bei Tunnel und Proxy so gewollt und steht ehrlich im README-Entwurf. Es gibt keine fertige Bibliothek, die das ändert: Die Seite samt Skript kommt über denselben Weg, ein Mittelsmann könnte das Skript austauschen. Wirklich Ende-zu-Ende wird es nur **ohne Mittelsmann**:
- **Zugang nur über das VPN** (Tailscale oder Headscale, siehe `3z`): Der Hub ist nur im privaten Netz erreichbar, der Browser spricht über WireGuard direkt mit dem Pi; HTTPS-Zertifikat dafür liefert `tailscale serve`. Kein Cloudflare im Pfad, aber nur für Geräte im VPN.
- **Eigene öffentliche Adresse ohne Cloudflare** (grau statt orange, Zertifikat von Let's Encrypt am `gate`): wirklich Ende-zu-Ende, dafür offener Port und ohne den Schutz vor Angriffen, den Cloudflare gibt.
- **Weniger preisgeben:** API-Schlüssel und den Code der Claude-Anmeldung im Browser an den Runner verschlüsseln (derselbe Weg wie bei Geräte-Geheimnissen). Dann sehen weder der Web-Dienst noch mitlesende Stellen sie. Bleibt der Schutz nur gegen passives Mitlesen. Aufwand: mäßig, kein neues Konzept.
- Nicht verschlüsselt ruhen auf der SD-Karte: Datenbank (Chats, Boards) und Projektdateien. Gesichert sind Passwörter (scrypt), Tokens, Geräte-Geheimnisse und Backups.

**Deine Entscheidung F:** Soll ich den Weg „API-Schlüssel und Claude-Anmeldecode im Browser versiegeln“ bauen? Empfehlung: ja, vor der Beta für Freunde, weil deren Schlüssel sonst durch Cloudflare im Klartext laufen.

---

# Weitere Funde und Bereiche (01.12.2026, `main` ad099c5)

## Geräte und Vermittler (Zugriffsregeln gelesen, nachgestellt im Test)
**G1. Der Hub ließ sich als Werkzeug gegen fremde Server benutzen (aus dem Code, nicht von außen versucht).** Der Vermittler verband sich ohne jede Grenze zu öffentlichen Adressen: Wer angemeldet ist (auch ein Freund), konnte beliebig oft Hostschlüssel fremder Adressen lesen und beliebig oft SSH-Anmeldungen mit Passwörtern raten lassen; die Verbindung geht von der Adresse des Owners aus. Mit selbst gebauten Aufrufen ist das automatisierbar. **Korrektur gebaut** (Zweig `broker-limits`, im Paket `next` noch **nicht** enthalten): höchstens 5 fehlgeschlagene Anmeldungen je Adresse und Port in 10 Minuten (dann wartet es für alle), höchstens 30 gelesene Hostschlüssel je Nutzer und Stunde; neue Fehlermeldung „Zu viele Versuche“. 13 Vermittler-Tests grün, zwei neue. Nicht geprüft: gegen einen echten fremden Server (das tue ich nicht).
Sonst gelesen und in Ordnung: Zielregeln (`allowed`: nie Loopback, Docker, Link-Local, das eigene Netz; Heimnetz und Tailscale nur für Geräte des Owners), Hostschlüssel müssen vertraut sein, Geheimnisse nur versiegelt, die KI bekommt keine Shell und kein Passwort, die Shell prüft Sitzung, Herkunft und Freigabe.

## Einrichtung und Installation (`install.sh` und alle Schritte gelesen)
Kein neuer Fund. In Ordnung: `.env` ist von Anfang an nur für root lesbar, Tokens und Schlüssel entstehen zufällig und werden nie gezeigt, Ordner haben die richtigen Rechte, der Hub verlangt Docker 28 oder neuer, vor jedem Update gibt es ein Datenbank-Backup. **Bekannt und offen:** Ein Update holt den neuesten Stand von GitHub und führt dessen Schritte als root aus, **ohne Signaturprüfung**. Wer das GitHub-Konto übernimmt, übernimmt alle Hubs. Dagegen helfen die geplanten signierten Versionen und bis dahin die Zwei-Faktor-Anmeldung auf GitHub. Der Übergangscode in `50-build.sh` (altes gemeinsames Netz) geht mit 0.1.1000.

## Noch nicht durchgesehen
Der Zweig `tailscale` (nie mit echtem Tailscale geprüft, jetzt ohnehin Teil von `3z`), `uninstall.sh`, der Rest des Runners (Gateway-Pfade `egress` sind vom 30.11. gehärtet), Oberfläche (nur Stichproben im Browser), Doppeltes und gemeinsame Bausteine.

---

# Stand 01.12.2026 spätabends (`main` dc5ace3, alles Obige ausgerollt)

**Behoben und live:** V1 (http), G1 (Vermittler), Memory-Kürzung, Sitzungsdauer, Backup-Format-Regel. **Doppeltes zusammengeführt:** Besitzprüfung des Projekts (`db.owns_project`, vorher 9 Kopien, dazu `project_owner`), Container-Eingabe im Runner (`feed`), „antwortet immer“ im Browser (`AgentHub.ask`). **Skins:** rund 60 feste Farben und über 200 feste Rundungen, Unschärfen, Kurven und Linienstärken in Regeln wurden Variablen; ein Neon-Skin nur aus `:root`-Variablen (kantig, ohne Schatten, Gelb und Lila) ließ sich ohne eine Regeländerung darüberlegen und sah mit gleicher Anordnung aus; der Test `tests/test_skin.py` verhindert Rückfälle. Der Vergleich der berechneten Stile aller Elemente vorher und nachher zeigte nur die gewollten Unterschiede (die zwei braunen Schattenfarben sind eine, Federkurven auf drei Stufen).
**Werkzeuge:** Bandit (24 „SQL“-Meldungen: nur feste Namen und Platzhalter eingesetzt; Adressen-Abruf der KI prüft http und https) und Semgrep mit den Regelsätzen Python, JavaScript, Docker, OWASP und Geheimnisse: keine echten Funde (Fehlalarme: `chmod 0700` ist Absicht, nginx-Upgrade für die Shell, Benutzer 9000 setzt `compose.yml`). Semgrep konnte fünf Shell-Skripte nicht lesen.
**Noch nicht durchgesehen:** Rest des Runners, Oberfläche Seite für Seite, Zweig `tailscale`, Skripte `restore.sh`, `50-build.sh`, `60-start.sh`, `install.sh`, `uninstall.sh` von Hand auf Anführungszeichen und Eingaben.

**U1 (behoben, live `main` 4db17a4):** `uninstall.sh` löschte als root einen Ordner aus der `.env` und prüfte nur eine kurze Liste; mit `--dir /opt/` bei der Installation wäre `/opt` weg gewesen. Beide Skripte verlangen jetzt einen eigenen Ordner (zwei Ebenen). Handarbeit an den übrigen fünf Skripten bleibt offen (`restore.sh`).

**N7 (behoben, live `main` b653b91):** Der Ausgangsfilter lag im selben Netz wie Web, Runner und Tür (gemessen: `web:8000` und `gate:8000` erreichbar). Jetzt eigenes Netz. Gegenprobe der Läufe: `~/probe-net2.sh` (siehe PROTOKOLL.md `stack-names`).

**Reste vom 02.12.2026 erledigt:** Netze von Tür und Runner getrennt, Netzname des Vermittlers, `50-build.sh`, `60-start.sh`, `restore.sh` von Hand gelesen (kein Fund). **Weiter offen:** die Oberfläche Seite für Seite und der Zweig `tailscale` (nie mit echtem Tailscale geprüft).

**Oberfläche (02.12.2026) erledigt:** siehe PROTOKOLL.md `ui-review`; zwei Fehler auf dem Handy und die Kontraste im hellen Aussehen behoben. **Weiter offen:** der Zweig `tailscale`; Bedienung nur mit Tastatur und Bildschirmleser, Safari und echte Fingergeräte.

**Zweig `tailscale` erledigt (03.12.2026):** zusammengeführt, geprüft, live (ausgeschaltet bis zur Einrichtung), siehe PROTOKOLL.md `tailscale-merge`. **Offen aus der Durchsicht:** nur noch Bedienung nur mit Tastatur und Bildschirmleser, Safari und echte Fingergeräte; der Rundlauf mit Tailscale (Janis). Seit dem letzten vollständigen Durchlauf (30.11.) 31 Merges und rund 7900 neue Zeilen: die Durchsicht des 01. bis 03.12. gilt als dieser Durchlauf.
