# Unraid template

The template `iso-harbor.xml` installs ISO Harbor from the prebuilt container image
`ghcr.io/gottschalkfelix4-source/iso-harbor:latest`.

## Install

### Template repository (recommended)

1. In Unraid open **Docker → Template Repositories**.
2. Add this repository URL:

   ```
   https://github.com/gottschalkfelix4-source/iso-harbor
   ```

3. Save and switch back to **Docker → Add Container**.
4. Choose **ISO-Harbor** from the template dropdown.
5. Adjust port, appdata path and download workers if needed, then create the container.
6. Open the WebUI at `http://<unraid-ip>:8080`.

### Direct template XML

Download the XML from:

```
https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/iso-harbor.xml
```

Place it in `/boot/config/plugins/dockerMan/templates-user/` (or paste it into the
template editor on the Docker page), then create the container.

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
docker logs ISO-Harbor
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
