# Unraid template

The template `iso-harbor.xml` installs ISO Harbor from the prebuilt container image
`ghcr.io/gottschalkfelix4-source/iso-harbor:latest`.

## One-liner: template

Installs the template into `/boot/config/plugins/dockerMan/templates-user/`:

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | bash
```

Afterwards choose **Docker → Add Container → Template → iso-harbor** and click Apply.
This keeps the container managed by Unraid.

Optional: pin a release or change the target directory.

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | REF=v0.2.0 bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | TEMPLATE_DIR=/tmp/templates bash
```

## One-liner: container only

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | bash
```

The installer pulls the image, creates `/mnt/user/appdata/iso-harbor`, replaces an
existing container with the same name (the data directory is kept), and prints the
generated admin password. Use a different port with:

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | PORT=8090 bash
```

Optional settings can be exported before the pipe, for example:

```bash
SYNC_INTERVAL_HOURS=12 DOWNLOAD_WORKERS=4 \
  bash -c 'curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | bash'
```

The data directory is never deleted. For a customized existing installation, prefer the
Unraid template so port, paths and variables are preserved.

## Install

### One-liner: template

Installs the template into `/boot/config/plugins/dockerMan/templates-user/`:

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | bash
```

Afterwards choose **Docker → Add Container → Template → iso-harbor** and click Apply.
This keeps the container managed by Unraid.

Optional: pin a release or change the target directory.

```bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | REF=v0.2.0 bash
curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | TEMPLATE_DIR=/tmp/templates bash
```

### Manual wget

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/iso-harbor.xml \
  https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/iso-harbor.xml
```

Note: current Unraid releases no longer download templates from
**Docker → Template Repositories**; use the one-liner, the `wget` command above or
Community Applications.

## Defaults

| Setting | Value |
| --- | --- |
| WebUI port | `8080` |
| Appdata / database / images | `/mnt/user/appdata/iso-harbor` → `/data` |
| PUID / PGID | `99` / `100` |
| Sync interval | every 6 hours |
| Download workers | 2 |
| Minimum free space | 10 GB |
| Checksum required | yes |

## After the first start

The admin password is generated automatically. Read it from:

```bash
cat /mnt/user/appdata/iso-harbor/admin-password.txt
```

or from the container log:

```bash
docker logs iso-harbor
```

Then open the WebUI, go to **Admin**, follow a system and enable automatic mirroring.
The first metadata sync starts automatically a few seconds after the container starts;
no images are downloaded until a system is activated.

## Storage

Images are large. The template stores everything under
`/mnt/user/appdata/iso-harbor` by default. Change the **Appdata** path to a pool or array
share with enough free space. `MIN_FREE_GB` keeps the configured reserve untouched.

## Container image

The GitHub Actions workflow publishes a multi-arch image (amd64 and arm64) to
`ghcr.io/gottschalkfelix4-source/iso-harbor:latest`. The package is public and can be
pulled anonymously. If a pull ever fails with `unauthorized`, check the package visibility:

**Profile → Packages → iso-harbor → Package settings → Change visibility → Public**
