# Beacon

A self-hosted homepage for your home server: live service health, editable widgets, six themes, a command palette and a notes page, as an installable PWA. One Python process, one YAML file, no database, no API keys.

## Screenshots

| Desktop (dark) | Desktop (light) |
| --- | --- |
| ![Desktop dark](docs/screenshots/desktop-dark.png) | ![Desktop light](docs/screenshots/desktop-light.png) |
| **Edit mode** | **Settings** |
| ![Edit mode](docs/screenshots/edit-mode.png) | ![Settings](docs/screenshots/settings.png) |
| **First run** | |
| ![First run](docs/screenshots/first-run.png) | |

<p><img src="docs/screenshots/iphone-dark.png" width="260" alt="iPhone dark"> <img src="docs/screenshots/iphone-edit.png" width="260" alt="iPhone edit"></p>

## Quick start: Docker

Needs Docker with Compose v2.

1. Click **Use this template** on GitHub to create your own repository, clone it to your server and `cd` into it.
2. Start the container:
   ```sh
   docker compose -f compose.example.yaml up -d --build
   ```
   It runs as UID 1000. If your user has another UID, run `sudo chown -R 1000:1000 config` first so that Beacon can save.
3. Open `http://127.0.0.1:4000` on the server. The welcome screen starts with the sample, an import or an empty dashboard. (Or copy `config/beacon.sample.yaml` to `config/beacon.yaml` yourself.)
4. Optionally publish it on your tailnet with Tailscale Serve:
   ```sh
   tailscale serve --bg --https=8443 http://127.0.0.1:4000
   ```
   Before sharing it, put `BEACON_EDITORS=you@example.com` in `.env` and repeat step 2.

To change ports or mounts, copy `compose.example.yaml` to `compose.yaml` (gitignored), edit that, and drop `-f compose.example.yaml` from the commands in this file.

**Health checks under Docker:** inside the container `127.0.0.1` is the container itself, so the sample's `http://127.0.0.1:…` checks show **Down**. Use `http://host.docker.internal:PORT/…` (set up by `compose.example.yaml`) or another address that the container can reach. A service that listens only on the host's `127.0.0.1` cannot be checked from the container.

## Quick start: bare metal

Needs Linux (the system widget reads `/proc`), Python 3.12 or newer, PyYAML and the system timezone data. From the repository folder:

```sh
python3 -m venv ~/.local/share/beacon-venv
. ~/.local/share/beacon-venv/bin/activate
pip install PyYAML==6.0.3
WWW="$PWD/www" BEACON_CONFIG_DIR="$PWD/config" python3 app/server.py
```

Open `http://127.0.0.1:4000`. The two variables are needed because the defaults are the container's paths. If your system's Python already has PyYAML, only the last command is needed.

## Environment variables

Beacon reads these at startup. With `compose.example.yaml`, set the editors, allowed hosts and RSS variables in `.env`, then run the `up` command again.

| Variable | Default | Meaning |
| --- | --- | --- |
| `BIND` | `127.0.0.1` | Listen address. `compose.example.yaml` uses `0.0.0.0` inside the container and publishes it on the host's `127.0.0.1` only. |
| `PORT` | `4000` | Listen port. |
| `BEACON_EDITORS` | unset | Comma-separated Tailscale logins that may edit. Unset: anyone who can reach the page. Set but empty: nobody. |
| `BEACON_ALLOWED_HOSTS` | unset | Comma-separated extra hostnames or IP addresses from which editing is allowed, such as `home.lan,192.168.1.20`. Exact names, no scheme or wildcard; ports are ignored. Always allowed: `localhost`, `127.0.0.1`, `[::1]`, names ending in `.ts.net`, and `site.host`. |
| `BEACON_RSS_ALLOW_PRIVATE` | unset | `1` allows RSS feeds on LAN addresses and custom ports. |
| `BEACON_CONFIG_DIR` | `/config` | Folder of `beacon.yaml`, `snippets.yaml`, `branding/` and `backups/`. Must be writable to save. |
| `WWW` | `/www` | Folder of the web files. |
| `BEACON_SAMPLE` | `beacon.sample.yaml` in the config folder (image: `/app/beacon.sample.yaml`) | Sample configuration for the welcome screen. |
| `BEACON_SNIPPETS_SAMPLE` | `snippets.sample.yaml` in the config folder (image: `/app/snippets.sample.yaml`) | Sample notes for the welcome screen. |

If the page has no editing controls, or a save fails with “Editing is not allowed from this hostname”, add the name in your address bar to `BEACON_ALLOWED_HOSTS` and restart Beacon.

## Install as an app

On iPhone, use Safari’s Share menu and choose **Add to Home Screen**. On desktop, use your browser’s PWA install action. A secure context (HTTPS or localhost) is required for service workers and clipboard support.

## Minimal config

```yaml
site:
  title: Home
  host: example.tailnet.ts.net   # replaces ${HOST}; editing is allowed from this name
sections:
- id: media
  name: Media
  items:
  - id: jellyfin
    name: Jellyfin
    href: http://${HOST}:8096
    check: http://host.docker.internal:8096/health   # optional; on bare metal use 127.0.0.1
```

Everything else (`theme`, `branding`, `widgets`, more sections) is optional; see the [full reference](#configuration-reference) and [`config/beacon.sample.yaml`](config/beacon.sample.yaml).

## Configuration Reference

`config/beacon.yaml` is the active configuration and `config/beacon.sample.yaml` is the sample. Files are limited to 512 KiB; unknown fields, duplicate keys and YAML aliases are rejected. IDs use lowercase letters, digits and hyphens (up to 64 characters, widgets 40). Sections and tiles share one set of IDs.

| Field | Meaning |
| --- | --- |
| `site.title` | Page title. Defaults to `Beacon`. |
| `site.host` | Hostname or IPv4 address, without scheme or port. Replaces `${HOST}` in URLs, and is a name from which editing is allowed. Empty by default. |
| `site.baseUrl` | Optional absolute HTTP(S) canonical URL for this homepage. |
| `site.accent` | Six-digit hex color, quoted in YAML. Defaults to `'#0A84FF'`. |
| `site.background` | Image under `icons/`. The default, `icons/background.png`, means the theme's own sky. |
| `site.weather` | Mapping, or `null` (default) for none. |
| `site.weather.lat`, `site.weather.lon` | Latitude and longitude in decimal degrees (required with `weather`). |
| `site.weather.place` | Display name for the location (required with `weather`). |
| `site.weather.units` | `celsius` (default) or `fahrenheit`. |
| `site.timezone` | IANA timezone such as `America/New_York`. |
| `site.disks` | List of up to 32 disks, each with a `label` and an absolute `path`. Under Docker it is the path inside the container, so mount the disk first. |
| `sections` | Ordered list of up to 64 sections. |
| `sections[].id`, `sections[].name` | Unique ID and display name (required). |
| `sections[].tab` | `home` (default), `library`, or `server`. |
| `sections[].style` | `cards` (default) for inset rows or `apps` for an icon grid. |
| `sections[].items` | Ordered list of up to 128 tiles. |
| `items[].id`, `items[].name` | Unique ID and display name (required). |
| `items[].desc` | Optional description. |
| `items[].href` | HTTP(S) link. Supports `${HOST}` placeholder. |
| `items[].icon` | Image path under `icons/`. |
| `items[].check` | Optional HTTP(S) health URL run from the server about every 30 seconds. Any reply below HTTP 500 counts as up. Supports `${HOST}`. Under Docker, `127.0.0.1` is the container; see the [quick start](#quick-start-docker). |
| `items[].external` | Boolean that labels an unchecked tile as **Web**. |
| `items[].copy` | Optional plain text copied to the clipboard when selected. |
| `items[].fill` | Optional boolean that removes padding inside the icon. |
| `widgets` | List of up to 24 [widgets](#widgets). If omitted: clock, system, and weather when `site.weather` is set. |
| `widgets[].id`, `widgets[].type` | Unique ID and widget type (required). |
| `widgets[].title` | Optional title, up to 60 characters. |
| `widgets[].size` | `s`, `m` (default) or `l`. |
| `widgets[].options` | Mapping that depends on the type; see [Widgets](#widgets). |
| `theme.preset` | `night-sky` (default), `daylight`, `graphite`, `aurora`, `ember` or `mono`. |
| `theme.mode` | `auto` (default), `light` or `dark`. |
| `theme.wallpaper` | Empty (default), an image under `icons/`, `brand:wallpaper` or an `https://` URL. |
| `theme.blur` | Boolean, default `true`. |
| `branding.logo.light`, `branding.logo.dark` | Empty (default; shows the title), an image under `icons/`, an uploaded image such as `brand:logo-light`, or an `https://` URL. |
| `branding.logo.height` | 16–96 pixels, default `32`. |
| `branding.logo.align` | `left` (default) or `center`. |

## Branding

Personal branding assets live in `config/branding/` (gitignored):
- `icon.svg`, `icon-192.png`, `icon-512.png`, `apple-touch-icon.png`, `favicon.ico`
- `wordmark-dark.svg`, `wordmark-light.svg`, `wordmark-dark.png`, `wordmark-light.png`
- `logo-light` and `logo-dark` as `.svg`, `.png` or `.webp`
- `wallpaper.png`, `wallpaper.jpg`, `wallpaper.webp`

All are served at `/brand/<name>`. Missing icons fall back to the bundled ones; any other missing file returns 404.

### Uploading & Resetting
In **Settings → Branding Icons**, upload an app icon (PNG, SVG or ICO) or wordmark (SVG or PNG), or choose **Reset** per item. Files can be up to 1 MiB, wallpapers (Settings → Appearance) up to 4 MiB.
- **Security checks**: Uploads must match their filename and media type. Beacon checks raster containers and dimensions and accepts still images only. SVG uploads accept static drawing elements, presentation attributes and local fragment references.
- **Storage**: Uploading an App Icon as PNG saves it to `icon-512.png`, `icon-192.png`, and `apple-touch-icon.png`. As SVG, it saves `icon.svg`; as ICO, `favicon.ico`. Resetting first backs up the file into `config/backups/branding/` (the last 20 per file). Uploading over a file replaces it without a backup.

## Notes Page (Snippets)

Stored in `config/snippets.yaml` (gitignored, backed up with `snippets-` prefix under `config/backups/`, keeping the last 20). Sample is provided in `config/snippets.sample.yaml`.

### Snippet Fields
- `id`: Unique lowercase alphanumeric/hyphen identifier.
- `title`: Short title.
- `tag`: Optional grouping tag (e.g. `ssh`, `docker`, `systemd`, `logs`, `tailscale`, `disk`, `system`).
- `body`: Text content / command (multi-line supported).
- `lang`: Optional syntax highlighting language hint (e.g. `bash`).

### UI Features
- Available via the "Notes" header entry (desktop) or 4th tab (iPhone).
- Includes a live search filter, tag chips, monospace code blocks, and a one-tap **Copy** button with toast notification.
- Edit mode supports adding, editing (via iOS sheet), deleting, and reordering snippets.

### Secret Rejection
To prevent accidental credential leaks, saving or importing snippets with secret-looking content is rejected with a 400 error. Forbidden patterns include:
- Password/passwd/pwd assignments (`password=...`)
- Tokens, secrets, or API keys (`token`, `secret`, `api_key`, `apikey`, `bearer ` followed by a value)
- Private keys (`-----BEGIN ... PRIVATE KEY-----`)
- AWS access keys (`AKIA[0-9A-Z]{16}`)
- GitHub tokens (`gh[pousr]_[A-Za-z0-9]{20,}`, `github_pat_…`)
- Slack tokens (`xox[abpr]-`)
- OpenAI and Anthropic keys (`sk-[A-Za-z0-9]{20,}`, `sk-proj-…`, `sk-ant-…`, `sk-svcacct-…`, `sk-admin-…`)
- Google AI keys (`AIza[0-9A-Za-z_-]{35}`)
- JWTs (`eyJ...\.eyJ...\.`)
- Long runs of 40 or more base64 or hex characters. Runs containing `/` (such as file and URL paths) are rejected only when they mix upper case, lower case and digits.
*(Plain words like `ssh` or `docker logs` pass successfully).*

## Widgets

Widgets live under `widgets:` in `config/beacon.yaml`, in display order. In **Edit** mode use **+ Widget** to open the picker, tap a widget to open its settings sheet, drag it (or use the arrow keys) to reorder, use the size button or Shift+Arrow to cycle **S → M → L**, and × or Delete to remove it (with Undo). **Done** saves everything with one `PUT /api/config`; **Cancel** discards.

```yaml
widgets:
- id: clock
  type: clock
  size: s            # s = 1×1, m = 2×1, l = 2×2
  options: {timezone: America/New_York, hour12: true, seconds: false}
- id: feed
  type: rss
  title: Hacker News
  size: m
  options: {url: https://hnrss.org/frontpage, limit: 5}
```

| Type | Options | Data source |
| --- | --- | --- |
| `clock` | `timezone`, `hour12` (`true`, `false` for 24-hour, omitted for the browser's default), `seconds` | browser |
| `weather` | `place`, `lat`, `lon`, `units` (blank = `site.weather`) | Open-Meteo via the server (no key), cached 30 min |
| `search` | `engine` (`duckduckgo`, `google`, `bing`, `startpage`, `kagi`, `custom`), `url` with `{q}` | opens a new tab |
| `notes` | `tag`, `ids`, `limit` (1–20) | your Notes page |
| `status` | `sections` (empty = all) | the health checks |
| `system` | `show`: `cpu`, `mem`, `load`, `disks`, `uptime` | `/proc` and `site.disks` |
| `drive` | `source` (default `/data/drive-health.json`) | Host collector JSON (see below) |
| `downloads` | `show`: `sabnzbd`, `qbittorrent`, `sonarr`, `radarr`, `lidarr` | Server-side proxy; API keys from env or `BEACON_SECRETS_DIR`, never from YAML or the browser |
| `bookmarks` | `links`: list of `{name, href}` | config |
| `iframe` | `url`, `height` (120–800) | sandboxed `<iframe>` with scripts and an opaque origin. Its origin is added to `frame-src` |
| `rss` | `url`, `limit` (1–20, default 6) | fetched by the server, cached 15 min |

Feed fetching is SSRF-hardened: only URLs saved in the config are fetched, every resolved address must be public and the port must match the scheme (80 for HTTP, 443 for HTTPS). Set `BEACON_RSS_ALLOW_PRIVATE=1` to allow LAN feeds and custom ports. Beacon connects to a vetted address and checks each redirect (max 3). Responses share an eight-second fetch budget, bodies are capped at 1 MiB, and XML declarations for DTDs and entities are rejected. Option keys that look like secrets (`token`, `password`, `apikey`, …) and secret-looking values are rejected on save.


The **drive** widget reads a JSON snapshot written on the host, not inside the container. A collector in `host/beacon-drive-health.py` runs `smartctl -n standby -j -a` and `df` every 12 minutes (see the example systemd units in `host/`). It never issues SMART self-tests, never writes to a disk, and skips any drive mounted under a denied prefix (`/run/media` and `/media` by default; add more with `BEACON_DRIVE_DENY`). Bind-mount the snapshot read-only at `/data/drive-health.json`. If a drive is already asleep, the collector leaves it that way and the widget shows `asleep`.

The **downloads** widget fetches SABnzbd (speed, queue, time left), qBittorrent (down/up speed and active count; typically reached through a VPN port such as Gluetun), and Sonarr, Radarr and Lidarr (queue, wanted, missing) from the server process. Put API keys and the qBittorrent login in the environment or in files under `BEACON_SECRETS_DIR` (`sabnzbd_api_key`, `qbittorrent_username`, `qbittorrent_password`, `sonarr_api_key`, `radarr_api_key`, `lidarr_api_key`). Optional `BEACON_SABNZBD_URL` and the same pattern for each service default to loopback ports. Keys are never written to YAML, never sent to the browser, and never accepted as widget option names.

Tiles may also set `stats:` to one of `jellyfin`, `navidrome`, `audiobookshelf`, `seerr`, `sonarr`, `radarr`, `lidarr`, `prowlarr`, `maintainerr`, `qbittorrent`, `sabnzbd`, `lifetime`, `jellystat`, `portainer`, `uptimekuma`, or `scrutiny`. Beacon fetches those figures on the server using the same secret-file convention (`jellyfin_api_key`, `navidrome_user` / `navidrome_token` / `navidrome_salt`, `audiobookshelf_api_key`, `seerr_api_key`, `prowlarr_api_key`, `jellystat_api_key`, `portainer_api_key`, and so on). No keys appear in YAML or in the browser. `lifetime` shows all-time SABnzbd and qBittorrent totals.


## Themes

Settings → **Appearance** has a live preview of every theme. The choice is saved in `theme:`; **This device** overrides light/dark for one browser only (stored in `localStorage`).

```yaml
theme:
  preset: night-sky  # night-sky | daylight | graphite | aurora | ember | mono
  mode: auto         # auto | light | dark; light always shows daylight, dark shows the preset
  wallpaper: ''      # '' | icons/file.png | brand:wallpaper (uploaded) | https://…
  blur: true
```

## Header logo

Settings → **Header Logo** takes an upload (SVG/PNG/WebP, 1 MiB, SVGs are checked for scripts and external references and served with a sandbox CSP) or an https URL, with separate light and dark versions, a height (16–96 px) and alignment. When set, the logo replaces the title text in the header; the title stays as the image's alt text and the browser tab title.

```yaml
branding:
  logo: {light: brand:logo-light, dark: brand:logo-dark, height: 32, align: left}
```

## Keyboard

| Keys | Action |
| --- | --- |
| ⌘K / Ctrl K | Command palette: apps, notes, pages, themes, actions |
| `/` | Focus the app search |
| `g` then `h` `l` `s` `n` | Go to Home, Library, Server, Notes |
| `e` | Edit mode |
| `,` | Settings |
| `t` | Cycle this device's light/dark |
| `?` | Show shortcuts |
| Edit mode: arrows / Shift+arrow / Delete / Enter | Move / resize / remove / open settings |
| Edit mode: Esc / ⌘ or Ctrl Enter | Cancel / Done |

## Update, back up, uninstall

- **Update:** `git pull && docker compose -f compose.example.yaml up -d --build`. On bare metal, `git pull` and restart `server.py`. Your configuration, notes, uploads and backups are gitignored and stay untouched. A repository made with **Use this template** has no link to the original, so `git pull` only gets your own commits: add the original with `git remote add upstream <url>`, then run `git pull --no-rebase --allow-unrelated-histories upstream main` instead and resolve any conflicts.
- **Back up:** Settings → **Export** (configuration) and Settings → **Notes** (export snippets), each as YAML or JSON. Exports do not include uploaded images, so copy the `config/` folder for a full backup. Every save also keeps the last 20 versions in `config/backups/`.
- **Restore:** Settings → **Backups** (configuration) or **Import**, or copy the `config/` folder back. To restore notes, import a `snippets-*.yaml` file from `config/backups/`.
- **Uninstall:** `docker compose -f compose.example.yaml down`, then `docker image rm beacon:local`, then delete the repository folder (this deletes `config/` too). On bare metal, stop the process and delete the folder and `~/.local/share/beacon-venv`. If you published it, run `tailscale serve --https=8443 off`.
- **Hand edits:** you can edit `config/beacon.yaml` and `config/snippets.yaml` directly; Beacon reloads them within a few seconds. **Every save from the UI rewrites the file: hand-written YAML comments and formatting are lost**, and omitted fields are written with their defaults. The previous file, comments included, is in `config/backups/` until 20 newer saves replace it. Exports contain no comments.

## Roadmap

- Docker container stats widget (needs a read-only socket proxy; deliberately not bundled)
- Custom pages beyond Home / Library / Server / Notes
- Per-widget refresh intervals and network throughput graph
- Translations beyond English (strings already live in `www/i18n.js`)
- 24-hour option in the clock sheet (`hour12: false` already works in YAML, but saving that clock's sheet removes it)
- Multi-user editing roles

## Edit Mode & Settings

- **Edit Mode**: Tap **Edit** to modify, reorder, or delete tiles and sections. **Done** saves via `PUT /api/config`; **Cancel** discards changes.
- **Settings**: Manage site options, branding previews, backup restoration (keeps the last 20 backups), and snippet/configuration export/import (`yaml` or `json`).

## API Reference

“Editor checks” are the [write rules](#security): custom header, Origin, hostname, content type and editor list.

| Method & Route | Description |
| --- | --- |
| `GET /api/config` | Returns current configuration JSON. |
| `PUT /api/config` | Saves full configuration (requires editor checks). |
| `GET /api/config/export?format=yaml\|json` | Exports configuration. |
| `POST /api/config/import` | Imports configuration (requires editor checks). |
| `GET /api/config/sample` | Returns sample configuration. |
| `GET /api/config/backups` | Lists configuration backup filenames. |
| `POST /api/config/restore` | Restores a backup by name (requires editor checks). |
| `GET /api/snippets` | Returns list of snippets. |
| `PUT /api/snippets` | Saves full list of snippets (requires editor checks). |
| `GET /api/snippets/export?format=yaml\|json` | Exports snippets. |
| `POST /api/snippets/import` | Imports snippets (requires editor checks). |
| `GET /api/status` | Returns live system status, checks, and weather. |
| `GET /api/me` | `{"canEdit": true/false, "needsSetup": true/false}`: whether the current viewer may edit from this hostname, and whether there is no configuration file yet. |
| `GET /api/widgets` | Cached weather and feed data for weather/RSS widgets. |
| `GET /api/icons` | Lists available local icon paths. |
| `GET /api/branding` | Lists existing branding file overrides. |
| `POST /api/branding/<name>` | Uploads/overrides branding asset (requires editor checks). |
| `DELETE /api/branding/<name>` | Resets/deletes branding override (requires editor checks). |
| `POST /api/setup` | First-run setup, `{"choice": "sample"}` or `{"choice": "empty"}` (requires editor checks; `409` if already configured). |
| `GET /brand/<name>` | Serves branding override or fallback. |
| `GET /manifest.webmanifest` | Dynamic PWA web manifest. |
| `GET /healthz` | Health check endpoint returning `ok` or status code `503`. |

Config and snippet responses carry an `ETag`. Sending it back as `If-Match` on `PUT`, import or restore returns `412` if the file has changed since. While a file on disk cannot be loaded, the API serves the last good copy with an `ETag` that never matches.

## Security

- **Tailnet-only**: Keep Beacon private by binding the server to loopback (`127.0.0.1:4000`) and publishing securely via Tailscale Serve (`tailscale serve --bg --https=8443 http://127.0.0.1:4000`).
- **Authorization**: Edit requests (`PUT`, `POST`, `DELETE`) require `X-Beacon-Edit: 1`, an Origin that exactly matches the request’s host and port (HTTPS, or plain HTTP for `tailscale serve --http`), the route’s content type, and (if `BEACON_EDITORS` is configured) a valid `Tailscale-User-Login` header matching an authorized editor.
- **Hostnames (DNS rebinding)**: Edit requests get a `403` unless the `Host` is `localhost`, `127.0.0.1` or `[::1]`, ends in `.ts.net`, equals `site.host`, or is listed in `BEACON_ALLOWED_HOSTS`. Ports are ignored. Reads work from any hostname.
- **Editors**: `BEACON_EDITORS` is a comma-separated list of Tailscale logins (e.g. `you@example.com`). When the variable is unset, anyone who can reach the page can edit. An explicitly empty value disables editing. Set the editor list before sharing the page on your tailnet.
- **Header trust**: Tailscale Serve replaces any client-sent `Tailscale-User-Login` header with the real identity, but a direct request to the loopback port could forge it. Keep the port bound to `127.0.0.1` and never expose it with Funnel or a public port.
- **Status checks**: Each configuration supports up to 192 distinct check URLs. Editors can configure checks for LAN services.
- **No secrets**: The config and notes are plain YAML readable by every viewer. Never store passwords, tokens or keys in them.
- **Local Overrides**: `compose.yaml` and `.env` are gitignored. Set `BEACON_EDITORS` and `BEACON_ALLOWED_HOSTS` in `.env`.

## Running tests

The tests need Python 3.12 or newer and PyYAML. They start real servers on ephemeral loopback ports with temporary config directories, and use no external network:

```sh
python3 -m unittest discover -s tests -v
```

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). Bundled service icons are the trademarks of their projects and are included only as examples; replace them with your own.
