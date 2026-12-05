# Agent-Hub

Selbst gehostetes Verwaltungstool für einen Raspberry Pi oder Linux-Server: Projekte als Kacheln, ein Kanban-Board, feste KI-Agenten-Rollen (Manager, Programmierer, Tester, Prüfer), Dateiablage und Geräte mit Konsole. Jeder Nutzer verbindet sein eigenes KI-Konto.

## Installieren

Auf dem Server:

```bash
curl -fsSL https://raw.githubusercontent.com/JanisWal/agent-hub/main/install.sh | sudo bash
```

**Voraussetzungen:** ein 64-Bit-Linux mit Debian oder Ubuntu (Raspberry Pi OS Lite, Debian, Ubuntu Server), mindestens 1 GB Arbeitsspeicher (empfohlen: 2 GB oder mehr; auf kleinen Servern hilft komprimierter Auslagerungsspeicher, der Installer sagt, ob er da ist) und 12 GB freier Platz. Docker richtet der Installer selbst ein, auch neben anderen Containern.

Vorher, auf einem Raspberry Pi: mit dem Raspberry Pi Imager „Raspberry Pi OS Lite (64-bit)“ schreiben, in den Einstellungen Benutzer, WLAN und SSH einschalten, dann `ssh benutzer@hostname.local`. Ohne `curl`: `sudo apt-get install -y curl`.

Am Ende nennt das Skript eine Adresse (`http://<IP>:8080`). Dort führt ein Assistent durch alles Weitere: Konto oder Backup einspielen, Erreichbarkeit von unterwegs (Cloudflare-Tunnel), Mail (Resend), Backup und KI. Jeder Schritt hat eine Anleitung zum Aufklappen.

## Lizenz

GNU Affero General Public License, Version 3 (AGPL-3.0), siehe `LICENSE`. Wer eine geänderte Fassung als Dienst im Netz anbietet, muss den Quellcode seiner Fassung den Nutzern zugänglich machen.

Mitgeliefert und unverändert: xterm.js mit zwei Zusätzen (MIT, `web/app/static/xterm-MIT.txt`) und die Schrift JetBrains Mono (SIL OFL 1.1, `web/app/static/jetbrains-mono-OFL.txt`).
