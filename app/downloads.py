"""Server-side download stats. API keys stay on the host; the browser only sees counts and speeds."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GENERIC = ("sabnzbd", "qbittorrent", "sonarr", "radarr", "lidarr")
ADULT_CATEGORY = ("adult", "xxx", "nsfw", "porn", "erotic")

TIMEOUT = 6


def _secret(name):
    """Read an API key or password from env or a file. Never log the value."""
    env = os.environ.get(f"BEACON_{name}") or os.environ.get(name)
    if env:
        return env.strip()
    path = os.environ.get(f"BEACON_{name}_FILE")
    if not path:
        root = os.environ.get("BEACON_SECRETS_DIR", "")
        if root:
            # conventional filenames in a secrets directory
            fname = {
                "SABNZBD_API_KEY": "sabnzbd_api_key",
                "QBITTORRENT_USERNAME": "qbittorrent_username",
                "QBITTORRENT_PASSWORD": "qbittorrent_password",
                "SONARR_API_KEY": "sonarr_api_key",
                "RADARR_API_KEY": "radarr_api_key",
                "LIDARR_API_KEY": "lidarr_api_key",
            }.get(name)
            if fname:
                path = str(Path(root) / fname)
            elif name:
                path = str(Path(root) / name.lower())
    if path:
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ""
    return ""


def _url(name, default):
    return (os.environ.get(f"BEACON_{name}_URL") or default).rstrip("/")


def adult_enabled():
    return os.environ.get("BEACON_DOWNLOADS_ADULT") == "1"


def _get(url, headers=None, data=None, method=None):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "Beacon")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            return resp.status, body, dict(resp.headers)
    except urllib.error.HTTPError as err:
        return err.code, err.read() if err.fp else b"", dict(err.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, b"", {}


def _json(url, headers=None, data=None, method=None):
    status, body, _ = _get(url, headers=headers, data=data, method=method)
    if status != 200 or not body:
        return None
    try:
        return json.loads(body.decode("utf-8", "replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _adult_name(name):
    n = (name or "").lower()
    return any(part in n for part in ADULT_CATEGORY)


def fetch_sabnzbd(include_adult):
    key = _secret("SABNZBD_API_KEY")
    base = _url("SABNZBD", "http://127.0.0.1:8080")
    if not key:
        return {"error": "unconfigured"}
    data = _json(f"{base}/api?mode=queue&output=json&apikey={urllib.parse.quote(key)}")
    if not data or not isinstance(data.get("queue"), dict):
        return {"error": "unavailable"}
    q = data["queue"]
    slots = q.get("slots") or []
    if not include_adult:
        slots = [s for s in slots if not _adult_name(s.get("cat") or s.get("category"))]
    # don't forward slot names
    speed = q.get("speed") or q.get("kbpersec") or "0"
    timeleft = q.get("timeleft") or ""
    return {
        "speed": str(speed),
        "queue": len(slots),
        "timeleft": str(timeleft) if slots else "",
    }


def fetch_qbittorrent(include_adult):
    user = _secret("QBITTORRENT_USERNAME")
    password = _secret("QBITTORRENT_PASSWORD")
    base = _url("QBITTORRENT", "http://127.0.0.1:8081")
    if not user or not password:
        return {"error": "unconfigured"}
    login = urllib.parse.urlencode({"username": user, "password": password}).encode()
    status, _, headers = _get(f"{base}/api/v2/auth/login", data=login, method="POST")
    # cookie may be in Set-Cookie; urllib may not store jar — send cookie manually
    cookie = ""
    # urlopen doesn't expose easily; use a short session via opener
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    try:
        req = urllib.request.Request(f"{base}/api/v2/auth/login", data=login, method="POST",
                                     headers={"User-Agent": "Beacon"})
        opener.open(req, timeout=TIMEOUT)
        info = json.loads(opener.open(urllib.request.Request(f"{base}/api/v2/transfer/info",
                            headers={"User-Agent": "Beacon"}), timeout=TIMEOUT).read().decode())
        torrents = json.loads(opener.open(urllib.request.Request(f"{base}/api/v2/torrents/info",
                            headers={"User-Agent": "Beacon"}), timeout=TIMEOUT).read().decode())
    except Exception:
        return {"error": "unavailable"}
    if not include_adult and isinstance(torrents, list):
        torrents = [t for t in torrents if not _adult_name(t.get("category"))]
    active = 0
    if isinstance(torrents, list):
        active = sum(1 for t in torrents if t.get("state") in {
            "downloading", "uploading", "forcedDL", "forcedUP", "metaDL", "forcedMetaDL",
            "checkingDL", "checkingUP", "moving", "stalledDL", "stalledUP"
        })
    dl = (info or {}).get("dl_info_speed") or 0
    ul = (info or {}).get("up_info_speed") or 0
    return {"dl": int(dl), "ul": int(ul), "active": int(active)}


def _arr(kind, prefix, default_port, version):
    key = _secret(f"{kind.upper()}_API_KEY")
    base = _url(kind.upper(), f"http://127.0.0.1:{default_port}")
    if not key:
        return {"error": "unconfigured"}
    headers = {"X-Api-Key": key, "User-Agent": "Beacon"}
    queue = _json(f"{base}/api/{version}/queue?page=1&pageSize=1", headers=headers) or {}
    total = queue.get("totalRecords")
    if total is None and isinstance(queue.get("records"), list):
        total = len(queue["records"])
    missing = _json(f"{base}/api/{version}/wanted/missing?page=1&pageSize=1", headers=headers) or {}
    wanted = missing.get("totalRecords")
    if wanted is None and isinstance(missing.get("records"), list):
        wanted = len(missing["records"])
    if total is None and wanted is None:
        return {"error": "unavailable"}
    return {"queue": int(total or 0), "wanted": int(wanted or 0), "missing": int(wanted or 0)}


def collect(show):
    include_adult = adult_enabled()
    wanted = [name for name in (show or GENERIC) if name in GENERIC]
    out = {}
    fetchers = {
        "sabnzbd": lambda: fetch_sabnzbd(include_adult),
        "qbittorrent": lambda: fetch_qbittorrent(include_adult),
        "sonarr": lambda: _arr("sonarr", "sonarr", 8989, "v3"),
        "radarr": lambda: _arr("radarr", "radarr", 7878, "v3"),
        "lidarr": lambda: _arr("lidarr", "lidarr", 8686, "v1"),
    }
    for name in wanted:
        fn = fetchers.get(name)
        if not fn:
            continue
        try:
            out[name] = fn()
        except Exception:
            out[name] = {"error": "unavailable"}
    if include_adult:
        try:
            import downloads_local
            out.update(downloads_local.collect())
        except ImportError:
            pass
        except Exception:
            pass
    return out
