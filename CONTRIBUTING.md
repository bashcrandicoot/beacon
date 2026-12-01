# Contributing

Thanks for helping. Beacon is intentionally small: a stdlib Python server (`app/`), PyYAML, and vanilla JS/CSS (`www/`) with no build step.

1. Fork, then run `docker compose -f compose.example.yaml up -d --build` (or `WWW="$PWD/www" BEACON_CONFIG_DIR="$PWD/config" python3 app/server.py`) and open http://127.0.0.1:4000.
2. Keep the strict CSP working: no inline scripts or `style=""` attributes, no `innerHTML` with user data.
3. Validate every new config field server-side in `app/configuration.py` (allowlist keys, reject secrets).
4. Check desktop (1440 px) and mobile (390 px), light and dark, keyboard only, and `prefers-reduced-motion`.
5. Run `python3 -m unittest discover -s tests -v`, and add tests for server changes.
6. Update `README.md` and `CHANGELOG.md`, then open a pull request describing what you tested.

Please don't include personal hostnames, tailnet names, IPs or credentials in issues, screenshots or commits.
