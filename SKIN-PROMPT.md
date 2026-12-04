# Skin-Vorlage: ein eigenes Aussehen mit Claude (oder einer anderen KI) erstellen

**Status: Entwurf der Schnittstelle (04.12.2026).** Der Skin-Import ist noch nicht gebaut (nach der Beta, siehe PROJEKT.md „Skins“). Diese Datei legt fest, was ein Skin ist und wie die Vorlage für die eigene KI aussieht; sie wird später in README und Repo (`docs/skin-prompt.md`) übernommen und die Variablenliste wird dann aus dem Code erzeugt (ein Test lässt keine Abweichung zu).

## 1. Was ein Skin ist
- **Eine Datei** (`name.json`, oder `name.hubskin` als ZIP mit `skin.json` und `images/`, wenn Bilder dabei sind). Sie enthält **nur Werte und Bilder**, nie CSS oder Skript.
- Die **Struktur bleibt**: alle Bausteine stehen an derselben Stelle, nur ihr Aussehen ändert sich. Was die Datei nicht setzt, kommt aus dem mitgelieferten Hell oder Dunkel.
- Eine Datei kann `light` und `dark` enthalten. Fehlt eines, wird dieser Skin nur in der anderen Art angeboten und der Hell/Dunkel-Schalter entfällt; sind beide da, schaltet er zwischen ihnen.
- Hochladen dürfen nur **Owner und Superadmin**. Nutzer wählen in den Kontoeinstellungen unter „Aussehen“ aus den hochgeladenen Skins; ohne hochgeladenen Skin sehen sie die Auswahl nicht.

## 2. Der Filter (gilt für jede Datei, auch für Owner)
Der Hub erzeugt das Stylesheet **selbst** aus den geprüften Werten; kein Text der Datei landet je unverändert im CSS.
- Nur Namen aus der Liste unten; ein unbekannter Name lehnt die ganze Datei ab (mit dem Namen in der Meldung).
- Jeder Wert hat einen Typ und einen Wertebereich (Abschnitt 4). Zeichen außerhalb von `A–Z a–z 0–9 # % . , ( ) / -` und Leerzeichen lehnen den Wert ab; `url`, `var`, `calc`, `expression`, `import`, `@`, `;`, `{`, `}`, `<`, `>`, `\` sind verboten.
- Formen sind **Wörter aus einer festen Liste** (`round`, `soft`, `square`, `cut`, `slant-left`, `slant-right`, `pill`); der Hub setzt dafür die Rundung oder die Schräge selbst. Schrift ist ein Wort (`system`, `rounded`, `serif`, `mono`).
- Schriftdateien: nur `woff2`, höchstens 300 KB je Datei und 4 Dateien, Dateikopf wird geprüft, ausgeliefert unter eigener Adresse (`font-src 'self'`). Bilder: nur PNG, JPEG, WebP; Dateikopf wird geprüft, höchstens 3000 × 3000 Punkte und 2 MB je Bild, höchstens 8 Bilder; der Hub liefert sie unter eigener Adresse mit festem Typ und `nosniff`. Kein SVG.
- Grenzen: Datei höchstens 64 KB (ohne Bilder), Skin-Name 1–40 Zeichen, höchstens 20 Skins je Hub.
- Kontrast: der Hub warnt, wenn Text auf Fläche unter 3:1 liegt; ein Owner kann trotzdem hochladen, ein Skin lässt sich aber vorher nur für sich selbst ausprobieren („Probe“, danach freigeben). Ein Notweg stellt das Standardaussehen her (`?skin=standard`).

## 3. Die Vorlage für die eigene KI
Kopiere den Kasten, ersetze die Stellen in `{{…}}` und gib alles deiner KI. Die Antwort ist die fertige Datei.

```text
You are designing a "skin" for Agent-Hub, a self-hosted web app (projects as tiles, a Kanban board, chat, files).
A skin changes ONLY the look, never the layout. It is one JSON file with values from a fixed list; you must not write
CSS, JavaScript or HTML, and you must use only the variable names listed below. Anything else makes the file be rejected.

WHAT I WANT
- Style: {{describe the look: e.g. "warm retro terminal, green on black", "calm paper-like, soft shadows", "neon cyberpunk"}}
- Modes: {{light | dark | both}}
- Main colour: {{e.g. #3aa0ff, or "your choice"}}
- Shapes: {{round | soft | square | cut | slant-left | slant-right | pill, per kind of element or "your choice"}}
- Glow and shine: {{none | subtle | strong}}
- Background image: {{none | I will add a file called background.webp | describe an image I should generate}}
- Name of the skin: {{name, 1-40 characters}}

HOW THE APP IS BUILT (so you can judge what each value does)
- The page has a coloured background (three soft discs, --orb-*), optionally an image on top of it.
- Everything is made of glass surfaces: top bar, tiles (cards), dialogs. A glass surface has a fill (--glass), a border
  (--glass-border), a shadow (--shadow) and a light edge (--highlight).
- Buttons: normal button, one main button per view (accent colour with a sheen), small square buttons (green "accept",
  red "reject"), round small buttons, text links. Input fields have a sunk look (--field, --inset).
- Text is --text, quieter text --muted, text on the accent colour --on-accent.
- Status colours: --go (ok), --warn, --rest, --danger, --error, --success.
- Motion uses spring curves (--spring*); corners are scaled by --round.
Text must stay readable: contrast between text and surface at least 4.5:1 for --text and 3:1 for --muted.

OUTPUT FORMAT (reply with the JSON only, in one code block)
{
  "format": "agent-hub-skin",
  "version": 1,
  "name": "...",
  "author": "...",
  "light": { "<variable>": "<value>", ... },   // omit the whole key if the skin has no light mode
  "dark":  { "<variable>": "<value>", ... },   // omit the whole key if the skin has no dark mode
  "images": { "background": { "file": "background.webp", "opacity": 0.4, "fit": "cover", "blend": "normal" } }
}
Set only variables you want to change; everything else keeps the default of that mode. Use the same variables in
"light" and "dark" where the look should carry over.

ALLOWED VARIABLES AND VALUES
{{paste the table from section 4 of the skin sheet, or use the one printed by the hub under Settings > Appearance > Template}}

If the listed variables are not enough for what I asked, say so and describe what is missing. Do not invent variables and do not write CSS.
```

## 3b. Wenn die Möglichkeiten eines Skins nicht reichen
Der Hub ist Open Source. Wer mehr will, als die Variablen erlauben (andere Anordnung, neue Elemente, eigenes CSS), kann den Quellcode selbst ändern, auch mit Hilfe einer KI. Dieser Absatz steht in der README und am Ende der Skin-Vorlage, kurz und sachlich:

> **Hinweis:** Ein Skin ändert nur das Aussehen und ist geprüft. Eigene Änderungen am Quellcode sind möglich, liegen aber in deiner Verantwortung: Sie können die Sicherheit, die Trennung der Konten und Updates beeinträchtigen. Ein Update ersetzt den Code durch die signierte Version; eigene Änderungen gehen dabei verloren, außer du pflegst einen eigenen Fork. Änderungen am Code gehören nicht zum unterstützten Umfang. Mache vorher ein Backup und lasse fremden Code nie ungeprüft ein.

Die Vorlage in Abschnitt 3 bekommt am Ende dieselbe Zeile für die KI: „If the listed variables are not enough, say so and describe what is missing; do not invent variables or write CSS.“ So meldet die KI die Grenze, statt eine abgelehnte Datei zu erzeugen.

## 4. Variablen und Werte (Spezifikation)
Typen: **Farbe** = `#rgb`, `#rrggbb`, `#rrggbbaa`, `rgb(r,g,b)`, `rgba(r,g,b,a)`, `hsl(...)`, `hsla(...)` mit Zahlen im Bereich. **Länge** = Zahl mit `px`, `rem`, `em` oder `%` im genannten Bereich. **Zahl** = Dezimalzahl im Bereich. **Kurve** = `cubic-bezier(a,b,c,d)` mit a, c in 0–1 und b, d in −1–2. **Schatten** = bis zu 3 Schichten `[inset] x y blur spread farbe` mit Zahlen in px und einer Farbe. **Wort** = ein Wort aus der Liste.

| Name | Typ | Bereich / Liste | Wirkung | Stand |
|---|---|---|---|---|
| `--bg` | Farbe | – | Seitenhintergrund, Grundfarbe der Fenster | vorhanden |
| `--glass`, `--glass-border`, `--field` | Farbe | – | Füllung der Glasflächen, deren Rand, Füllung von Feldern | vorhanden |
| `--text`, `--muted`, `--accent`, `--on-accent` | Farbe | – | Text, leiser Text, Hauptfarbe, Text auf der Hauptfarbe | vorhanden |
| `--error`, `--danger`, `--on-danger`, `--success`, `--go`, `--on-go`, `--warn`, `--rest` | Farbe | – | Fehler, Löschen, Erfolg, „Annehmen“, Warnung, Ruhe | vorhanden |
| `--highlight`, `--shine` | Farbe | – | Lichtkante und Glanz auf Knöpfen und Leisten | vorhanden |
| `--shade`, `--shade-deep`, `--scrim` | Farbe | – | Schatten, tiefste Schatten, Abdunklung hinter Fenstern | vorhanden |
| `--shadow` | Schatten | 2 Schichten | Schatten der Glasflächen | vorhanden |
| `--inset` | Schatten | 1 Schicht, `inset` | eingedrücktes Aussehen von Feldern | vorhanden |
| `--orb-a`, `--orb-b`, `--orb-c` | Farbe | – | die drei Farbscheiben im Hintergrund | vorhanden |
| `--orb-opacity`, `--orb-c-opacity` | Zahl | 0–1 | Deckkraft der Scheiben | vorhanden |
| `--orb-blur` | Länge | 0–200 px | Weichheit der Scheiben | vorhanden |
| `--round` | Zahl | 0–2 | skaliert alle Rundungen (0 eckig) | vorhanden |
| `--frost` | Zahl | 0–2 | Stärke der Unschärfe hinter Glas (0 keine) | vorhanden |
| `--bw` | Länge | 0–4 px | Linienstärke von Rändern | vorhanden |
| `--spring`, `--spring-soft`, `--spring-hard`, `--ease-out` | Kurve | – | Bewegungskurven | vorhanden |
| `--space` | Länge | 6–12 px | Abstandseinheit | vorhanden |
| `--shape-button`, `--shape-card`, `--shape-field`, `--shape-pill` | Wort | `round soft square cut slant-left slant-right pill` | Grundform je Art von Element (der Hub setzt Rundung oder Schräge) | **neu** |
| `--glow` | Zahl | 0–2 | Stärke des Leuchtens von Hauptknopf und „Annehmen“ | **neu** |
| `--font` | Wort | `system rounded serif mono` | Schriftart der Oberfläche | **neu** |
| `--term-windows-bg`, `-fg`, `-cursor`, `-select` und `--term-windows-0` bis `-15` (ebenso `--term-macos-…`, `--term-linux-…`) | Farbe | – | Farben der Konsole eines Geräts nach dessen System: Hintergrund, Text, Cursor, Auswahl und die 16 ANSI-Farben in der üblichen Reihenfolge | vorhanden |
| `--font-term` | Schriftliste | Familienname aus `fonts` des Skins, danach Systemschriften | Schrift der Konsole (mitgeliefert: JetBrains Mono) | vorhanden, eigene Schriftdateien neu |
| `images.background` | Bild | siehe Filter | Hintergrundbild über den Farbscheiben (`opacity` 0–1, `fit` `cover` oder `tile`, `blend` `normal multiply screen overlay`) | **neu** |
| `images.logo` | Bild | PNG/WebP, höchstens 512 × 512 | eigenes Logo statt des mitgelieferten | **neu** |

„neu“ heißt: der Baustein muss diese Form erst aus einer Variable beziehen (NORMEN.md N-16); das passiert beim Bau des Skin-Imports, nicht davor.

## 5. Was beim Bau dazukommt (Reihenfolge)
1. Bausteine ziehen ihre Form, ihr Leuchten und ihre Schrift aus den neuen Variablen (`test_skin.py` verbietet feste Werte).
2. `web/app/skins.py`: Prüfung (Abschnitt 2), Tabelle `skins`, Dateien unter `/data/skins/<id>/`, Erzeugen des Stylesheets (`/skin/<id>.css`, aus geprüften Werten, `style-src 'self'`), Löschweg (Skin gelöscht → Nutzer fallen auf Standard zurück), Aufnahme in Backup und Export-Regeln.
3. Owner/Superadmin: Hochladen, Probe, Freigeben, Löschen (Verwaltung); Nutzer: Auswahl unter „Aussehen“ in den Kontoeinstellungen (`users.skin`), nur sichtbar, wenn mindestens ein Skin freigegeben ist.
4. Hell/Dunkel: der Schalter erscheint nur, wenn der gewählte Skin beide Arten hat (oder der Standard).
5. Die Vorlage aus Abschnitt 3 liegt als Datei im Repo; die Variablenliste darin erzeugt der Hub aus `skins.ALLOWED`, ein Test vergleicht beide.
6. Mitgelieferte Skins von Janis kommen im selben Format.
