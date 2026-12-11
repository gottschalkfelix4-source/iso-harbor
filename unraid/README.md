# Unraid template

The template `iso-harbor.xml` installs ISO Harbor from the prebuilt container image
`ghcr.io/gottschalkfelix4-source/iso-harbor:latest`.

## Install

### Community Applications (recommended)

1. In Unraid open **Apps**.
2. Add this template URL under **Settings → Community Applications → Template Repositories**:

   ```
   https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/iso-harbor.xml
   ```

3. Search for **ISO Harbor** and install it.
4. Open the WebUI at `http://<unraid-ip>:8080`.

### Manual template

1. Download `iso-harbor.xml`.
2. On the Unraid **Docker** page choose **Add Container**.
3. Paste the XML into the template editor (or place it in
   `/boot/config/plugins/dockerMan/templates-user/`).
4. Adjust the port, appdata path and download workers if needed.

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

## Container image visibility

The GitHub Actions workflow publishes the image to GHCR. If the package is still private,
set it to public once in the package settings on GitHub:

**Profile → Packages → iso-harbor → Package settings → Change visibility → Public**

Unraid can then pull without registry credentials.
