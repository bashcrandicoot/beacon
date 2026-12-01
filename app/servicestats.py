"""Tile-level service stats. Keys stay on the host; the browser only sees counts."""
from __future__ import annotations

import json
import os
import ssl
import urllib.parse
import urllib.request
from pathlib import Path

from downloads import TIMEOUT, _arr, _get, _json, _secret, _url, adult_enabled, _adult_name

# Public, documented types. Extra live-only types may be loaded from servicestats_local.
GENERIC = (
    "jellyfin", "navidrome", "audiobookshelf", "seerr",
    "sonarr", "radarr", "lidarr", "prowlarr", "maintainerr",
    "qbittorrent", "sabnzbd", "lifetime",
    "jellystat", "portainer", "uptimekuma", "scrutiny",
)


def _loopback_json(url, headers=None, data=None, method=None):
    """JSON GET/POST. For https://127.0.0.1, skip TLS verify (local Portainer)."""
    if url.startswith("https://127.0.0.1") or url.startswith("https://localhost"):
        headers = dict(headers or {})
        headers.setdefault("User-Agent", "Beacon")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        ctx = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
                if resp.status != 200:
                    return None
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            return None
    return _json(url, headers=headers, data=data, method=method)


def _n(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def fetch_jellyfin():
    key = _secret("JELLYFIN_API_KEY")
    base = _url("JELLYFIN", "http://127.0.0.1:8096")
    if not key:
        return {"error": "unconfigured"}
    headers = {"Authorization": f'MediaBrowser Token="{key}"', "User-Agent": "Beacon"}
    counts = _json(f"{base}/Items/Counts", headers=headers) or {}
    out = {
        "movies": _n(counts.get("MovieCount")),
        "series": _n(counts.get("SeriesCount")),
        "episodes": _n(counts.get("EpisodeCount")),
        "songs": _n(counts.get("SongCount") or counts.get("AlbumCount") and counts.get("SongCount")),
    }
    sessions = _json(f"{base}/Sessions", headers=headers)
    now = None
    if isinstance(sessions, list):
        for s in sessions:
            item = s.get("NowPlayingItem") if isinstance(s, dict) else None
            if not item:
                continue
            play = s.get("PlayState") or {}
            ticks = play.get("PositionTicks") or 0
            runtime = item.get("RunTimeTicks") or 0
            now = {
                "title": item.get("Name") or "Playing",
                "position": int(ticks // 10_000_000) if ticks else 0,
                "duration": int(runtime // 10_000_000) if runtime else 0,
            }
            break
    if now:
        out["nowPlaying"] = now
    if not counts and not now:
        return {"error": "unavailable"}
    return out


def fetch_navidrome():
    user = _secret("NAVIDROME_USER") or _secret("NAVIDROME_USERNAME")
    token = _secret("NAVIDROME_TOKEN")
    salt = _secret("NAVIDROME_SALT")
    base = _url("NAVIDROME", "http://127.0.0.1:4533")
    if not user or not token or not salt:
        return {"error": "unconfigured"}
    q = urllib.parse.urlencode({
        "u": user, "t": token, "s": salt, "v": "1.16.1", "c": "beacon", "f": "json",
    })
    data = _json(f"{base}/rest/getNowPlaying.view?{q}")
    playing = 0
    title = ""
    if isinstance(data, dict):
        sub = (data.get("subsonic-response") or {})
        np = sub.get("nowPlaying") or {}
        entries = np.get("entry") or []
        if isinstance(entries, dict):
            entries = [entries]
        if isinstance(entries, list):
            playing = len(entries)
            if entries:
                title = entries[0].get("title") or entries[0].get("album") or ""
    if playing:
        return {"streams": playing, "nowPlaying": {"title": title} if title else True}
    return {"streams": 0}


def fetch_audiobookshelf():
    key = _secret("AUDIOBOOKSHELF_API_KEY")
    base = _url("AUDIOBOOKSHELF", "http://127.0.0.1:13378")
    if not key:
        return {"error": "unconfigured"}
    headers = {"Authorization": f"Bearer {key}", "User-Agent": "Beacon"}
    data = _json(f"{base}/api/libraries", headers=headers)
    libs = (data or {}).get("libraries") if isinstance(data, dict) else data
    if not isinstance(libs, list):
        return {"error": "unavailable"}
    podcasts = books = 0
    pod_dur = book_dur = 0
    for lib in libs:
        if not isinstance(lib, dict):
            continue
        lid = lib.get("id")
        media = (lib.get("mediaType") or lib.get("type") or "").lower()
        stats = _json(f"{base}/api/libraries/{lid}/stats", headers=headers) or {}
        items = _n(stats.get("totalItems") or stats.get("items"))
        dur = _n(stats.get("totalDuration") or stats.get("duration"))
        if "podcast" in media:
            podcasts += items
            pod_dur += dur
        else:
            books += items
            book_dur += dur
    return {"podcasts": podcasts, "podcastDuration": pod_dur, "books": books, "bookDuration": book_dur}


def fetch_seerr():
    key = _secret("SEERR_API_KEY") or _secret("JELLYSEERR_API_KEY")
    base = _url("SEERR", "http://127.0.0.1:5055")
    if not key:
        return {"error": "unconfigured"}
    data = _json(f"{base}/api/v1/request/count", headers={"X-Api-Key": key, "User-Agent": "Beacon"})
    if not isinstance(data, dict):
        return {"error": "unavailable"}
    return {
        "pending": _n(data.get("pending")),
        "approved": _n(data.get("approved")),
        "completed": _n(data.get("available") if data.get("completed") is None else data.get("completed")),
    }


def fetch_sonarr():
    data = _arr("sonarr", "sonarr", 8989, "v3")
    if data.get("error"):
        return data
    key = _secret("SONARR_API_KEY")
    base = _url("SONARR", "http://127.0.0.1:8989")
    series = _json(f"{base}/api/v3/series", headers={"X-Api-Key": key, "User-Agent": "Beacon"})
    data["series"] = len(series) if isinstance(series, list) else 0
    return data


def fetch_radarr():
    data = _arr("radarr", "radarr", 7878, "v3")
    if data.get("error"):
        return data
    key = _secret("RADARR_API_KEY")
    base = _url("RADARR", "http://127.0.0.1:7878")
    movies = _json(f"{base}/api/v3/movie", headers={"X-Api-Key": key, "User-Agent": "Beacon"})
    data["movies"] = len(movies) if isinstance(movies, list) else 0
    return data


def fetch_lidarr():
    return _arr("lidarr", "lidarr", 8686, "v1")


def fetch_prowlarr():
    key = _secret("PROWLARR_API_KEY")
    base = _url("PROWLARR", "http://127.0.0.1:9696")
    if not key:
        return {"error": "unconfigured"}
    data = _json(f"{base}/api/v1/indexerstats", headers={"X-Api-Key": key, "User-Agent": "Beacon"})
    if not isinstance(data, dict):
        return {"error": "unavailable"}
    indexers = data.get("indexers") or []
    grabs = queries = fail_grabs = fail_queries = 0
    if isinstance(indexers, list):
        for row in indexers:
            if not isinstance(row, dict):
                continue
            grabs += _n(row.get("numberOfGrabs"))
            queries += _n(row.get("numberOfQueries"))
            fail_grabs += _n(row.get("numberOfFailedGrabs"))
            fail_queries += _n(row.get("numberOfFailedQueries"))
    else:
        grabs = _n(data.get("numberOfGrabs"))
        queries = _n(data.get("numberOfQueries"))
        fail_grabs = _n(data.get("numberOfFailedGrabs"))
        fail_queries = _n(data.get("numberOfFailedQueries"))
    return {"grabs": grabs, "queries": queries, "failGrabs": fail_grabs, "failQueries": fail_queries}


def fetch_maintainerr():
    key = _secret("MAINTAINERR_API_KEY")
    base = _url("MAINTAINERR", "http://127.0.0.1:6246")
    headers = {"User-Agent": "Beacon"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["X-Api-Key"] = key
    # Maintainerr often exposes unauthenticated local API under /api
    rows = _json(f"{base}/api/collections", headers=headers)
    if not isinstance(rows, list):
        rows = _json(f"{base}/api/rules", headers=headers)
    items = episodes = movies = reclaimable = 0
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            handled = _n(row.get("handledMediaAmount"))
            items += handled
            typ = str(row.get("type") or "").lower()
            if typ in ("movie", "movies"):
                movies += handled
            elif typ in ("episode", "episodes"):
                episodes += handled
            reclaimable += _n(row.get("reclaimable") or row.get("reclaimableSize"))
            # Current (not historical) reclaimable lives on active collection media.
            media = row.get("media") or []
            if isinstance(media, list):
                for m in media:
                    if isinstance(m, dict):
                        reclaimable += _n(m.get("size") or m.get("fileSize") or m.get("reclaimable"))
    return {"itemsHandled": items, "episodesHandled": episodes, "moviesHandled": movies, "reclaimable": reclaimable}


def fetch_qbittorrent():
    user = _secret("QBITTORRENT_USERNAME")
    password = _secret("QBITTORRENT_PASSWORD")
    base = _url("QBITTORRENT", "http://127.0.0.1:8081")
    if not user or not password:
        return {"error": "unconfigured"}
    login = urllib.parse.urlencode({"username": user, "password": password}).encode()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    try:
        opener.open(urllib.request.Request(f"{base}/api/v2/auth/login", data=login, method="POST",
                                           headers={"User-Agent": "Beacon"}), timeout=TIMEOUT)
        info = json.loads(opener.open(urllib.request.Request(f"{base}/api/v2/transfer/info",
                            headers={"User-Agent": "Beacon"}), timeout=TIMEOUT).read().decode())
        torrents = json.loads(opener.open(urllib.request.Request(f"{base}/api/v2/torrents/info",
                            headers={"User-Agent": "Beacon"}), timeout=TIMEOUT).read().decode())
        main = json.loads(opener.open(urllib.request.Request(f"{base}/api/v2/sync/maindata",
                            headers={"User-Agent": "Beacon"}), timeout=TIMEOUT).read().decode())
    except Exception:
        return {"error": "unavailable"}
    include_adult = adult_enabled()
    if not include_adult and isinstance(torrents, list):
        torrents = [t for t in torrents if not _adult_name(t.get("category"))]
    leech = seed = 0
    if isinstance(torrents, list):
        for t in torrents:
            state = (t.get("state") or "")
            if state in {"downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL", "checkingDL"}:
                leech += 1
            elif state in {"uploading", "forcedUP", "stalledUP", "checkingUP", "queuedUP", "stoppedUP", "pausedUP"}:
                seed += 1
    state = (main or {}).get("server_state") or {}
    return {
        "leech": leech,
        "seed": seed,
        "dl": _n((info or {}).get("dl_info_speed") or state.get("dl_info_speed")),
        "ul": _n((info or {}).get("up_info_speed") or state.get("up_info_speed")),
        "allTimeDl": _n(state.get("alltime_dl")),
        "allTimeUl": _n(state.get("alltime_ul")),
    }


def fetch_sabnzbd():
    key = _secret("SABNZBD_API_KEY")
    base = _url("SABNZBD", "http://127.0.0.1:8080")
    if not key:
        return {"error": "unconfigured"}
    queue = _json(f"{base}/api?mode=queue&output=json&apikey={urllib.parse.quote(key)}") or {}
    q = queue.get("queue") or queue
    stats = _json(f"{base}/api?mode=server_stats&output=json&apikey={urllib.parse.quote(key)}") or {}
    return {
        "rate": q.get("speed") or q.get("kbpersec") or "0",
        "queue": _n(q.get("noofslots") or q.get("noofslots_total") or (len(q.get("slots") or []) if isinstance(q.get("slots"), list) else 0)),
        "timeleft": q.get("timeleft") or "0:00:00",
        "allTime": _n(stats.get("total")),
        "today": _n(stats.get("day")),
    }


def fetch_lifetime():
    sab = fetch_sabnzbd()
    qbit = fetch_qbittorrent()
    out = {}
    if not sab.get("error"):
        out["sabAllTime"] = sab.get("allTime") or 0
        out["sabToday"] = sab.get("today") or 0
    else:
        out["sabError"] = sab.get("error")
    if not qbit.get("error"):
        out["qbitAllTimeDl"] = qbit.get("allTimeDl") or 0
        out["qbitAllTimeUl"] = qbit.get("allTimeUl") or 0
    else:
        out["qbitError"] = qbit.get("error")
    if "sabAllTime" not in out and "qbitAllTimeDl" not in out:
        return {"error": sab.get("error") or qbit.get("error") or "unavailable"}
    return out


def fetch_jellystat():
    key = _secret("JELLYSTAT_API_KEY")
    base = _url("JELLYSTAT", "http://127.0.0.1:3000")
    days = _n(os.environ.get("BEACON_JELLYSTAT_DAYS") or 30, 30)
    if not key:
        return {"error": "unconfigured"}
    headers = {"X-API-Token": key, "User-Agent": "Beacon"}
    data = _json(f"{base}/stats/getViewsByLibraryType?days={days}", headers=headers)
    if not isinstance(data, dict):
        return {"error": "unavailable"}
    return {
        "songs": _n(data.get("Audio")),
        "movies": _n(data.get("Movie")),
        "episodes": _n(data.get("Series")),
        "other": _n(data.get("Other")),
        "days": days,
    }


def fetch_portainer():
    key = _secret("PORTAINER_API_KEY")
    base = _url("PORTAINER", "https://127.0.0.1:9443")
    env = _n(os.environ.get("BEACON_PORTAINER_ENV") or 1, 1)
    if not key:
        return {"error": "unconfigured"}
    headers = {"X-API-Key": key, "User-Agent": "Beacon"}
    endpoints = _loopback_json(f"{base}/api/endpoints", headers=headers)
    eid = env
    if isinstance(endpoints, list) and endpoints:
        ids = [e.get("Id") for e in endpoints if isinstance(e, dict) and e.get("Id") is not None]
        if env not in ids and ids:
            eid = ids[0]
        elif env in ids:
            eid = env
    data = _loopback_json(f"{base}/api/endpoints/{eid}/docker/v1.41/containers/json?all=1", headers=headers)
    if not isinstance(data, list):
        data = _loopback_json(f"{base}/api/endpoints/{eid}/docker/containers?all=1", headers=headers)
    if not isinstance(data, list):
        return {"error": "unavailable"}
    running = stopped = 0
    for c in data:
        state = ""
        if isinstance(c, dict):
            raw = c.get("State")
            state = str(raw if isinstance(raw, str) else (raw or {}).get("Status") or raw or "").lower()
        if state == "running":
            running += 1
        else:
            stopped += 1
    return {"running": running, "stopped": stopped, "total": running + stopped}


def fetch_uptimekuma():
    base = _url("UPTIMEKUMA", "http://127.0.0.1:3001")
    slug = os.environ.get("BEACON_UPTIMEKUMA_SLUG") or "default"
    page = _json(f"{base}/api/status-page/{slug}") or {}
    beat = _json(f"{base}/api/status-page/heartbeat/{slug}") or {}
    # Fallback to unofficial API
    if not page and not beat:
        key = _secret("KUMA_API_KEY") or _secret("UPTIMEKUMA_API_KEY")
        if key:
            headers = {"Authorization": f"Bearer {key}", "User-Agent": "Beacon"}
            page = _json(f"{base}/api/status-page/{slug}", headers=headers) or page
            beat = _json(f"{base}/api/status-page/heartbeat/{slug}", headers=headers) or beat
    heartbeat = beat.get("heartbeatList") or beat.get("heartbeat") or {}
    up = down = 0
    uptime = None
    if isinstance(heartbeat, dict):
        for _id, rows in heartbeat.items():
            last = rows[-1] if isinstance(rows, list) and rows else None
            if isinstance(last, dict):
                status = last.get("status")
                if status == 1 or status is True or status == "up":
                    up += 1
                else:
                    down += 1
    elif isinstance(heartbeat, list):
        for last in heartbeat:
            if isinstance(last, dict):
                if last.get("status") == 1:
                    up += 1
                else:
                    down += 1
    # overall uptime from first monitor
    ulist = beat.get("uptimeList") or {}
    if isinstance(ulist, dict) and ulist:
        try:
            uptime = int(round(float(next(iter(ulist.values()))) * (100 if float(next(iter(ulist.values()))) <= 1 else 1)))
        except (StopIteration, TypeError, ValueError):
            uptime = None
    if up + down == 0 and not page:
        return {"error": "unavailable"}
    return {"sitesUp": up, "sitesDown": down, "uptime": uptime if uptime is not None else (100 if down == 0 and up else 0)}


def fetch_scrutiny():
    base = _url("SCRUTINY", "http://127.0.0.1:8083")
    data = _json(f"{base}/api/summary")
    if not isinstance(data, dict):
        return {"error": "unavailable"}
    payload = data.get("data") or data
    summary = payload.get("summary") if isinstance(payload, dict) else None
    passed = failed = unknown = 0
    rows = []
    if isinstance(summary, dict):
        rows = summary.values()
    elif isinstance(payload, dict) and "devices" in payload:
        rows = (payload.get("devices") or {}).values() if isinstance(payload.get("devices"), dict) else payload.get("devices")
    elif isinstance(summary, list):
        rows = summary
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        dev = row.get("device") if isinstance(row.get("device"), dict) else row
        status = dev.get("device_status")
        if status in (0, "0", "passed", "pass", True):
            passed += 1
        elif status in (2, "2", "failed", "fail", False):
            failed += 1
        else:
            unknown += 1
    return {"passed": passed, "failed": failed, "unknown": unknown}


FETCHERS = {
    "jellyfin": fetch_jellyfin,
    "navidrome": fetch_navidrome,
    "audiobookshelf": fetch_audiobookshelf,
    "seerr": fetch_seerr,
    "sonarr": fetch_sonarr,
    "radarr": fetch_radarr,
    "lidarr": fetch_lidarr,
    "prowlarr": fetch_prowlarr,
    "maintainerr": fetch_maintainerr,
    "qbittorrent": fetch_qbittorrent,
    "sabnzbd": fetch_sabnzbd,
    "lifetime": fetch_lifetime,
    "jellystat": fetch_jellystat,
    "portainer": fetch_portainer,
    "uptimekuma": fetch_uptimekuma,
    "scrutiny": fetch_scrutiny,
}


def collect(needed):
    """needed: mapping of tile id -> stats type name."""
    out = {}
    local = {}
    try:
        import servicestats_local
        local = getattr(servicestats_local, "FETCHERS", {})
    except ImportError:
        local = {}
    for tile_id, kind in (needed or {}).items():
        fn = FETCHERS.get(kind) or local.get(kind)
        if not fn:
            out[tile_id] = {"error": "unknown"}
            continue
        try:
            out[tile_id] = fn() or {"error": "unavailable"}
        except Exception:
            out[tile_id] = {"error": "unavailable"}
    return out
