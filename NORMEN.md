# Normen: die Bausteine, die es nur einmal gibt

Stand 04.12.2026 (Janis: „Wir machen jetzt einmal einen sauberen Cut. Alles, was als Baustein immer wieder vorkommt, legen wir als Norm fest.“).

**So wird gearbeitet**
1. **Vor jeder Änderung** diese Datei durchsuchen. Gibt es eine passende Norm, wird sie benutzt, nie nachgebaut und nie „so ähnlich“ neu geschrieben.
2. Jede Norm hat **genau einen Ort im Code** (Spalte „Ort“). Ändert sich eine Norm, ändert sich nur dieser Ort; alle Stellen, die sie benutzen, folgen von selbst. Eine zweite Fassung derselben Sache ist ein Fehler.
3. **Eine neue Norm entsteht**, wenn etwas zum zweiten Mal gebraucht wird (oder ein Fehler zum zweiten Mal auftritt). Im selben Branch wird die erste Stelle auf den neuen Baustein umgestellt, die alte Fassung wird gelöscht. Keine Altlasten, kein zweigleisiges Fahren.
4. **Abweichen** nur mit Absprache mit Janis; die Abweichung steht dann hier unter der Norm mit Grund und Datum.
5. Jede Norm hat, wo es geht, einen **Wächter** (einen Test), der die Abweichung rot macht. Spalte „Wächter“; „— (offen)“ heißt: es gibt noch keinen, der kommt beim nächsten Anfassen der Norm dazu.
6. Am Ende eines Auftrags: Hat er eine Norm angefasst oder gebraucht? Dann steht sie hier aktuell (und in DESIGN.md die Gestaltung).

Die Gestaltungswerte (Farben, Maße, Federn) stehen in DESIGN.md; hier steht, **welcher Baustein** was entscheidet und **wie er benutzt wird**.

---

## A. Oberfläche

| Nr. | Norm | Ort | Regel | Wächter |
|---|---|---|---|---|
| N-01 | **Fenster** (Dialog) | `.dialog` in `app.css`, Schließen mit `data-close` | Kopf und Fuß (Knopfreihe) fest, nur der Inhalt scrollt. `display: flex/grid` nur für `dialog[open]`. Ein Fenster schließt mit Abbrechen, Escape und Klick außerhalb gleich. Hinweise (N-06) bleiben innerhalb des Fensters. | `test_loop`, Vorschau im Browser |
| N-02 | **Knopfreihe** (`.actions`) | `app.css`; Projektfenster: `projectform.actions` | Von links: Abbrechen, Hauptknopf, optional ein Zeichenknopf (N-03). Alle gleich hoch (Oberkanten und Unterkanten fluchten). Die Reihe eines Fensters entsteht an einer Stelle, nicht in jedem Fenster neu. | `test_projects` (beide Projektfenster nutzen den Baustein) |
| N-03 | **Knöpfe** | `app.css` (`button`, `.primary`, `.sq-btn`, `.icon-btn`, `.link`) | Es gibt: normaler Knopf, Hauptknopf (einer je Ansicht), eckiger Knopf (`.sq-btn`, Annehmen/Ablehnen), Zeichenknopf (`.icon-btn`), Textlink. **Zeichenknopf = normaler Knopf**, nur schmaler (56 px, im Titelfenster 48 px) und mit Zeichen statt Wort: gleiche Rundung, gleiches Glas, gleiche Höhe, gleiche Schriftfarbe. Er bekommt `data-tip` und `aria-label` mit demselben Text. Kein neues Knopfdesign ohne Rückfrage. Nichts, was sich unter dem Zeiger bewegt, hebt sich (nur heller, beim Drücken nachgeben). | `HoverTest` in `test_loop` |
| N-04 | **Felder** | `app.css` (`.dialog input`, `.dialog textarea`, `.has-select`); Projekt: `projectform.fields` | Eingabefeld und Textfeld teilen Rundung, Rand, Innenschatten und Fokusring. Mehrzeilige Felder sind in der Höhe ziehbar (`resize: vertical`). Auf Fingergeräten mindestens 16 px Schrift. Auswahlfelder immer `.has-select`, ohne `title`; keine Browser-Listen und -Prüfblasen (`novalidate`). Name und Beschreibung eines Projekts kommen aus `projectform.fields`, beim Anlegen und beim Bearbeiten. | `test_projects`, `test_static` |
| N-05 | **Tippen** | `core.js`: `replaceKeeping` (in `AgentHub.swap`) | Tippen ist Sache des Browsers: beim Tippen keine Anfrage an den Server und kein Pausieren der Aktualisierung. Ein Feld, in dem der Nutzer ist oder das er geändert hat, wird beim Austausch eines Teils als dasselbe Element übernommen (Text, Cursor, Auswahl, Fokus). Findet sich kein Gegenstück, bleibt der Teil beim nächsten Mal dran. Neue Felder brauchen nichts Eigenes. Sendet ein Feld lange Texte, dann beim Absenden, nie bei jedem Anschlag. **Ausnahme Konsole:** dort geht jeder Anschlag sofort zur Shell auf dem Gerät (wie bei SSH vom PC), auch Tab und die Pfeiltasten. | `TypingTest` in `test_static` |
| N-06 | **Hinweise** | `core.js` (`showTip`), `ui.info_dot`, `data-tip` | Erklärung als „i“, nie als Unterzeile. Kurze Beschriftung eines Zeichenknopfs als `data-tip`. Der Hinweis bleibt innerhalb der Fläche, die ihn zeigt (Fenster oder Seite) und wechselt nach oben oder unten, wo Platz ist. Kein `title` per Skript. „i“ sparsam: nur bei Programmspezifischem. | Vorschau im Browser |
| N-07 | **Auswahllisten und Kapseln** | `ui.model_picker`, `.has-select`, `.select-menu` | Eine Auswahl ist immer eine eigene Liste im Design der Seite; Modelle immer mit `ui.model_picker`. | — (offen) |
| N-08 | **Segmentschalter** | `static/segment.js` | Wechsel zwischen Ansichten: eine Leiste mit Daumen, der per Feder gleitet; Klick oder Ziehen. | Vorschau |
| N-09 | **Aufklappen** | `ui.fold` | Ein Teil, der aufklappt, benutzt `ui.fold` mit `glide` aus `core.js`. | — (offen) |
| N-10 | **Trenner** | `.m-split` | Rasten am feinen Raster ein (jede Zeile, Magnet 6 px, beim Loslassen 12 px); gleiche Stelle nach dem Neuladen. | `test_loop` |
| N-11 | **Meldungen** | `.error`, `role="alert"` | An einem festen Platz in der Oberfläche, nie schwebend; kein `alert`, `confirm`, `prompt`. Fehlertexte kurz, sachlich, ein Satz. | `test_static` |
| N-12 | **Aktualisieren** | `core.js`: `AgentHub.swap`, `act`, `live`, `hold` | So wenig Neuladen wie möglich. Teile tauschen mit `swap`; Aktionen, die etwas entfernen, mit `act(url, daten, {gone, parts})`; was dem Server von selbst folgt nur über `live({parts \| run, every, when})`; laufende Uploads halten mit `hold`. Nie ein eigenes `setInterval` oder ein eigener Seitenabruf. Tauschen geschieht in einem Abruf je Moment. | `test_loop`, `test_static` |
| N-13 | **Anfragen an den Server** | `core.js`: `AgentHub.send`, `ask`, `must` | Antworten des Hubs liest nur `core.js` (und `upload.js`); sonst nirgends `.json()`. | `HubAnswersTest` in `test_static` |
| N-14 | **Kopieren** | `ui.copy_button`, `.copy-box`, `#copy-tpl` | Codes, Tokens, Schlüssel zum Einfügen und Befehle kopiert ein Klick. | — (offen) |
| N-15 | **Versiegeln von Geheimnissen** | `core.js` `AgentHub.seal`; `runner/sealbox.py` (Runner und Vermittler) | Was ein Nutzer als Geheimnis eintippt (Geräteschlüssel, Passwörter, KI-Schlüssel), wird im Browser für den Empfängerprozess versiegelt; der Hub reicht nur die Box weiter. Grenze: ein aktiv übernommener Web-Dienst. | `runner/test_sealbox.py`, `test_sealed_keys.py` |
| N-16 | **Skins** | `:root`-Variablen in `app.css` | Farben, Rundung, Schatten, Glas, Kurven nie als feste Zahl in einer Regel. Ein Skin ist ein Satz Variablen, die Anordnung bleibt gleich. Ziel: siehe Abschnitt C. | `test_skin.py` |
| N-17 | **Texte** | `i18n.py` | Jeder Text in Deutsch und Englisch, nie fest im HTML oder JavaScript, auch nicht in Mails. Oberflächentexte professionell, kurze Sätze, **keine Semikolons** (04.12.2026), nicht verschachtelt, menschlich, nicht zu locker, keine Warnungen im Plauderton, keine Technik (Server, Festplatte, Daten). Ein Text verweist nur auf etwas, das der Leser schon kennt (nie „die Regel aus dem nächsten Schritt“). Wächter: `TextStyleTest` (kein Semikolon in `i18n.py`). Knopf- und Hinweistexte so kurz, dass man sie ohne Erklärung versteht („Projekt importieren“). | — (offen) |
| N-18 | **Seiten** | `ui.logged_in_page`, `layout.page`, `routes/` | Neue Seiten bauen auf diese Hülle, neue Routen sind Router in `web/app/routes/`. Skripte nur als Datei aus `/static`. | `test_static` |
| N-19 | **Mails** | `mail.py`, `mailtext.py` | Nur dort; Links aus `HUB_BASE_URL`; keine Bilder; Hell als Grundlage. | — (offen) |
| N-20 | **Symbole** | `icons.py` | Alle Symbole kommen von dort (24×24-Raster). | — (offen) |
| N-21 | **Projektfenster** | `projectform.py` | Das Fenster „Neues Projekt“ (Start) und das Fenster am Projektnamen sind dieselbe Form: Name, Beschreibung (ziehbar), Abbrechen, Hauptknopf, rechts das Zeichen für die Zusatzaktion (Importieren beim Anlegen, Exportieren beim Bearbeiten). | `test_projects` |

## B. Server, Daten, KI

| Nr. | Norm | Ort | Regel | Wächter |
|---|---|---|---|---|
| N-30 | **Besitz** | `db.owns_project`, `user_id` in jeder Datenfunktion | Jede Datenfunktion bekommt die `user_id` und prüft den Besitz; Fremdes ist 404 oder „nichts getan“. Nie eine eigene Besitzabfrage. | `test_isolation.py` (jede neue Funktion bekommt einen Fall) |
| N-31 | **Rechte** | `users.can_manage`, `deps.reauth` | Rechte prüft der Server; ernste Aktionen verlangen das Passwort; offene Routen mit Mails oder Passwortprüfung bekommen `throttle.py`. | `test_accounts` |
| N-32 | **Datenbank** | `db.py` (`RETIRED` für entfernte Spalten) | Schemaänderungen nur dort; Umwandlungen einmalig; Probe an einer Kopie der echten Datenbank; vor jedem Deploy ein SQLite-Backup, nie `cp`. | `test_db_upgrade`, Probe-Skripte |
| N-33 | **Löschweg** | je Funktion beim Bau | Was außerhalb der Datenbank entsteht (Dateien, Repos, Arbeitsordner, Schlüssel), bekommt einen Löschweg für „Projekt gelöscht“ und „Konto gelöscht“, mit Test. | `test_isolation`, `test_accounts` |
| N-34 | **Container eines Auftrags** | `launcher.sandbox`, `runner/jobnet.py` | Was ein Container darf, entscheidet nur `launcher.sandbox` (kein Root, System nur lesbar, höchstens ein beschreibbarer Ordner, Grenzen, nie ein Image aus dem Netz); eigenes Netz je Auftrag. | `runner/test_sandbox.py` |
| N-35 | **Texte an eine KI** | `web/app/prompts.py` | Nur dort, nur über die Standardeingabe, als Information markiert, nur aus Daten des Besitzers; jede Rolle bekommt nur ihr Paket. | `test_prompts` |
| N-36 | **KI-Anbieter und Modelle** | `runner/adapters.py`, `catalog.py`, `models.py` | Jede KI hängt hinter einem Adapter; Modelle nie fest im Code. | `test_catalog` |
| N-37 | **Fehlerarten** | `failures.py` | Warum eine KI scheiterte, entscheidet nur dort; neue Meldung = eine Zeile + ein Fall. | `test_failures` |
| N-38 | **Verbrauch** | `usage.record` | Jeder KI-Aufruf genau einmal im Verbrauchsbuch; geschätzt wird nichts. | `test_usage` |
| N-39 | **Hintergrundarbeit** | `Runner._guarded` | Jeder Auftrag des Runners endet mit einer Meldung an den Hub, auch bei Fehlern. | `runner/test_runner` |
| N-40 | **Grenzen des Servers** | `serversettings.CHOICES`, `launcher.checked` | Was nur wegen eines kleinen Servers klein ist, steht als Einstellung mit Standardwert. | `test_serversettings` |
| N-41 | **Geheimnisse** | Tresor (`pyrage`), `runner/tokens.py`, Vermittler | Nie auslesbar, nur ersetzen oder entfernen; Läufe bekommen nie Token oder Schlüssel, nur ein Ticket; entschlüsseln darf nur der Vermittler (Geräte) oder der Runner (KI-Schlüssel). | `test_isolation`, `broker/test_broker.py` |
| N-44 | **Konsole eines Geräts** | `static/devshell.js` (Browser), `broker.op_shell` (Vermittler), `device_profiles.COMFORT_*` | Ein Baustein für Gerätefenster und Assistent. **Aussehen:** Palette nach dem System des Geräts (`--term-<windows|macos|linux>-…`), Schrift `--font-term`, folgt der Größe ihrer Box und meldet sie dem Gerät. **Sicherheit:** Ende-zu-Ende zwischen Browser und Vermittler (Sitzungsschlüssel mit `AgentHub.seal`, AES-GCM-Rahmen mit Zähler); der Web-Dienst reicht Chiffretext durch. Die Hinweiszeile steht einmal am Anfang. **Komfort:** auf Debian-Geräten richtet der Hub zsh mit Vorschlägen, Farben, Tab-Menü und fzf selbst ein (eigene Dateien in `~/.config/hub-console`, die des Nutzers bleiben). Die Sitzung bleibt in tmux bestehen, wenn der Browser geschlossen wird. Die **Tipps** (Knopf mit Tastatur-Symbol, ganze Ansicht) stehen in `devicepage.TIPS`, ein neuer Tipp kommt dorthin und in `i18n.py`. Strg+C kopiert eine Auswahl. Kein neuer Weg zur Konsole außerhalb dieses Bausteins. | `test_static` (Paletten), `test_devices.ShellRelayTest`, `broker/test_broker.py` |
| N-42 | **Zugang zu einem Gerät** | Einrichtungsassistent (`devsetup.js`), `broker.op_setup_key`, `devices.set_generated_key` | Drei gleichwertige Wege, den Schlüssel auf das Gerät zu bringen: Passwort einmal (der Vermittler richtet ihn ein), Schlüssel erzeugen (Nutzer trägt die öffentliche Zeile ein), eigener Schlüssel (Nutzer fügt ihn ein). Das Einmal-Passwort wird nie gespeichert und nie an einen Host gesendet, dessen Hostschlüssel nicht vertraut ist. Der private Schlüssel kommt nie im Klartext zum Web-Dienst. Seit 04.12.2026 (`device-flow`): Hostschlüssel im Heimnetz und über Tailscale automatisch übernommen, bei Internet-Adressen und bei einem geänderten Schlüssel mit Bestätigung und Fingerabdruck-Befehl, Benutzer und Passwort zusammen, Verbindung sofort prüfen, ab SSH ein geteiltes Fenster mit der Shell rechts. Siehe CHAT-ZUSAMMENFASSUNG.md. |
| N-43 | **Befehl übernehmen** (gebaut 04.12.2026) | `ui.adopt_button`, Symbol `arrow_right` in `icons.py`, Konsole `static/devshell.js` | Ein Befehlsfeld hat neben dem Kopieren-Symbol einen dezenten Pfeil nach rechts (Strich mit Spitze, Linienstil der Mini-Icons, Hinweis „Übernehmen“). Ein Klick fügt den Befehl in die Shell ein, ohne ihn auszuführen; Enter drückt der Nutzer. Nichts läuft von selbst. | — (offen) | `broker/test_broker.py`, `test_devices.py` |

## C. Skins, Zielbild (Janis, 04.12.2026)

Ein Skin soll **das ganze Aussehen** festlegen, nicht nur Farben: Glanz und Leuchten, ob ein Knopf rund, eckig oder leicht schräg ist, Schatten, Kanten, Hintergrundbilder. Alles ist **losgelöst von der Struktur**: Die Bausteine stehen an denselben Stellen wie vorher, sie sehen nur ganz anders aus. Ein Skin wird als **eine Datei** hochgeladen.

Festgelegt (noch nicht gebaut, nach der Beta; Spezifikation, Filter, Variablenliste und Vorlage für die eigene KI stehen in **SKIN-PROMPT.md**):
- **Struktur bleibt:** ein Skin ändert nie das HTML, die Reihenfolge oder die Position der Bausteine, nur ihr Aussehen. Alle Bausteine beziehen deshalb auch ihre Form aus Variablen (`--shape-*`, `--glow`, `--font`, Hintergrundbild), nicht nur Farben.
- **Die Datei enthält nur Werte und Bilder**, nie CSS oder Skript. Der Hub erzeugt das Stylesheet selbst aus geprüften Werten; feste Wertebereiche, nur bekannte Namen, Formen als Wörter aus einer Liste, nur PNG/JPEG/WebP mit Kopfprüfung. Der Filter gilt für jeden, auch für den Owner: Skins werden weitergegeben, und niemand soll unwissentlich Schädliches einspielen. „Lockerer“ für Owner und Superadmin heißt: größere Wertebereiche und Bilder, eine Probe nur für sich selbst vor der Freigabe, der Notweg `?skin=standard`.
- **Wer was darf:** hochladen, ausprobieren, freigeben, löschen nur Owner und Superadmin. Nutzer wählen in den Kontoeinstellungen unter „Aussehen“; gibt es keinen freigegebenen Skin, sehen sie die Auswahl nicht.
- **Konsole und Schrift (Janis, 04.12.2026):** die Farben der Konsole je System (`--term-windows-*`, `--term-macos-*`, `--term-linux-*`, je bg, fg, cursor, select und die 16 ANSI-Farben) und die Schrift der Konsole (`--font-term`) sind Variablen und gehören zum Skin. Ein Skin darf eigene Schriftarten als Dateien mitbringen (nur `woff2`, geprüft, nur von der eigenen Adresse, mit Größengrenze).
- **Hell und Dunkel:** ein Skin kann `light`, `dark` oder beides enthalten; der Hell/Dunkel-Schalter erscheint nur, wenn beide da sind (oder beim Standard). Nicht gesetzte Werte kommen aus dem mitgelieferten Hell oder Dunkel.
- Mitgeliefert bleibt Hell und Dunkel; sie sind selbst Skins im selben Format; Janis liefert weitere im selben Format.

---

## Fehlt noch / wird beim nächsten Anfassen zur Norm
- Seitenfuß und Kopf von Fenstern (N-01): heute je Fenster eigene Regeln, soll eine Regel werden.
- Tabellen und Listenzeilen (`.file-row`, Board-Zeilen, Verwaltungslisten): ein gemeinsamer Zeilenbaustein.
- Fortschrittsanzeigen (Upload, Import, Backup): ein Baustein.
