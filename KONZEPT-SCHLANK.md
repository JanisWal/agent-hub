# Agent-Hub schlank: Messung, Plan und Zielstruktur (02.12.2026)

Auftrag von Janis (02.12.2026): prüfen, ob die vielen Container nötig sind, weil sie Arbeitsspeicher und Ressourcen kosten; ein Konzept von Grund auf neu entwerfen, mit gleicher Sicherheit und gleichen Funktionen; das neue Repo enthält am Ende nur README, Installationsdatei und eine saubere Quellcode-Struktur (keine Doku-Dateien, keine Tests, keine Namen). Dieses Blatt hält die Messung, den Entwurf und die Reihenfolge fest. **Umgesetzt ist davon noch nichts.**

## 1. Messung (Pi 4 mit 1 GB, live, 02.12.2026)

**Dauerhaft laufende Container** (`docker stats`, ohne Last):

| Container | Arbeitsspeicher | Aufgabe |
|---|---|---|
| web | 53 MB | Oberfläche und Daten (aus dem Internet erreichbar) |
| runner | 24 MB | startet die Wegwerf-Container (hat den Docker-Zugang, also Root-Rechte auf dem Server) |
| egress | 9 MB | einziger Ausgang der KI-Läufe (Filter und Gateways) |
| broker | 2 MB | einziger Ort, der Gerätegeheimnisse entschlüsselt und SSH öffnet |
| gate | 1 MB | die eine Tür (nginx), Wartungsseite |
| tunnel | 19 MB | Cloudflare, nur wenn gewählt |
| **zusammen** | **ca. 108 MB** | rund 12 % des Speichers |

Dazu das Programm Docker selbst (`dockerd` 91 MB, `containerd` 44 MB, nicht vermeidbar, solange Docker die Grundlage ist). Ein KI-Lauf bekommt höchstens 480 MB (Einstellung `run_memory_mb`), es läuft einer zugleich (`ai_parallel` = 1). **Spitze: ca. 108 + 135 + 480 = rund 720 MB plus das Betriebssystem. Das ist die Enge, nicht die Zahl der Dauer-Container.**

**Kein „Docker im Docker“:** Der Runner startet keine Container in sich, er steuert über den Docker-Zugang des Servers gleichrangige Container neben sich. Es gibt keine geschachtelte Ebene und keinen Aufschlag dafür.

**Wegwerf-Container:** je Chat-Frage, je KI-Lauf, je Test des Projekts, je Anmeldung; jeder mit eigenem Netz. Start und Netz kosten Sekunden, ein Lauf dauert Minuten bis Stunden. Kein Hebel.

**Platte (hier liegt die Verschwendung):** `docker system df`: Images 10,4 GB (davon 8,7 GB freizugeben), Build-Cache 15,9 GB (davon 7,9 GB freizugeben); belegt 36 von 57 GB. Ursache: 18 Test- und Vorschau-Images aus meinen Prüfläufen (`agent-hub-*-test-*`) und Bauzwischenstände. Dazu drei KI-Images à 2,2 bis 2,3 GB, **jedes mit eigener Kopie von Chromium (708 MB) und Node**, weil sie auf verschiedenen Grundlagen (Debian, Python-Slim) einzeln gebaut werden.

## 2. Was sich zusammenlegen ließe, und warum nicht

Jeder Dauer-Container ist eine **Vertrauensgrenze**; ihre Zusammenlegung würde Speicher in der Größe eines Python-Programms sparen (10 bis 40 MB insgesamt) und Schutz kosten:

- **egress in runner:** egress sieht die feindlichen Wegwerf-Container, runner hat den Docker-Zugang. Ein Fehler im Filter wäre dann Root auf dem Server. Nein.
- **broker in web oder runner:** nur der Vermittler darf Gerätegeheimnisse entschlüsseln; web ist aus dem Internet erreichbar, runner hat den Docker-Zugang. Nein.
- **web und runner:** web nimmt fremde Eingaben an. Nein.
- **gate in web:** die Tür bleibt stehen, wenn web neu startet, und zeigt die Wartungsseite (1 MB). Nein.
- **tunnel:** fremdes Programm von Cloudflare, bleibt eigener Container (und ist optional).

Ergebnis: **Die Aufteilung ist schon die kleinste, die die heutige Sicherheitsstufe erlaubt.** Ein Neuentwurf von Grund auf landet bei denselben fünf bis sechs Containern. Ich empfehle deshalb **keine Neuschreibung des Codes** (Risiko für Fehler, null Gewinn an Speicher), sondern Aufräumen und Umbau der Struktur.

## 3. Wo tatsächlich gespart wird (in dieser Reihenfolge)

1. **P0 Pi aufräumen (sofort, ca. 16 GB):** die 18 Test- und Vorschau-Images und den Build-Cache löschen. **Ursache beheben:** die Testskripte (`wtib.sh`, `rtsec.sh`, `btsec.sh` …) löschen ihr Image am Ende selbst (`trap`), damit sich nichts mehr ansammelt. Braucht Janis' Ja (Löschen).
2. **P1 Eine gemeinsame Grundlage für die KI-Images (ca. 4 GB Platte, kürzere Bauzeit):** `agent-base` (Debian trixie-slim, Git, ripgrep, Python 3, Node 20.19, poppler, Chromium mit Playwright, `hub_tools`, `hub_browser`) wird einmal gebaut; `claude`, `codex` und `vibe` setzen nur ihr Programm obendrauf (Claude 340 MB, Codex und Vibe je einige 100 MB). Statt 6,8 GB nur etwa 3 GB; Chromium wird auf dem Pi einmal statt dreimal gebaut. Änderung: drei Dockerfiles, `deploy/steps/images.list`, Tests `runner/test_sandbox.py`.
3. **P2 Browser-Schicht nur dort, wo gebraucht (optional):** Chromium (708 MB) braucht nur, wer das Aussehen prüft. Entscheidung später; die gemeinsame Grundlage macht es schon billig.
4. **P3 Ein Dockerfile für die vier Python-Dienste (optional, nur Platte, ca. 0,5 GB):** web, broker, runner und egress aus einem Image mit je eigenem Befehl, statt vier Bauten. **Nicht empfohlen**, solange dadurch Programme (Docker-Programm, Git) in Container kommen, die sie nicht brauchen; das Weglassen ist das Ziel.
5. **P4 Für 1-GB-Geräte:** komprimierter Auslagerungsspeicher (zram) im Installer, Mindestanforderung und Empfehlung (2 GB) im README. Das bringt am Engpass mehr als jede Zusammenlegung.

Was **nicht** geht, ohne Sicherheit zu verlieren: Docker als Grundlage der Wegwerf-Container ersetzen (bubblewrap, systemd-run). Es ist auf Debian und Ubuntu ohne Docker möglich, aber die Grenzen für Speicher, Netz, Rechte und Zeit müssten selbst gebaut und auf jedem Server verschieden gepflegt werden. Docker ist hier der tragbare Weg.

## 4. Zielstruktur des neuen, öffentlichen Repos (einmal gebaut, nicht aus dem Alten gewachsen)

```
agent-hub/
  README.md            Was es ist, wie man es installiert (ein Befehl), Mindestanforderung
  LICENSE              AGPL-3.0
  install.sh           Einstieg (Installieren); update.sh und uninstall.sh daneben
  compose.yml          die Dienste
  hub/                 der gesamte Quellcode, ein Python-Paket
    web/               Oberfläche, Routen, Vorlagen, static/
    runner/            Starter der Wegwerf-Container, Gateways (egress)
    broker/            Vermittler zu Geräten
    common/            Gemeinsames (zum Beispiel device_profiles)
  images/              base/, claude/, codex/, vibe/, hub/ (Dockerfiles)
  gate/                nginx
  deploy/steps/        die Schritte des Installierens und Aktualisierens
```

Nicht darin: Tests, Doku-Dateien (PROJEKT, PROTOKOLL, DESIGN, KONZEPT, MAILS, Übergabe), Vorschau-Skripte, Namen in Kommentaren, Verlauf.

**Wie das neue Repo entsteht (eine Quelle, zwei Sichten):** Das vollständige Repo mit Tests, Doku und Verlauf bleibt **privat** (die Arbeitsquelle). Das öffentliche Repo ist ein **Export**: ein Skript (`tools/export-public.sh`) nimmt den Stand eines Tags, lässt die Ausnahmeliste weg und legt ihn ohne Verlauf in das neue Repo; derselbe Export wird die **signierte Version** für Updates (Ziel 0.1.1000). So gibt es nie zwei Fassungen zum Abgleichen, und Testreste gelangen nicht hinaus.

## 5. Reihenfolge und Nachweis

1. **P0** (Janis' Ja nötig), danach `docker system df` und Platte nachmessen.
2. **P1** auf einem Zweig: gemeinsame Grundlage; Nachweis: Größe der Images, Bauzeit, Runner-Tests, ein echter Lauf je KI (offen: ein echter Lauf mit KI ist noch nie in dieser Prüfung gelaufen).
3. **Umbau der Ordner** (`web/app` nach `hub/web` und so weiter, Importe, Compose, Installer-Schritte, Testskripte) auf einem Zweig in einem Zug, danach alle Tests (Web 867, Runner 253, Vermittler 13) und dieselben Seiten im Browser. Fürs Aktualisieren bestehender Server tauscht die neue Version ihre Schritte (`deploy/steps/`), der Einstieg bleibt.
4. **Export-Skript und neues Repo**, GitHub: Zwei-Faktor-Anmeldung, Branch-Schutz, Tags signiert.
5. **Abnahme:** gleiche Tests grün, `docker stats` vor und nachher, Platte, Bauzeit, dazu Janis' Testliste (`TESTLISTE-JANIS.md`).

## 6. Erwartung, ehrlich

| Wo | Vorher | Danach |
|---|---|---|
| Dauer-Container, Speicher | ca. 108 MB | ca. 108 MB (unverändert, jede Grenze bleibt) |
| Platte durch Images und Cache | 26 GB (davon 16 GB freizugeben) | unter 8 GB |
| KI-Images | 3 × 2,2 GB, Chromium dreimal | etwa 3 GB, Chromium einmal |
| Bauzeit auf dem Pi | drei volle Bauten | Grundlage einmal, dann je KI kurz |
| Repo | 10 Doku-Dateien, Tests, Namen | README, Installer, Quellcode |

Der Speicher am Engpass wird durch Aufräumen und zram verbessert, nicht durch weniger Container.

## 7. Auf einem Server mit vielen VMs und Containern (Janis, 02.12.2026)

**Wunsch:** Der Hub soll sich auf einem Server, auf dem schon viele VMs und Docker-Container laufen, **gebündelt** zeigen (nicht viele Container nebeneinander), übersichtlich, wartbar und leicht zu verwalten; der Installer soll das berücksichtigen. Janis' Annahme war, die Container lägen heute verschachtelt; **heute liegen sie nebeneinander**: ein Compose-Projekt `agent-hub` mit sechs Containern, dazu die Wegwerf-Container der Aufträge (Bild: siehe Chat vom 02.12.2026).

**Weg A, empfohlen: ein Stack, einheitlich benannt und beschriftet.** Alles trägt den Namen des Hubs als Vorsatz und dieselbe Beschriftung (`com.docker.compose.project=<Name>`), auch die Wegwerf-Container. Dann zeigt jede Oberfläche für Docker (Portainer, Dockge, `docker compose ls`) den Hub als **eine** Einheit und `docker compose -p <Name> ps` listet alles; Stoppen und Entfernen betrifft nur diese Einheit. Der Installer nimmt dafür `HUB_NAME` (gibt es schon), freie Ports und eigene Netze (gibt es schon). **Zu tun (kleine Änderung):** die Wegwerf-Container heißen heute `agent-run-…`, `agent-chat-…`, `agent-test-…` ohne den Namen des Hubs und ohne die Beschriftung; `uninstall.sh` entfernt sie über diese Namen, auch die eines zweiten Hubs auf demselben Docker. Künftig `<Name>-job-…` mit Beschriftung. Kosten: kein Speicher, keine Rechte, keine neue Abhängigkeit.

**Weg B: echte Verschachtelung** (ein äußerer Container „agent-hub“ mit eigenem Docker darin). Das geht, hat aber Preise: (1) ein zweites Docker-Programm im Container, **ca. +135 MB** Speicher, auf einem 1-GB-Gerät zu viel; (2) ohne Zusatz braucht der äußere Container den Modus `--privileged`, und der ist praktisch Root auf dem Server, also **schwächer** als heute; ohne diesen Modus nur mit einer zusätzlichen Laufzeit auf dem Host (Sysbox), die nicht überall läuft (Pi OS, ARM, manche Kernel) und selbst gepflegt werden müsste; (3) Speicher-Schichten doppelt, langsamer, schwerer zu sichern. Der Vorteil wäre echt (der Docker-Zugang des Runners wäre dann nur der des inneren Dockers, nicht der des Servers), aber nur mit Sysbox. **Später prüfen, wenn jemand es verlangt.**

**Weg C: eine eigene VM für den Hub** (so läuft Janis' Test-VM): Docker gehört dem Hub allein, alles ist gebündelt, der Server drumherum bleibt unberührt. Das ist für Server mit vielen anderen Diensten die sauberste Trennung und braucht keinen Code.

**Empfehlung:** A bauen (klein, sofort nützlich), C im README nennen, B nicht bauen. In den Installer gehört außerdem eine Prüfung „läuft schon ein Hub mit diesem Namen?“ (gibt es: der zweite Lauf lehnt ab) und die Ausgabe der Beschriftung am Ende.

## 8. Verschachtelung: Prüfung der Voraussetzungen (02.12.2026, Janis wählt Weg B)

Janis hat Weg B (echte Verschachtelung) gewählt: ein äußerer Container „agent-hub“, darin ein eigenes Docker mit allen Diensten und den Wegwerf-Containern; auf einem Server mit vielen VMs und Containern soll nur dieser eine Container sichtbar sein. Vor dem Bau geprüft (Quellen: Sysbox-Dokumentation `distro-compat.md`, `install-package.md`, `security.md`, Stand Master, gelesen 02.12.2026; Docker-Dokumentation zu rootless):

**Wie es ohne `--privileged` geht:** nur mit der Laufzeit **Sysbox** (Version 0.7.1, Pakete auch für arm64). Der „rootless“-Docker-in-Docker braucht weiterhin `--privileged`. Ein äußerer Container mit `--privileged` ist praktisch Root auf dem Server und schwächer als heute: **nicht verwenden**.

**Was Sysbox verlangt:**
- Offiziell unterstützt: Ubuntu 22.04 und 24.04 (ab Kernel 5.15 und 6.8), Debian 11 und 10; **Debian 12 und 13 stehen nicht in der Liste, Raspberry Pi OS wird nicht erwähnt.** Der Pi läuft mit Debian 13 (Kernel 6.18): dort wäre es ungeprüft.
- Systemd auf dem Host, Docker nicht als Snap.
- **Eingriff in den Server:** Das Paket trägt die Laufzeit in `/etc/docker/daemon.json` ein und lässt Docker die Einstellung neu laden (Signal, ggf. Neustart); die Dokumentation empfiehlt, **vorher alle Container zu entfernen**. Auf einem Server mit vielen anderen Containern ist das ein Eingriff, der Zustimmung braucht. Sysbox wird nicht zur Standard-Laufzeit; der Hub verlangt sie nur für seinen äußeren Container (`runtime: sysbox-runc`).
- Grenzen im Container: keine Geräte des Servers (der USB-Stick-Zugriff für Backups muss anders gelöst werden), kein eigenes Seccomp-Profil.

**Folge für den Bau:** Der Installer erkennt Sysbox (`docker info`: Laufzeit `sysbox-runc`). Ist es da, wird verschachtelt installiert. Ist es nicht da, zeigt der Installer, was die Installation von Sysbox am Server ändert, und fragt; lehnt der Nutzer ab oder ist das System nicht unterstützt, läuft der Hub als Stack (Weg A), mit gleichen Funktionen. Beide Wege teilen sich die einheitliche Benennung der Container (Voraussetzung für Weg A und für saubere Wegwerf-Container).

**Noch zu klären (Janis):** das System seiner VM (Ubuntu 22.04/24.04 oder Debian 11 wäre unterstützt), und ob dort der Docker-Neustart für Sysbox in Ordnung ist. Ohne eine Testmaschine mit Sysbox lässt sich die Verschachtelung nicht prüfen; auf dem Live-Pi (Debian 13, Hub in Betrieb) wird nichts davon ausprobiert.

## 9. Entscheidung und Stand (02.12.2026)

Janis hat nach der Prüfung der Voraussetzungen (Abschnitt 8) **Weg A (ein Stack)** gewählt: Sysbox würde auf einem Server mit vielen anderen Containern in die Docker-Einstellungen eingreifen, und der Neustart oder das Neuladen von Docker kann die anderen Container stoppen; das passt nicht zu „zusätzlich installieren“. **Umgesetzt (live):** einheitliche Benennung und Etikett der Wegwerf-Container (`stack-names`), eigenes Netz für den Ausgangsfilter (`net-segments`). Dazu: Tür und Runner in getrennten Netzen (`remains`), Netzname des Vermittlers nach dem Hub benannt. Zwei Hubs auf einem Docker sind nicht vorgesehen (der Installer vergibt immer `agent-hub`). **P1 erledigt (`agent-base`, live):** gemeinsame Grundlage der KI-Images, Images 10,35 GB auf 4,48 GB, Platte von 36 auf 22 GB belegt, Einzelheiten in PROTOKOLL.md. **P3 erledigt (`export-script`, live):** `tools/export-public.sh`, Einzelheiten in PROTOKOLL.md. **P2 erledigt (`browser-slim`, live):** Debians Headless-Chromium statt des vollen Browsers, 220 MB je Image weniger (kleiner als erwartet; eine Browser-Schicht nur bei Bedarf wurde verworfen, weil der Test-Browser zur Laufzeit umschaltbar ist). **P4 erledigt (`zram-note`, live):** der Pi hat zram schon, der Installer meldet den Zustand und gibt auf kleinen Servern ohne Auslagerungsspeicher den Befehl aus, ändert aber nichts. **Der Plan P0 bis P4 ist damit durch**; offen bleibt nur der Umbau der Ordnerstruktur (Abschnitt 4, optional: der Export liefert die heutige Struktur `web/`, `runner/`, `broker/`, `gate/`, `deploy/`).

## 10. So entsteht das neue öffentliche Repo (Anleitung für Janis)

1. Auf GitHub ein neues, leeres Repository anlegen (Name und Besitzer wählst du). Zwei-Faktor-Anmeldung und Branch-Schutz einschalten.
2. Auf dem Mac im vollständigen Repo (privat, mit Tests und Doku): `tools/export-public.sh main /pfad/neues-repo --repo <besitzer>/<name> --commit`. `--repo` setzt die neue Adresse an allen Stellen ein (Installer, Update-Quelle, Fußzeile, README). Das Skript bricht ab und listet, was nicht stimmt (Name, Test, Schlüssel); sonst liegt dort ein Git-Repository mit einem Commit.
3. Im exportierten Ordner: `git remote add origin <Adresse>` und `git push -u origin main`.
4. Das alte Repo erst auf privat stellen oder löschen, wenn das neue getestet ist (Janis' VM aktualisiert sich bis dahin aus dem alten; danach in den Einstellungen die Update-Quelle auf das neue Repo).
5. Prüfen: Installation per Befehl in einer frischen VM, dann ein Update per Knopf (`TESTLISTE-JANIS.md`).
