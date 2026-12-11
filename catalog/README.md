# Katalogformat

Jedes System ist eine JSON-Datei in `catalog/systems/`. Der Dateiname muss der `id`
entsprechen. Beim Start validiert ISO Harbor alle Definitionen; Fehler verhindern den
Start mit einer klaren Meldung.

```bash
python -m app.catalog
python scripts/probe.py --all
```

## Gemeinsame Felder

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `id` | ja | Kleinbuchstaben, Ziffern, Bindestriche; entspricht dem Dateinamen |
| `name` | ja | Anzeigename |
| `category` | ja | `linux`, `windows`, `bsd`, `appliance` oder `tool` |
| `section` | nein | Kurze Einordnung, z. B. „Enterprise Linux“ |
| `description` | nein | Text für Karten und Detailseite |
| `homepage` | ja | Offizielle Download-/Projektseite |
| `color` | nein | Akzentfarbe als Hex, z. B. `#E95420` |
| `featured` | nein | Hebt das System im Katalog hervor |
| `variants` | ja | Editionen, siehe unten |
| `arches` | nein | Architekturen; Standard ist `x86_64` |
| `channels` | ja | Kanäle und Resolver |
| `notes` | nein | Hinweis im Admin-Bereich |

### Varianten

```json
"variants": [
  {"id": "desktop", "name": "Desktop", "main": true},
  {"id": "server", "name": "Server"}
]
```

- Genau eine Variante darf `main: true` sein. Fehlt sie, gilt die erste Variante.
- Jede Variante muss in mindestens einem Kanal ein Dateimuster besitzen.
- `description` ist optional.

### Architekturen

```json
"arches": [
  {"id": "x86_64", "name": "x86-64"},
  {"id": "aarch64", "name": "ARM64"}
]
```

Bekannte IDs: `x86_64`, `aarch64`, `riscv64`, `armhf`, `i686`, `ppc64le`, `s390x`.
Die Resolver normalisieren gängige Schreibweisen (`amd64`, `x86_64`, `arm64` …).

## Kanäle

```json
{
  "id": "stable",
  "name": "Stable",
  "default": true,
  "resolver": "flat_directory",
  "arch": "x86_64",
  "files": [
    {"variant": "desktop", "pattern": "^app-(?P<version>[\\d.]+)-amd64\\.iso$"}
  ],
  "checksums": ["SHA256SUMS"]
}
```

- `default: true` markiert den Standardkanal für Karten und Auto-Mirror. Höchstens einer.
- `arch` ist die Zielarchitektur des Kanals. Alternativ kann ein Dateimuster ein benanntes
  `arch`-Gruppenfeld enthalten.
- `files` enthält ein oder mehrere Muster. Sie werden mit `fullmatch` auf den Dateinamen
  angewendet.
- `checksums` ist eine Liste von Vorlagen für Prüfsummen-Dateien (siehe unten).

### Dateimuster und Versionen

Ein Muster sollte eine benannte Gruppe `version` enthalten:

```json
{"variant": "desktop", "pattern": "^ubuntu-(?P<version>[\\d.]+)-desktop-amd64\\.iso$"}
```

Bei `versioned_directory` kann die Version auch aus dem Verzeichnisnamen kommen:

```json
"version_from": "dir"
```

Dann reicht ein Muster ohne Versionsgruppe, z. B. `^install\\d+\\.iso$`. Mit
`version_from: "file"` (oder einer `version`-Gruppe im Muster) gewinnt die Datei.

`version_group` überschreibt den Gruppennamen, falls das Muster z. B. `fileversion` nutzt.

## Resolver

### `flat_directory`

Ein normales Apache/nginx-Verzeichnislisting; die Dateien liegen direkt in der URL.

```json
{
  "resolver": "flat_directory",
  "url": "https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/",
  "arch": "x86_64",
  "files": [
    {"variant": "netinst", "pattern": "^debian-(?P<version>\\d+\\.\\d+\\.\\d+)-amd64-netinst\\.iso$"}
  ],
  "checksums": ["SHA256SUMS"]
}
```

Unterstützt auch per-Datei-Prüfsummen: `"checksums": ["{filename}.sha256"]`.

### `versioned_directory`

Ein Index mit Versionsordnern; pro Version wird ein Unterordner geladen.

```json
{
  "resolver": "versioned_directory",
  "index_url": "https://dl-cdn.alpinelinux.org/alpine/",
  "version_pattern": "^v(?P<version>\\d+\\.\\d+)/$",
  "version_from": "file",
  "folder": "{version_dir}/releases/x86_64/",
  "max_versions": 3,
  "arch": "x86_64",
  "files": [
    {"variant": "standard", "pattern": "^alpine-standard-(?P<version>\\d+\\.\\d+\\.\\d+)-x86_64\\.iso$"}
  ],
  "checksums": ["{filename}.sha256"]
}
```

- `version_pattern` wird gegen den Verzeichnisnamen mit abschließendem `/` geprüft.
- `folder` wird relativ zur `index_url` aufgelöst. Verfügbare Platzhalter:
  `{version}`, `{version_dir}`, `{arch}`, `{arch_token}`.
- `max_versions` begrenzt die neuesten Versionsordner (sortiert nach Version, nicht nach
  Listenreihenfolge). Ohne Angabe werden alle passenden Ordner geladen.

### `page_links`

Für Projekte, die ihre Dateien auf einer normalen Download-Seite verlinken.

```json
{
  "resolver": "page_links",
  "url": "https://www.system-rescue.org/Download/",
  "allowed_domains": ["fastly-cdn.system-rescue.org"],
  "preferred_domains": ["fastly-cdn.system-rescue.org"],
  "checksum_from_links": true,
  "checksum_suffixes": [".sha256"],
  "arch": "x86_64",
  "files": [
    {"variant": "iso", "pattern": "^systemrescue-(?P<version>\\d+\\.\\d+)-amd64\\.iso$"}
  ],
  "checksums": []
}
```

- `allowed_domains` filtert Datei-Links (Host oder Subdomain).
- `preferred_domains` sortiert bevorzugte CDNs nach vorn, wenn mehrere Mirror verlinkt
  sind.
- `checksum_from_links` sucht auf derselben Seite einen Link mit
  `<dateiname><suffix>`, z. B. `.sha256`.

### `archlinux`

Nutzt den offiziellen JSON-Release-Feed inklusive SHA-256 und Größe.

```json
{
  "resolver": "archlinux",
  "feed": "https://archlinux.org/releng/releases/json/",
  "mirror": "https://geo.mirror.pkgbuild.com",
  "variant": "live",
  "arch": "x86_64",
  "files": [
    {"variant": "live", "pattern": "^archlinux-\\d{4}\\.\\d{2}\\.\\d{2}-x86_64\\.iso$"}
  ],
  "checksums": []
}
```

### `fedora`

Liest `https://fedoraproject.org/releases.json` und filtert nach stabilem bzw.
Test-Kanal. Dateiname, Größe und SHA-256 kommen direkt aus dem Feed.

```json
{
  "resolver": "fedora",
  "url": "https://fedoraproject.org/releases.json",
  "mode": "stable",
  "feed_arch": "x86_64",
  "arch": "x86_64",
  "files": [
    {"variant": "workstation", "pattern": "^Fedora-Workstation-Live-.*\\.x86_64\\.iso$"}
  ],
  "checksums": []
}
```

`mode: "testing"` nimmt Beta-/RC-Einträge aus `releases/test/` und ignoriert veraltete
Test-Einträge, deren Major-Version nicht neuer als der neueste stabile Major ist.

### `static`

Feste, redaktionell gepflegte Einträge. Nützlich für Systeme ohne maschinenlesbaren
Release-Feed, für reine Link-Einträge und für direkte Microsoft-CDN-ISOs.

```json
{
  "resolver": "static",
  "arch": "x86_64",
  "releases": [
    {
      "variant": "client",
      "version": "Windows 11",
      "sort_version": "11.0",
      "filename": "windows-11",
      "url": "https://www.microsoft.com/en-us/software-download/windows11",
      "downloadable": false
    },
    {
      "variant": "server-eval",
      "version": "2025",
      "sort_version": "2025",
      "filename": "SERVER_EVAL_x64FRE_en-us.iso",
      "url": "https://software-static.download.prss.microsoft.com/...iso",
      "size": 8152356864,
      "downloadable": true,
      "checksum_optional": true
    }
  ]
}
```

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `variant` | ja | Muss in `variants` definiert sein |
| `version` | ja | Anzeigename der Version |
| `sort_version` | nein | Technische Sortierversion, z. B. `6.1` für Windows 7 |
| `filename` | nein | Anzeigename; sonst aus der URL abgeleitet |
| `url` | ja | Offizielle Seite oder direkte Datei-URL |
| `size` | nein | Bekannte Dateigröße |
| `sha256` | nein | Nur setzen, wenn die Quelle eine Prüfsumme veröffentlicht |
| `released_at` | nein | ISO-Datum |
| `downloadable` | nein | `false` = nur offizieller Link, kein Mirror (Standard: `true`) |
| `checksum_optional` | nein | `true` = offizielle Quelle ohne SHA-256; Auto-Mirror erlaubt und als ungeprüft markiert |

`static`-Kanäle brauchen keine `files`-Muster. Für `downloadable: false` zeigt die
Oberfläche ausschließlich „Offizielle Seite“; die Datei wird nie heruntergeladen.

### `github_releases`

Liest GitHub-Releases über die API. Der Asset-Digest (`sha256:…`) wird direkt übernommen.

```json
{
  "resolver": "github_releases",
  "repo": "rescuezilla/rescuezilla",
  "arch": "x86_64",
  "files": [
    {"variant": "noble", "pattern": "^rescuezilla-(?P<version>[\\d.]+)-64bit\\.noble\\.iso$"}
  ],
  "checksums": []
}
```

- `skip_prereleases` ist standardmäßig `true`; mit `false` werden auch Pre-Releases
  berücksichtigt.
- Ohne `GITHUB_TOKEN` gilt das API-Limit von 60 Anfragen pro Stunde.
- Neue Editionsnamen (z. B. ein weiterer Ubuntu-Codename bei Rescuezilla) brauchen einen
  neuen `variants`-Eintrag und ein Dateimuster.

## Checksummen

`checksums` enthält Vorlagen relativ zum Verzeichnis der jeweiligen Datei:

| Platzhalter | Wert |
| --- | --- |
| `{filename}` | Vollständiger Dateiname |
| `{base}` | Dateiname ohne letzte Endung |
| `{version}` | Erkannte Version |
| `{version_dir}` | Roher Verzeichnisname |
| `{arch}` | Normalisierte Architektur |
| `{arch_token}` | Architekturtoken aus dem Dateinamen |

Beispiele:

```json
"checksums": ["SHA256SUMS"]
"checksums": ["sha256sum.txt"]
"checksums": ["{filename}.sha256"]
"checksums": ["{filename}.DIGESTS"]
"checksums": ["CHECKSUM.SHA256-FreeBSD-{version}-RELEASE-amd64"]
```

Der Parser versteht GNU- (`hash  datei`), BSD- (`SHA256 (datei) = hash`), einzelne
Hash-Dateien und PGP-clearsigned Dateien. Es wird ausschließlich SHA-256 verwendet.

## Ein neues System hinzufügen

1. Offizielle Download-Seite und die tatsächlichen Dateinamen prüfen.
2. JSON-Datei unter `catalog/systems/` anlegen; geeigneten Resolver wählen.
3. `python -m app.catalog` und `python scripts/probe.py <id>` ausführen.
4. Im Admin-Bereich aktivieren, einen Sync starten und den ersten Download beobachten.

Grundsätze:

- Nur offizielle Projekt-/Distributionsserver verwenden, keine Reseller oder
  Dritt-Mirrors, sofern sie nicht offiziell empfohlen sind.
- Keine Systeme ohne veröffentlichte Prüfsumme automatisch spiegeln.
- Bei neuen API-Formaten lieber einen kleinen Resolver ergänzen als HTML mit fragilen
  regulären Ausdrücken zu überdehnen.
