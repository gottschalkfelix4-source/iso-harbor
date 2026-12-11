# ISO Harbor

[![CI](https://github.com/gottschalkfelix4-source/iso-harbor/actions/workflows/ci.yml/badge.svg)](https://github.com/gottschalkfelix4-source/iso-harbor/actions/workflows/ci.yml)
[![Publish container](https://github.com/gottschalkfelix4-source/iso-harbor/actions/workflows/publish.yml/badge.svg)](https://github.com/gottschalkfelix4-source/iso-harbor/actions/workflows/publish.yml)

**Ein Hafen für Betriebssysteme.** ISO Harbor ist ein selbst gehostetes Web-Portal, das
offizielle OS-Images beobachtet, neue Versionen automatisch spiegelt und geprüfte Dateien
zum Download anbietet.

Ähnlich wie [OS Tracker](https://github.com/decimus476/ostracker) arbeitet es mit den
offiziellen Download-Quellen der Projekte – aber als dauerhaft laufendes Web-Portal mit
Katalog, Admin-Oberfläche, Live-Protokoll und lokalem Mirror.

```
Offizielle Quellen ──► Resolver ──► SQLite ──► Download-Worker ──► SHA-256-Prüfung
                                                                    │
             Web-UI / JSON-API ◄── Katalog & Status ◄── /data/isos ◄┘
```

## Funktionen

- **23 Systeme ab Werk**: Ubuntu, Debian, Fedora, Linux Mint, Arch, Alpine, Kali, Tails,
  Qubes OS, Rocky Linux, AlmaLinux, die Ubuntu-Flavors Kubuntu, Xubuntu, Lubuntu,
  Ubuntu MATE und Ubuntu Studio, FreeBSD, OpenBSD, GhostBSD, Proxmox VE, SystemRescue,
  Rescuezilla und Windows (NT–11 als offizielle Links, Server/Enterprise-Evaluationen
  als direkte Microsoft-ISOs).
- **Automatische Versionserkennung** über Verzeichnis-Indizes, JSON-Feeds, Download-Seiten
  und die GitHub-API. Kein manuelles Nachpflegen von Versionsnummern.
- **Automatisches Spiegeln**: Ein System wird im Admin aktiviert, die gewünschte Edition,
  der Kanal und die Architektur gewählt – neue Versionen werden erkannt, heruntergeladen
  und geprüft. Alte Versionen bleiben je nach Einstellung erhalten.
- **SHA-256-Verifikation**: Die Prüfsumme wird aus der offiziellen Quelle gelesen und die
  Datei nach dem Download erneut gehasht. Ohne veröffentlichte Prüfsumme wird
  standardmäßig nicht automatisch gespiegelt.
- **Unterbrechungsfreie Downloads**: Part-Dateien werden fortgesetzt, Dateien erst nach
  erfolgreicher Prüfung freigegeben. Netzwerkfehler landen sichtbar im Protokoll.
- **Lokaler Mirror mit Range-Support**: Resume-fähige Auslieferung großer ISOs, inklusive
  `ETag`, `Content-Range` und `X-Checksum-SHA256`.
- **Sauberes Web-UI**: Katalogsuche, Kategorie-Filter, Systemdetails, Versionshistorie,
  Mirror-Übersicht, Live-Downloads und Admin-Steuerung. Dark/Light, responsiv, ohne
  Frontend-Build.
- **Kleine Abhängigkeiten**: FastAPI, Jinja2, httpx, SQLite. Kein Node, kein Redis, kein
  externer Dienst.

## Schnellstart (lokal)

Voraussetzungen: Python 3.11 oder neuer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Beim ersten Start wird ein Admin-Passwort erzeugt:

```bash
cat data/admin-password.txt
```

Danach `http://localhost:8080` öffnen, auf **Admin** gehen und ein System aktivieren
(„System verfolgen“ und „Neue Versionen automatisch laden“). Die neueste passende Datei
wird eingereiht und nach der Prüfung unter **Mirror** angeboten.

Der erste Katalog-Sync startet wenige Sekunden nach dem Hochfahren und sammelt nur
Metadaten. Heruntergeladen wird ausschließlich, was du freigibst.

Alternativ lässt sich das Passwort vorgeben:

```bash
ADMIN_PASSWORD='mein-geheimes-passwort' .venv/bin/uvicorn app.main:app --port 8080
```

Für dauerhafte Einstellungen `cp .env.example .env` und die Datei anpassen. ISO Harbor
liest sie beim Start; Docker Compose reicht die Variablen ebenfalls weiter.

### Docker

```bash
docker compose up -d --build
cat data/admin-password.txt
# oder: docker compose logs isoharbor | grep -A2 ADMIN
```

Das Portal läuft dann auf `http://localhost:8080`; Daten und Images liegen im Ordner
`./data`. Für den Betrieb hinter einem Reverse Proxy (Caddy, nginx, Traefik) die
`SECURE_COOKIES=true`-Variable setzen, sobald HTTPS aktiv ist.

Fertige Multi-Arch-Images werden von GitHub Actions nach GHCR veröffentlicht:

```bash
docker run -d --name iso-harbor \
  -p 8080:8080 \
  -v /pfad/zu/isoharbor:/data \
  -e PUID=1000 -e PGID=1000 \
  ghcr.io/gottschalkfelix4-source/iso-harbor:latest
```

### Unraid

**Template per Einzeiler installieren** (empfohlen, Unraid-verwalteter Container):

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | bash
```

Danach in Unraid: **Docker → Add Container → Template: iso-harbor** auswählen und
installieren. Das Template bleibt in der Unraid-UI verwaltbar.

**Container direkt per Einzeiler installieren** (ohne Template-UI):

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | bash
```

Der Installer lädt das Image, legt `/mnt/user/appdata/iso-harbor` an, ersetzt einen
vorhandenen Container gleichen Namens (Daten bleiben erhalten) und gibt das Admin-Passwort
aus. Anderer Port:

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | PORT=8090 bash
```

Reiner Docker-Befehl ohne Installer:

```bash
docker run -d --name iso-harbor --restart unless-stopped --init \
  -p 8080:8080 \
  -v /mnt/user/appdata/iso-harbor:/data \
  -e PUID=99 -e PGID=100 \
  ghcr.io/gottschalkfelix4-source/iso-harbor:latest
```

Ein fertiges Unraid-Template liegt unter [`unraid/iso-harbor.xml`](unraid/iso-harbor.xml).
Es konfiguriert PUID/PGID (`99/100`), den WebUI-Port `8080`, das Appdata-Verzeichnis
`/mnt/user/appdata/iso-harbor` und alle wichtigen Umgebungsvariablen. Das Template
verweist auf das öffentliche GHCR-Image (`ghcr.io/gottschalkfelix4-source/iso-harbor:latest`,
multi-arch amd64/arm64).

Manuell ohne Einzeiler:

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/iso-harbor.xml \
  https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/iso-harbor.xml
```

Danach **Docker → Add Container → Template: iso-harbor**. Nach dem Start das
Admin-Passwort lesen:

```bash
cat /mnt/user/appdata/iso-harbor/admin-password.txt
```

> Hinweis: In aktuellen Unraid-Versionen lädt **„Docker → Template Repositories“**
> keine Templates mehr. Der Weg ist der Einzeiler oben oder Community Applications.

### Community Applications (optional)

Das Repository ist für eine CA-Listung vorbereitet (`unraid/ca_profile.xml`). Für die
Aufnahme in **Apps**:

1. GitHub-Repo mit 2FA sichern.
2. Einen Support-Thread im Unraid-Forum anlegen; dann `<Support>` im Template und
   `<Forum>` in `unraid/ca_profile.xml` auf die Thread-URL setzen.
3. Das CA-Formular ausfüllen:
   `https://form.asana.com/?k=qtIUrf5ydiXvXzPI57BiJw&d=714739274360802`
4. Nach ca. 48 Stunden in **Apps → Statistics → Repositories** prüfen; CA liest
   Template-Änderungen danach alle 2 Stunden automatisch ein.

## Wie die Automatik funktioniert

1. **Metadaten sammeln.** Der Scheduler (standardmäßig alle 6 Stunden) fragt für jedes
   System die offiziellen Quellen ab und legt Releases in SQLite ab. Das ist günstig und
   passiert auch für nicht gespiegelte Systeme.
2. **Auswahl treffen.** Pro System gibt es Kanäle (stable/testing/rolling), Editionen
   (Desktop, Server, Live …) und Architekturen. Im Admin wird festgelegt, was verfolgt
   wird. Ohne Auswahl gilt der Standardkanal und die Hauptedition.
3. **Neueste Version laden.** Ist Auto-Mirror aktiv, wird pro Kanal/Edition/Architektur
   die neueste Version eingereiht. Download-Worker laden höchstens
   `DOWNLOAD_WORKERS` Dateien gleichzeitig.
4. **Prüfen.** Die SHA-256-Summe wird aus der offiziellen Checksummen-Datei gelesen (oder
   direkt aus dem Feed übernommen) und die Datei nach dem Download verifiziert. Bei
   Abweichung wird nichts übernommen.
5. **Aufbewahren.** `keep_versions` legt fest, wie viele alte Versionen pro Reihe lokal
   bleiben. Ältere Dateien werden nach erfolgreichem Download des Neuen entfernt.
6. **Ausliefern.** Fertige Dateien liegen unter `data/isos/` und werden über
   `/files/<id>` mit Range-Support bereitgestellt.

Unterbrochene Downloads werden beim nächsten Start fortgesetzt. Wird ein System
„entfolgt“, bleiben vorhandene Dateien erhalten.

### Ablage

```
data/
├── isoharbor.db          SQLite: Katalog, Zustand, Protokoll
├── admin-password.txt    Initialpasswort (falls nicht per ENV gesetzt)
├── session.key           Schlüssel für Admin-Sessions
└── isos/
    └── debian/
        └── stable/
            └── netinst/
                └── x86_64/
                    └── debian-13.8.0-amd64-netinst.iso
```

### Prüfsummen und Signaturen

ISO Harbor prüft **SHA-256-Prüfsummen**, sofern die Quelle eine veröffentlicht. Viele
Projekte signieren ihre Checksummen-Dateien zusätzlich mit GPG, signify oder OpenSSL;
diese kryptografische Signaturprüfung ist noch nicht implementiert. Die Web-UI behauptet
das auch nicht. Tails veröffentlicht nur Signaturen und keine SHA-256SUMS – deshalb ist
Auto-Mirror für Tails gesperrt; ein bewusster manueller Download ist mit Bestätigung
möglich. Microsoft veröffentlicht für die Evaluations-ISOs keine Prüfsummen; diese
Downloads werden gespiegelt, aber ausdrücklich als „ungeprüft“ angezeigt.

## Unterstützte Systeme

| System | Kategorie | Kanäle | Editionen (Auswahl) | Prüfsumme |
| --- | --- | --- | --- | --- |
| Ubuntu | Linux | stable | Desktop, Server | SHA256SUMS |
| Debian | Linux | stable, live | Netinstall, GNOME/KDE/Xfce Live | SHA256SUMS |
| Fedora | Linux | stable, testing | Workstation, KDE, Server, Silverblue | Feed / SHA-256 |
| Linux Mint | Linux | stable | Cinnamon, MATE, Xfce | sha256sum.txt |
| Arch Linux | Linux | rolling | Live-Installer | Feed / SHA-256 |
| Alpine Linux | Linux | stable | Standard, Virt, Xen | `.sha256` pro Datei |
| Kali Linux | Linux | rolling | Installer, Netinstall | SHA256SUMS |
| Tails | Linux | stable | USB-Image | nur GPG-Signatur |
| Qubes OS | Linux | stable | Installer | `.DIGESTS` |
| Rocky Linux | Linux | stable | Minimal, DVD, Boot | `.CHECKSUM` |
| AlmaLinux | Linux | stable | Minimal, DVD, Boot | `CHECKSUM` |
| Kubuntu | Linux | stable | Desktop | SHA256SUMS |
| Xubuntu | Linux | stable | Desktop | SHA256SUMS |
| Lubuntu | Linux | stable | Desktop | SHA256SUMS |
| Ubuntu MATE | Linux | stable | Desktop | SHA256SUMS |
| Ubuntu Studio | Linux | stable | Desktop, DVD | SHA256SUMS |
| FreeBSD | BSD | stable | disc1, Boot only, DVD, Memstick | `CHECKSUM.SHA256-*` |
| OpenBSD | BSD | stable | Installations-ISO | `SHA256.sig` (Hashzeile) |
| GhostBSD | BSD | stable | XFCE, Base | `.sha256` pro Datei |
| Proxmox VE | Appliance | stable | Installer-ISO | `.sha256` pro Datei |
| SystemRescue | Tool | stable | ISO | `.sha256` pro Datei |
| Rescuezilla | Tool | stable | Noble/Oracular/Questing/Resolute | GitHub-Digest |
| Windows | Windows | official | NT 3.1–11 (Links), Server 2016–2025 Eval, Enterprise 11 Eval | keine / Microsoft-CDN |

Derzeit sind die Definitionen auf **x86-64** ausgelegt. Das Datenmodell und die Resolver
kennen bereits ARM64, RISC-V und weitere Architekturen; weitere Einträge lassen sich per
JSON ergänzen.

### Windows

Microsoft stellt nur für einen Teil der Windows-Versionen direkte ISOs bereit:

- **Windows NT 3.1 bis 8.1**: keine offiziellen ISO-Downloads mehr. ISO Harbor listet die
  Versionen und verlinkt auf die offiziellen Microsoft-Lifecycle-/Download-Seiten.
- **Windows 10 und 11 (Consumer)**: offizielle Download-Seiten, aber die ISO-Links werden
  von Microsoft dynamisch erzeugt und laufen nach 24 Stunden ab. Deshalb nur Verlinkung,
  kein automatischer Mirror.
- **Windows Server 2016, 2019, 2022, 2025 Evaluation** und **Windows 11 Enterprise
  Evaluation (LTSC/26H2)**: direkte ISOs vom offiziellen Microsoft-CDN. Diese werden
  automatisch gespiegelt, wenn die Variante im Admin ausgewählt ist. Microsoft
  veröffentlicht dafür keine SHA-256-Prüfsumme; die Dateien werden als **ungeprüft**
  markiert.

Drittanbieter-Archive (WinWorld, Archive.org und ähnliche) werden bewusst nicht
automatisiert. Für ältere Windows-Versionen müssten rechtmäßig beschaffte ISOs außerhalb
von ISO Harbor bereitgestellt werden.

## Konfiguration

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `ISO_DATA_DIR` | `./data` | Datenbank, Passwort, Images |
| `PUID` / `PGID` | `1000` / `1000` | Besitzer der Dateien im Container (Unraid: `99` / `100`) |
| `ISO_CATALOG_DIR` | `./catalog/systems` | Systemdefinitionen |
| `ADMIN_PASSWORD` | automatisch | Admin-Passwort; sonst `data/admin-password.txt` |
| `SYNC_INTERVAL_HOURS` | `6` | Abstand der Quellenprüfung |
| `SYNC_ON_STARTUP` | `true` | Beim Start einmal synchronisieren |
| `SCHEDULER_ENABLED` | `true` | Hintergrund-Scheduler ein/aus |
| `DOWNLOAD_WORKERS` | `2` | Gleichzeitige Downloads |
| `MIN_FREE_GB` | `5` | Reserve, die nicht angetastet wird |
| `REQUIRE_CHECKSUM` | `true` | Ohne SHA-256 nicht automatisch spiegeln |
| `GITHUB_TOKEN` | – | Erhöht das GitHub-API-Limit (Rescuezilla) |
| `HTTP_TIMEOUT` | `45` | HTTP-Timeout in Sekunden |
| `SYNC_CONCURRENCY` | `3` | Parallel geprüfte Systeme |
| `SECURE_COOKIES` | `false` | Cookies nur über HTTPS |
| `PUBLIC_URL` | `http://localhost:8080` | Öffentliche Basis-URL |
| `ISO_USER_AGENT` | `ISO-Harbor/0.1 …` | User-Agent für Quellen |

Weitere Werte siehe [`.env.example`](.env.example).

## Bedienung

- **Katalog** – alle Systeme, Suche und Kategorien. Karten zeigen die neueste erkannte
  Version und ob sie schon im Mirror liegt.
- **Systemseite** – Kanäle/Editionen, neueste Version, SHA-256, offizieller Link,
  Mirror-Button und die komplette Versionshistorie.
- **Mirror** – alle lokal verfügbaren Dateien mit Größe, Prüfstatus und Download.
- **Aktivität** – laufende Downloads mit Fortschritt und das Ereignisprotokoll.
- **Admin** – Systeme verfolgen, Auto-Download, Kanäle/Editionen/Architekturen, Anzahl
  aufbewahrter Versionen, manuelle Syncs, fehlgeschlagene Downloads erneut versuchen.

Die Admin-Sitzung ist ein signiertes, HttpOnly-Cookie (7 Tage, SameSite=Lax). Das Portal
selbst kennt keine Benutzerverwaltung; es ist für den Betrieb durch eine Person oder ein
kleines Team gedacht.

## Eigene Systeme ergänzen

Jedes System ist eine JSON-Datei unter `catalog/systems/`. Für einfache Quellen reicht ein
Eintrag mit Verzeichnis-URL und Dateimustern – kein Python-Code nötig.

```json
{
  "id": "beispiel",
  "name": "Beispiel Linux",
  "category": "linux",
  "homepage": "https://example.org/download",
  "variants": [{"id": "desktop", "name": "Desktop", "main": true}],
  "arches": [{"id": "x86_64", "name": "x86-64"}],
  "channels": [{
    "id": "stable",
    "resolver": "flat_directory",
    "url": "https://download.example.org/iso/",
    "arch": "x86_64",
    "files": [{"variant": "desktop", "pattern": "^beispiel-(?P<version>[\\d.]+)-amd64\\.iso$"}],
    "checksums": ["SHA256SUMS"]
  }]
}
```

Prüfen und testen:

```bash
python -m app.catalog                    # Schema validieren
python scripts/probe.py beispiel         # Quelle abfragen, ohne zu speichern
python scripts/probe.py --all            # alle Quellen prüfen
```

Details zu Resolvern, Platzhaltern und Checksummen-Formaten stehen in
[`catalog/README.md`](catalog/README.md).

## API

- `GET /api/systems` – Katalog inklusive neuester Version
- `GET /api/systems/{id}` – Details und Versionsgruppen
- `GET /api/stats`, `/api/activity`, `/api/sync/status`
- `GET /healthz` – Healthcheck
- `GET /api/docs` – OpenAPI-Dokumentation

Admin-Endpunkte (`/api/admin/...`) benötigen das Admin-Cookie. Schreibende Aktionen sind
zusätzlich durch `SameSite=Lax` gegen fremde Formular-POSTs geschützt.

Dateien: `GET /files/{release_id}` mit `Range`, `HEAD`, `ETag` und
`X-Checksum-SHA256`.

## Betrieb & Sicherheit

- **Passwort ändern**: `ADMIN_PASSWORD` setzen oder `data/admin-password.txt` ersetzen.
  Das automatisch erzeugte Passwort wird beim ersten Start im Log ausgegeben.
- **HTTPS**: Das Portal hinter Caddy/nginx/Traefik betreiben und `SECURE_COOKIES=true`
  setzen. `--proxy-headers` ist im Docker-Startbefehl bereits aktiv.
- **Backup**: `data/isoharbor.db` und `data/isos/` sichern. Die Datenbank ist dank WAL
  auch im laufenden Betrieb kopierbar; für ein konsistentes Backup `.backup` von SQLite
  verwenden.
- **Speicherplatz**: ISOs sind groß. `MIN_FREE_GB` schützt vor volllaufenden Datenträgern;
  `keep_versions` begrenzt die Historie.
- **Nur offizielle Quellen**: ISO Harbor lädt ausschließlich von den in den Definitionen
  hinterlegten Projekt-Servern. Es werden keine Dritt-Mirrors oder Reseller verwendet.
- **Lizenzrecht**: Die Images bleiben unter der Lizenz des jeweiligen Projekts. Das
  Spiegeln ist bei den meisten freien Systemen ausdrücklich erlaubt, sollte aber vor dem
  öffentlichen Betrieb geprüft werden. Windows wird ausschließlich über offizielle
  Microsoft-Seiten bzw. Microsoft-CDN-Evaluations-ISOs eingebunden; macOS ist nicht
  enthalten, weil keine offiziellen frei weiterverteilbaren Images existieren.
- **Keine Signaturprüfung**: SHA-256 erkennt Übertragungsfehler und manipulierte
  Checksummen-Dateien nur, wenn der Hash selbst vertrauenswürdig ist. Für höchste
  Anforderungen GPG-/signify-Verifikation ergänzen (siehe Roadmap).

## Tests

```bash
.venv/bin/pip install pytest pytest-asyncio ruff
.venv/bin/pytest -q
.venv/bin/ruff check app tests
```

Die Tests decken Versionssortierung, alle Checksummen-Formate, Katalogvalidierung,
Resolver (mit Mock-HTTP), Datenbanklogik, Downloads inklusive Resume/Checksummenfehler,
Retention und das Web-UI ab.

## Roadmap

- GPG-/signify-/OpenSSL-Signaturprüfung der Checksummen-Dateien
- Weitere Systeme und Architekturen (ARM64, RISC-V) über Katalogdefinitions
- Benachrichtigungen (E-Mail, Webhook, Matrix) bei neuen Releases
- Mehrere Mirror-Ziele und S3-/WebDAV-Backends
- Optionale API-Tokens für Automatisierung
- Metriken für Prometheus und ein `/status`-Dashboard

## Danksagung

Die Idee, Release-Feeds zu beobachten und Images mit Prüfsummen zu archivieren, ist von
[OS Tracker](https://github.com/decimus476/ostracker) inspiriert. ISO Harbor ist eine
unabhängige Neuentwicklung als Web-Portal; der Katalog beschreibt ausschließlich
öffentlich dokumentierte, offizielle Download-Quellen.

## Lizenz

MIT – siehe [LICENSE](LICENSE). Die Images selbst stehen unter den Lizenzen der jeweiligen
Projekte.
