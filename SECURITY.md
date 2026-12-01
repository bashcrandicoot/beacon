# Security policy

Beacon is meant to run on a private network (for example a Tailscale tailnet) and never directly on the internet.

## Reporting a vulnerability

Please use GitHub's **Report a vulnerability** button (Security → Advisories) on this repository instead of opening a public issue. Include steps to reproduce, the commit or version, and the impact. You should get a reply within 7 days.

## Design notes

- The server binds to `127.0.0.1` by default (in Docker it binds inside the container and Compose publishes it on the host's `127.0.0.1` only); publish it with `tailscale serve`, not with Funnel or a public port.
- Write routes require exactly one `X-Beacon-Edit: 1`, an Origin that exactly matches the Host (plain HTTP is accepted because `tailscale serve --http` already encrypts tailnet traffic; do not expose Beacon on an untrusted network over plain HTTP), and the route’s content type. When `BEACON_EDITORS` is present, requests also require a single authorized `Tailscale-User-Login` supplied by Tailscale Serve. An explicitly empty editor list disables writes.
- DNS rebinding: a hostile page can point its own name at Beacon's address, which makes its Origin match the Host. Write routes, and `canEdit` in `/api/me`, therefore also require exactly one `Host` whose name (port ignored) is `localhost`, `127.0.0.1` or `[::1]`, ends in `.ts.net`, equals `site.host`, or is listed in `BEACON_ALLOWED_HOSTS` (exact names). Any other write gets a JSON `403`. Limits: reads are not restricted, so a rebinding page can still read the config and notes; every `.ts.net` name is accepted, not only your tailnet's; names added through `site.host` or the variable are trusted, so add only names whose DNS you control.
- The loopback listener trusts the proxy’s identity header. Restrict direct access to trusted local processes.
- Config and notes are readable by every viewer. Never store credentials in them.
- Uploaded SVGs accept static elements and local references only. Branding responses use a fixed image type, `nosniff`, a sandbox CSP and `Cache-Control: no-store`.
- RSS fetches connect to vetted public addresses on the scheme’s default port and revalidate redirects. `BEACON_RSS_ALLOW_PRIVATE=1` allows LAN feeds and custom ports. Editor-configured service health checks intentionally support LAN destinations.
- The service worker caches a fixed list of static assets. Each page load gets its configuration and CSP from the server.
