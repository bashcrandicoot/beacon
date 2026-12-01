# Changelog

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Round 13

- Fixed command-palette focus stealing after opening Settings, a sheet, or edit mode, and stopped padding around the palette from dismissing it. Palette search now also matches note bodies.
- The downloads widget shows "Unavailable" for configured services that fail, instead of looking unconfigured. Drive and downloads widget options now save from the editor.
- Raised the desktop header logo cap to 96px (mobile stays at 22px). Hardened drive-health snapshot reads (no symlinks, size cap), df mount paths with spaces, snapshot file mode, and LUKS/LVM deny mapping. Palette tests no longer hardcode machine paths.

## Round 12

- Tiles can show the same kind of service stats the previous Homepage dash used (Jellyfin library counts and now playing, Navidrome streams, Audiobookshelf, Seerr, Sonarr/Radarr/Lidarr, Prowlarr, Maintainerr, qBittorrent, SABnzbd, lifetime download totals, Jellystat, Portainer, Uptime Kuma, Scrutiny). Keys stay on the server.
- The process can listen on extra loopback ports via `BEACON_EXTRA_PORTS` so the dash can also be served on a familiar port (for example 3003) as well as the existing one.

## Round 11

- Added a drive-health widget fed by a read-only host collector (`smartctl -n standby` and `df`, never self-tests or writes) and a downloads widget that proxies SABnzbd, qBittorrent, Sonarr, Radarr and Lidarr with keys kept in the environment. Both are in the sample template with no secrets.



## Round 10

- Simplified Settings > Logo into one wrapping card: a preview, an Upload/URL control, a "Show logo instead of title" toggle, a size slider, and Remove. Light and dark variants, hide-mark and alignment sit under a collapsed More options disclosure, with no overlapping or absolutely positioned controls at 1440, 1024, 768 or 390.

## Round 9

- Unified search: the header bar and the command palette are the same search. Clicking the bar, pressing / or Ctrl+K opens the palette, which searches tiles, pages, notes, settings and actions, then falls back to a configurable web search. Removed the extra board and notes search bars and the duplicate mobile search button so every page has exactly one search entry. A search widget uses that same control.

## Round 8

- Closed the command palette on a backdrop or outside click or tap, on Escape, and on a tab or route change, and returned focus to the control that opened it.
- Dropped the comma from tab accessible names and put a space before each numeric badge so the visible text tokenizes as "Home 4" inside the accessible name (Lighthouse and axe label-content-name-mismatch). Bumped the service worker and asset queries to v18.

## Round 7

- Added hash-based PWA shortcuts for Library, Server, and Notes, plus padded maskable icons. Updated the service worker to v16 and cached the manifest and install icons for offline use.
- Started keyboard focus at the edit toolbar and made grip, remove, and size focus rings easier to see.
- Hid numeric tab badges from assistive technology while keeping the down count in each tab's accessible name. Raised mobile captions to 12px and kept toast positioning steady with reduced motion.
- Added a confirmation after successful configuration imports.

## Docs
- Refreshed README screenshots from the sample dashboard (no personal hosts).

## Round 6b

- Kept Settings section links on a single scrollable row with shorter Logo and Icons labels, 44px targets, and visible focus and selection.
- Used a neutral message for temporarily unavailable weather and kept the Offline and missing-location messages.
- Named the header wordmark for assistive technology and hid the header clock when the clock widget is visible.
- Bumped the PWA cache and asset queries to v15.

## Round 4b

- Balanced short desktop sections within the six-column grid and reduced the sample dashboard to four widgets to bring app tiles higher on phones.
- Refined widget summaries, edit controls, forms, tile alignment, theme surfaces and Settings navigation. Accent controls preview the resolved theme color or an explicitly selected color.
- Preserved widget options when saving their sheets, including a 24-hour clock. Header Logo Delete now saves an empty source, and a device setting can hide the mark beside a wordmark.
- Updated the PWA cache to v14. Branding images use network-first caching, and weather, system and RSS widgets show Offline while the offline banner is visible.

## Round 6a

- Weather fetches distinguish HTTP errors, retry 429/503 with exponential backoff from 30s (capped at 15 minutes), and log the status. Other failures still retry after 120s.
- Tests use generic `home.ts.net` and documentation IPv6 examples instead of a personal tailnet name.

## 1.0.0 — 2026-12-01

First release. The rounds below have the details.

- Dashboard with app tiles in sections, live health checks, and Home, Library, Server and Notes pages.
- Nine widgets: clock, weather, search, notes, status, system, bookmarks, iframe and RSS.
- In-browser editing by mouse, keyboard or touch, with undo, stale-save detection and automatic backups.
- Notes page for commands and snippets, with search, tags, one-tap copy and secret rejection.
- Six themes, wallpapers, a header logo and app icon branding.
- Command palette, keyboard shortcuts and an installable PWA.
- One Python process and plain YAML files: no database, build step or API keys. Runs in Docker (non-root, read-only file system) or directly.
- Write protection by Origin, custom header, hostname allowlist and Tailscale identity; strict CSP, SSRF-hardened feeds and validated uploads.
- YAML and JSON import and export, backup restore and a first-run welcome screen.

## Round 5a
- Claude's outside audit hit its usage limit mid-run; its proof-of-concept showed the nesting guard could be bypassed with `"]"` strings. Fixed by hand: the guard is now string-aware for JSON, and worker threads get an 8 MiB stack so C parsers (json, expat) raise instead of overflowing musl's small default thread stack. Regression test added.

## Round 3a

### Added

- DNS-rebinding guard: edits, and `canEdit` in `/api/me`, require a known hostname: `localhost`, `127.0.0.1`, `[::1]`, `*.ts.net`, `site.host`, or an entry of the new `BEACON_ALLOWED_HOSTS`. Reads are unaffected. **If you edit through a LAN name or address, add it to `BEACON_ALLOWED_HOSTS`.**
- `HEALTHCHECK` in the image. `compose.example.yaml` provides `host.docker.internal` and passes the optional variables through.
- README: bare-metal quick start, environment variables, the remaining configuration fields, and restore steps.

### Changed

- The base image is pinned to `python:3.12.12-alpine3.22`.
- `.gitignore` covers exports, `.env.*` and temporary files of interrupted saves.

### Fixed

- `.dockerignore` re-included whole directories, so private files in `config/` could be sent to the Docker builder (they were not copied into the image).
- README: update and uninstall commands used a `compose.yaml` that the quick start does not create; `127.0.0.1` health checks were said to reach the host under Docker; missing wordmarks were said to have a fallback image; `hour12: false` was listed as unsupported.
## Round 3b

- Cached the PWA shell, config and notes for offline use. Show a cached-data banner and mark service health unknown during an outage.
- Added hash links and browser history for the four tabs. First-run setup opens Home and can recover if setup already finished in another tab.
- Kept draft changes isolated from Cancel and stale saves. Cancelling the first tile form leaves no empty section, and keyboard resizing works in both directions.
- Fixed the import picker after a cancelled Notes import, preserved Settings after restore, and localized backup timestamps.
- Refreshed branding assets after upload or reset. Kept the device color scheme separate from the saved preset and allowed replacing a custom wallpaper URL.
- Ranked actionable palette results, made shortcut help available from edit mode and Settings, and added view-only shortcut feedback.
- Routed frontend copy through the translation dictionary, localized displayed dates and times, improved clipboard fallback, and made text truncation and widget expansion work at tablet widths.

## Round 2a

### Added

- Standard-library test suite in `tests/` (`python3 -m unittest discover -s tests -v`).

### Fixed

- YAML such as `!!int ''` no longer crashes startup or stops the reload thread. Duplicate keys, aliases and invalid values name their line and column.
- Secret detection covers PKCS#8 private keys, GitHub fine-grained tokens and hyphenated `sk-` keys, and no longer rejects long file or URL paths.
- Text containing Unicode line breaks survives saving and YAML export.
- An oversized configuration file can be replaced from the UI, and a file that could not be read is retried.
- While a file on disk is broken, its revision no longer authorizes a conditional save of older data.
- Rejected uploads deliver their 403, 404, 413 or 415 reply instead of resetting the connection.
- SVGs reject `image-set()` and `src()` and report unknown encodings. Icon files cannot repeat one image across entries.
- Outbound requests encode non-ASCII paths, omit the default HTTPS port from `Host`, skip unsupported address families, and share the deadline between addresses. Unexpected probe and edit errors are contained.
- README describes the plain-HTTP Origin rule.
## Round 2b

- Capped the mobile wordmark at 160×22px while retaining the 40px icon well and 44px header buttons.
- Applied standalone safe-area insets to the header and bottom bars, with scroll clearance for the final row and focused controls.
- Aligned section headers, grid spacing, and row heights to the mock. Service descriptions can use two lines on desktop.
- Made edit grips, remove badges, and widget size controls easier to identify, with labelled controls, a shorter jiggle, and a safe-area-aware Done bar.
- Increased secondary-text contrast across the dark themes, strengthened search borders and focus indicators, and included explicit status text alongside latency.
- Restored dialog focus to the opener or an appropriate fallback, and focused the saved tile after closing its editor.
- Updated live widgets within their existing cards, kept collapse buttons in place, and avoided repeating drag highlight writes.
- Lazy-loaded tile icons with intrinsic dimensions and asynchronous decoding.
- Added built-in image fallbacks for failed brand assets and limited the empty-board prompt to dashboards without tiles or widgets.
- Bumped the service worker cache and static asset URLs to v12.

## Round 1

### Added

- Design tokens in `www/tokens.css` and six themes: Night Sky (default), Daylight, Graphite, Aurora, Ember and Mono, with live previews in Settings.
- Header with logo slot, page navigation, weather, time, command palette, settings and edit buttons.
- Edit mode: sticky Done bar with theme swatches, Add tile cards, undo for removals, keyboard move/resize/remove, Escape to cancel, Cmd/Ctrl+Enter for Done, long-press on touch, and screen reader announcements.
- Phones: 2×1 and 2×2 widgets collapse to a 64px bar; the expanded set is remembered per device.
- Empty state with an Add tile button, and a persistent banner when the configuration file has an error.
- Viewers who cannot edit no longer see editing controls (`/api/me`).

### Changed

- The sidebar is replaced by header navigation. On desktop, Home shows every section; Library and Server filter.
- Board grid: 6 / 4 / 2 columns. Widget sizes are S = 1×1, M = 2×1, L = 2×2 (L was a full row).
- Old theme names are migrated on load: system, night → night-sky; light → daylight; oled → mono; nord → graphite; catppuccin → aurora; solarized → ember. Light mode always shows Daylight.
- The stock `site.background` (`icons/background.png`) now means the theme's own sky. Set `theme.wallpaper` to use the image.
- While the configuration file has an error, saving from the UI is blocked so the file is not overwritten; import and restore still work.
- "Start empty" opens the empty state instead of edit mode.
- `icons/app-icon.svg` is a generic pulse-ring mark.

### Fixed

- Done and Cancel were hidden while editing notes.
- Previewing a theme in Settings could be saved by a later, unrelated edit.
- Escape in the command palette no longer reaches edit mode.

## Audit (Codex)

- Unified write authorization, content-type checks, and request framing. An explicitly empty editor list disables writes. Setup initializes an unconfigured instance and preserves existing notes.
- Serialized setup, reload, and API writes. Config and note edits from the browser carry file revisions to catch stale saves. Restore uses validated backup names and bounded file reads.
- Restricted browser URLs to their supported schemes and paths, kept embeds in an opaque sandbox, and built CSP sources from validated HTTP(S) origins. Updated the service worker to cache a fixed list of static assets and retire older Beacon caches.
- Bounded request concurrency, outbound DNS and fetch duration, response sizes, and widget caching. RSS validates all resolved addresses and redirect hops, connects to a vetted address, and rejects DTDs, entities, and overly complex XML. Public feeds use the scheme’s default port. The service checker deduplicates URLs and supports up to 192 distinct checks.
- Enforced filename and media-type agreement for branding, added structured still-image checks, and restricted SVGs to static elements and local references. Branding is served with fixed MIME types, a sandbox CSP, and no-store caching.
- Restored Notes edit controls, fixed multiline note validation and ID collisions, reported data errors, and corrected widget editing, settings previews, navigation focus, accessible labels, and contrast tokens.
- Verified every JavaScript and Python file with syntax checks. Exercised routing, revisions, image and XML validation, path handling, and outbound policy with in-memory fixtures and mocked transport.

### Audit (Codex) — frontend port

- Ported URL validation, opaque iframe sandboxing, CSP policy reloads, and static-only caching to the redesigned dashboard.
- Added stale-save feedback with a reload option, server-driven setup, multiline note editing with Save and Cancel, and focus restoration for keyboard editing.
