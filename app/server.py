#!/usr/bin/env python3
"""Static PWA, editable configuration and background status checks."""
import http.client
import ipaddress
import json
import os
import re
import signal
import socket
import ssl
import string
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.parsers import expat

import branding
import configuration as cfg
import drivehealth
import downloads
import servicestats

# musl (Alpine) gives threads a ~128 KiB stack; C parsers (json, expat) can overflow it on deep input.
threading.stack_size(8 << 20)

WWW = os.environ.get("WWW", "/www")
BIND = os.environ.get("BIND", "127.0.0.1")
PORT = int(os.environ.get("PORT", "4000"))
INTERVAL = 30
STALE = 150                 # /healthz fails if no check round finished in this long
WEATHER_EVERY = 900
WEATHER_MAX_AGE = 3 * 3600  # hide weather rather than show old numbers
WEATHER_RETRY_START = 30
WEATHER_RETRY_CAP = 900
RSS_ALLOW_PRIVATE = os.environ.get("BEACON_RSS_ALLOW_PRIVATE") == "1"
EDITORS = {login.strip() for login in os.environ.get("BEACON_EDITORS", "").split(",")
           if login.strip()}
REQUIRE_EDITOR = "BEACON_EDITORS" in os.environ


def host_name(authority):
    """The lower-case hostname of a Host value, without its port, or "" if it is malformed."""
    try:
        parts = cfg.web_parts("http://" + authority)
        if parts.netloc != authority:        # a path, query or fragment followed the host
            return ""
        name = parts.hostname.lower()
        return ipaddress.IPv6Address(name).compressed if ":" in name else name
    except ValueError:
        return ""


def parse_hosts(raw):
    names = set()
    for entry in filter(None, (part.strip() for part in raw.split(","))):
        # Accept a bare IPv6 address as well as the bracketed form used in URLs.
        name = host_name(f"[{entry}]" if entry.count(":") > 1 and entry[0] != "[" else entry)
        if name:
            names.add(name)
        else:
            print("Ignored an invalid BEACON_ALLOWED_HOSTS entry: use exact hostnames.", file=sys.stderr)
    return names


ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"} | parse_hosts(os.environ.get("BEACON_ALLOWED_HOSTS", ""))
SAMPLE = Path(os.environ.get("BEACON_SAMPLE", str(cfg.DIRECTORY / "beacon.sample.yaml")))
SNIPPETS_SAMPLE = Path(os.environ.get("BEACON_SNIPPETS_SAMPLE", str(cfg.DIRECTORY / "snippets.sample.yaml")))


TLS = ssl.create_default_context()
LOCAL_CTX = ssl.create_default_context()
LOCAL_CTX.check_hostname = False
LOCAL_CTX.verify_mode = ssl.CERT_NONE
DNS_SLOTS = threading.BoundedSemaphore(24)


def remaining(deadline):
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise TimeoutError("Request deadline exceeded.")
    return timeout


def resolve_addresses(host, port, deadline):
    # getaddrinfo has no timeout. Bound the number of outstanding OS lookups.
    if not DNS_SLOTS.acquire(timeout=remaining(deadline)):
        raise TimeoutError("DNS lookup capacity exceeded.")
    result = Future()

    def lookup():
        try:
            result.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError) as e:
            result.set_exception(e)
        finally:
            DNS_SLOTS.release()

    try:
        threading.Thread(target=lookup, daemon=True).start()
    except RuntimeError:
        DNS_SLOTS.release()
        raise
    return result.result(timeout=remaining(deadline))


def shutdown_socket(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


@contextmanager
def fetch_response(url, deadline, *, rss=False, local_tls=False):
    parsed = cfg.web_parts(url)
    host = parsed.hostname
    default_port = 443 if parsed.scheme == "https" else 80
    port = parsed.port if parsed.port is not None else default_port
    if not port or (rss and not RSS_ALLOW_PRIVATE and port != default_port):
        raise PermissionError("Port blocked.")

    addresses = resolve_addresses(host, port, deadline)
    if not addresses or (rss and not all(vet_ip(a[4][0]) for a in addresses)):
        raise PermissionError("Address blocked.")
    # Connect directly to a vetted socket address, with no second DNS lookup.
    for index, (family, kind, proto, _, address) in enumerate(addresses):
        try:
            raw = socket.socket(family, kind, proto)
        except OSError:          # e.g. an AAAA record on a host without IPv6
            continue
        with raw:
            # Share the time left so one dead address cannot use up the whole deadline.
            raw.settimeout(remaining(deadline) / (len(addresses) - index))
            try:
                raw.connect(address)
            except OSError:
                continue
            raw.settimeout(remaining(deadline))
            with raw.dup() as watchdog:
                timer = threading.Timer(remaining(deadline), shutdown_socket, (watchdog,))
                timer.daemon = True
                timer.start()
                conn = http.client.HTTPConnection(host, port, timeout=remaining(deadline))
                conn.default_port = default_port     # no ":443" in the Host header
                try:
                    if parsed.scheme == "https":
                        context = LOCAL_CTX if local_tls and host == "127.0.0.1" else TLS
                        conn.sock = context.wrap_socket(raw, server_hostname=host)
                    else:
                        conn.sock = raw
                    path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
                    path = urllib.parse.quote(path, safe=string.punctuation)
                    conn.request("GET", path, headers={"User-Agent": "beacon/2", "Connection": "close"})
                    with conn.getresponse() as response:
                        yield response
                    return
                finally:
                    timer.cancel()
                    conn.close()
    raise OSError("Could not connect.")


def file_stamp(path):
    try:
        stat = path.stat()
        return stat.st_ino, stat.st_size, stat.st_mtime_ns
    except FileNotFoundError:
        return None


def etag(stamp):
    return '"' + ("missing" if stamp is None else "-".join(format(n, "x") for n in stamp)) + '"'


class EditConflict(Exception):
    pass


stamp = s_stamp = None
config, snippets = cfg.validate({}), []
config_error = snippets_error = ""
config_unread = snippets_unread = False    # an I/O error left the file unread; try again
try:
    stamp = file_stamp(cfg.CONFIG)
    if stamp:
        config = cfg.decode(cfg.read_limited(cfg.CONFIG))
except (OSError, ValueError) as e:
    config_error, config_unread = str(e), isinstance(e, OSError)
try:
    s_stamp = file_stamp(cfg.SNIPPETS)
    if s_stamp:
        snippets = cfg.decode_snippets(cfg.read_limited(cfg.SNIPPETS))
except (OSError, ValueError) as e:
    snippets_error, snippets_unread = str(e), isinstance(e, OSError)
lock = threading.Lock()
edit_lock = threading.Lock()
status_changed = threading.Event()
weather_changed = threading.Event()
state = {"status": {}, "checked": 0, "sys": None, "weather": None, "weather_t": 0}
last_round = time.monotonic()


def get_csp(cfg_data):
    def origin(raw):
        try:
            p = cfg.web_parts(raw.replace("${HOST}", cfg_data["site"]["host"]))
        except ValueError:
            return ""
        host = p.hostname
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        default = 443 if p.scheme == "https" else 80
        return f"{p.scheme}://{host}" + (f":{p.port}" if p.port not in (None, default) else "")

    logo = cfg_data["branding"]["logo"]
    images = {origin(raw) for raw in (cfg_data["theme"]["wallpaper"], logo["light"], logo["dark"])}
    frames = {origin(w["options"]["url"]) for w in cfg_data["widgets"] if w["type"] == "iframe"}
    img_src_extra = "".join(" " + source for source in sorted(images - {""}))
    frame_src_val = " ".join(sorted(frames - {""})) or "'none'"

    return (f"default-src 'self'; object-src 'none'; base-uri 'none'; "
            f"form-action 'none'; frame-ancestors 'none'; "
            f"img-src 'self'{img_src_extra}; "
            f"frame-src {frame_src_val}; "
            f"connect-src 'self'; style-src 'self'; script-src 'self'")


def apply_config(data):
    global config, widget_data
    with lock:
        old_site = config["site"]
        config = data
        widget_data = {}
        state["status"], state["checked"] = {}, 0
        if old_site["disks"] != data["site"]["disks"]:
            state["sys"] = None
        status_changed.set()
        widgets_changed.set()
        if any(old_site[k] != data["site"][k] for k in ("weather", "timezone")):
            state["weather"], state["weather_t"] = None, 0
            weather_changed.set()


def update_config(data):
    global stamp, config_error, config_unread
    stamp = cfg.save(data)
    config_error, config_unread = "", False
    apply_config(data)


def update_snippets(data):
    global s_stamp, snippets, snippets_error, snippets_unread
    s_stamp = cfg.save(data, cfg.SNIPPETS, cfg.SNIPPET_BACKUP_NAME, "snippets-")
    snippets_error, snippets_unread = "", False
    with lock:
        snippets = data


def config_loop():
    while True:
        time.sleep(2)
        reload_files()


def reload_files():
    global stamp, s_stamp, snippets, config_error, snippets_error, config_unread, snippets_unread
    with edit_lock:
        try:
            current = file_stamp(cfg.CONFIG)
            if current != stamp or config_unread:
                stamp = current
                apply_config(cfg.decode(cfg.read_limited(cfg.CONFIG)) if current else cfg.validate({}))
                config_error, config_unread = "", False
        except (OSError, ValueError) as e:
            config_error, config_unread = str(e), isinstance(e, OSError)
        try:
            current = file_stamp(cfg.SNIPPETS)
            if current != s_stamp or snippets_unread:
                s_stamp = current
                data = cfg.decode_snippets(cfg.read_limited(cfg.SNIPPETS)) if current else []
                with lock:
                    snippets = data
                snippets_error, snippets_unread = "", False
        except (OSError, ValueError) as e:
            snippets_error, snippets_unread = str(e), isinstance(e, OSError)


def probe_once(url):
    t = time.monotonic()
    try:
        with fetch_response(url, t + 4, local_tls=True) as response:
            code = response.status
    except Exception:        # anything escaping here would end the status thread
        return {"up": False, "code": 0, "ms": None}
    return {"up": code < 500, "code": code, "ms": round((time.monotonic() - t) * 1000)}


def probe(url):
    r = probe_once(url)
    if not r["up"]:          # one retry so a single blip doesn't flash "Down"
        time.sleep(1)
        r = probe_once(url)
    return r


def read(path):
    with open(path) as f:
        return f.read()


def cpu_times():
    v = [int(x) for x in read("/proc/stat").split("\n", 1)[0].split()[1:9]]
    return sum(v), v[3] + v[4]


def sysinfo(prev, cur, disks_config):
    dt, di = cur[0] - prev[0], cur[1] - prev[1]
    cpu = max(0, min(100, round(100 * (1 - di / dt)))) if dt > 0 else None
    mem = {}
    for line in read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        mem[k] = int(v.split()[0])
    uptime = 0
    try:
        uptime = float(read("/proc/uptime").split()[0])
    except Exception:
        pass
    disks = []
    for disk in disks_config:
        label, path = disk["label"], disk["path"]
        try:
            s = os.statvfs(path)
            disks.append({"label": label,
                          "used": round(100 * (1 - s.f_bavail / s.f_blocks)),
                          "freeGB": round(s.f_bavail * s.f_frsize / 1e9)})
        except (OSError, ZeroDivisionError):
            pass
    return {"cpu": cpu, "mem": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"])),
            "memGB": round(mem["MemTotal"] / 1048576), "disks": disks,
            "load": read("/proc/loadavg").split()[0], "uptime": round(uptime)}


def status_loop():
    global last_round
    prev = None
    with ThreadPoolExecutor(16) as ex:
        while True:
            started = time.monotonic()
            with lock:
                status_changed.clear()
                current = config
            site = current["site"]
            checks = {i["id"]: i["check"].replace("${HOST}", site["host"])
                      for sec in current["sections"] for i in sec["items"] if "check" in i}
            try:
                cur = cpu_times()
                info = sysinfo(prev or cur, cur, site["disks"])
                prev = cur
            except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError):
                info = None
            urls = list(dict.fromkeys(checks.values()))
            results = dict(zip(urls, ex.map(probe, urls)))
            with lock:
                if current is config:
                    state.update(sys=info, status={key: results[url] for key, url in checks.items()},
                                 checked=int(time.time()))
            last_round = time.monotonic()
            status_changed.wait(max(5, INTERVAL - (time.monotonic() - started)))


def weather_retry_wait(error, failures):
    """Seconds to wait after a failed weather fetch. 429/503 back off from 30s."""
    status = getattr(error, "status", None)
    if status in (429, 503):
        return min(WEATHER_RETRY_START * (2 ** max(failures - 1, 0)), WEATHER_RETRY_CAP)
    return 120


class WeatherFetchError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def weather_loop():
    failures = 0
    while True:
        with lock:
            weather_changed.clear()
            weather = config["site"]["weather"]
            timezone = config["site"]["timezone"]
        if weather is None:
            failures = 0
            weather_changed.wait()
            continue
        wait = WEATHER_EVERY
        query = urllib.parse.urlencode({
            "latitude": weather["lat"], "longitude": weather["lon"],
            "current": "temperature_2m,weather_code,is_day",
            "daily": "temperature_2m_max,temperature_2m_min",
            "temperature_unit": weather["units"], "timezone": timezone or "auto",
            "forecast_days": 1,
        })
        try:
            d = fetch_weather(query)
            c, day = d["current"], d["daily"]
            w = {"temp": round(c["temperature_2m"]), "code": c["weather_code"],
                 "hi": round(day["temperature_2m_max"][0]),
                 "lo": round(day["temperature_2m_min"][0]), "place": weather["place"],
                 "units": weather["units"]}
            with lock:
                if not weather_changed.is_set():
                    state["weather"], state["weather_t"] = w, time.monotonic()
            failures = 0
        except Exception as e:
            failures += 1
            wait = weather_retry_wait(e, failures)
            status = getattr(e, "status", None)
            detail = f" HTTP {status}" if status is not None else ""
            print(f"Weather failed: {type(e).__name__}{detail}", flush=True)
        weather_changed.wait(wait)


# Widget data: fetched in a background thread, handlers only read the cache.
widget_cache = {}            # key -> (result, monotonic time)
widget_data = {}             # widget id -> data
widget_lock = threading.Lock()
widgets_changed = threading.Event()
RSS_LIMIT = 1024 * 1024


def fetch_widget_weather(lat, lon, units, place):
    query = urllib.parse.urlencode({
        "latitude": float(lat), "longitude": float(lon),
        "current": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min",
        "temperature_unit": units, "timezone": "auto", "forecast_days": 1})
    try:
        d = fetch_weather(query)
        c, day = d["current"], d["daily"]
        return {"temp": round(c["temperature_2m"]), "code": c["weather_code"],
                "hi": round(day["temperature_2m_max"][0]),
                "lo": round(day["temperature_2m_min"][0]), "place": place, "units": units}
    except Exception:
        return None


def vet_ip(ip_str):
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.is_multicast or ip.is_unspecified:
        return False
    if RSS_ALLOW_PRIVATE:
        return True
    if isinstance(ip, ipaddress.IPv4Address) and any(ip in net for net in RSS_IPV4_EXCLUDED):
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        # Require native global unicast, excluding transition and special-purpose ranges.
        if ip not in IPV6_UNICAST or any(
            ip in network for network in RSS_IPV6_EXCLUDED
        ):
            return False
    return ip.is_global and not (ip.is_reserved or ip.is_link_local or ip.is_private)


RSS_IPV4_EXCLUDED = tuple(map(ipaddress.IPv4Network, ("192.0.0.0/24", "192.88.99.0/24")))
IPV6_UNICAST = ipaddress.IPv6Network("2000::/3")
RSS_IPV6_EXCLUDED = tuple(map(ipaddress.IPv6Network, ("2001::/23", "2002::/16", "3fff::/20")))


def fetch_weather(query):
    with fetch_response("https://api.open-meteo.com/v1/forecast?" + query, time.monotonic() + 8) as response:
        if response.status != 200:
            raise WeatherFetchError(
                f"Weather service returned HTTP {response.status}.", status=response.status)
        limit = 256 * 1024
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("Weather response is too large.")
        return json.loads(body)


def parse_xml(data, *, svg=False):
    def reject(*_):
        raise ValueError("XML contains a forbidden declaration.")

    depth = count = 0

    def start(*_):
        nonlocal depth, count
        depth += 1
        count += 1
        if depth > 64 or count > 10000:
            raise ValueError("XML is too complex.")

    def end(*_):
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = reject
    parser.StartElementHandler, parser.EndElementHandler = start, end
    if svg:
        parser.ProcessingInstructionHandler = reject
    try:
        parser.Parse(data, True)
        return ET.fromstring(data)
    except LookupError:
        raise ValueError("XML uses an unknown encoding.") from None


def feed_link(link):
    if len(link) > 2048:
        return ""
    try:
        return cfg.url(link, "", "feed link")
    except ValueError:
        return ""


def text_of(node):
    t = "".join(node.itertext()) if node is not None else ""
    t = re.sub(r"<[^<>]+>", "", t).strip()
    return t[:197] + "..." if len(t) > 200 else t


def parse_feed(data, limit):
    root = parse_xml(data)
    items, title = [], ""
    channel = root.find("channel")
    if channel is not None:
        title = text_of(channel.find("title"))
        for item in channel.findall("item")[:limit]:
            link = (item.findtext("link") or "").strip()
            items.append({"title": text_of(item.find("title")) or "(untitled)",
                          "link": feed_link(link),
                          "date": text_of(item.find("pubDate"))})
    else:
        ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
        title = text_of(root.find(f"{ns}title"))
        for entry in root.findall(f"{ns}entry")[:limit]:
            link = ""
            for l in entry.findall(f"{ns}link"):
                if l.attrib.get("rel", "alternate") == "alternate":
                    link = l.attrib.get("href", "").strip()
                    break
            date = entry.find(f"{ns}updated")
            if date is None:
                date = entry.find(f"{ns}published")
            items.append({"title": text_of(entry.find(f"{ns}title")) or "(untitled)",
                          "link": feed_link(link),
                          "date": text_of(date)})
    return {"title": title[:200], "items": items}


def fetch_rss_feed(url_str, limit):
    current = url_str
    deadline = time.monotonic() + 8
    try:
        for _ in range(4):
            with fetch_response(current, deadline, rss=True) as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location or re.search(r"[\s\\\x00-\x1f\x7f]", location):
                        break
                    current = urllib.parse.urljoin(current, location)
                    continue
                if response.status != 200:
                    break
                data = response.read(RSS_LIMIT + 1)
            if len(data) <= RSS_LIMIT:
                return parse_feed(data, limit)
            break
    except PermissionError:
        return {"error": "blocked"}
    except (OSError, ValueError, http.client.HTTPException, ET.ParseError, expat.ExpatError):
        pass
    return {"error": "unavailable"}


def cached(key, ttl, fail_ttl, fn):
    now = time.monotonic()
    with widget_lock:
        hit = widget_cache.get(key)
    if hit:
        res, t = hit
        bad = res is None or (isinstance(res, dict) and "error" in res)
        if now - t < (fail_ttl if bad else ttl):
            return res
    res = fn()
    with widget_lock:
        widget_cache[key] = (res, time.monotonic())
    return res


def widget_jobs(current):
    site = current["site"]
    sw = site.get("weather") or {}
    jobs = {}
    for w in current.get("widgets", []):
        o = w.get("options", {})
        if w["type"] == "weather":
            lat, lon = o.get("lat", sw.get("lat")), o.get("lon", sw.get("lon"))
            if lat is None or lon is None:
                continue
            units = o.get("units", sw.get("units", "celsius"))
            place = o.get("place", sw.get("place", ""))
            jobs[w["id"]] = (("wx", lat, lon, units, place), 1800, 300,
                             lambda lat=lat, lon=lon, units=units, place=place: fetch_widget_weather(lat, lon, units, place))
        elif w["type"] == "rss" and o.get("url"):
            u, limit = o["url"].replace("${HOST}", site["host"]), o.get("limit", 6)
            jobs[w["id"]] = (("rss", u, limit), 900, 300, lambda u=u, limit=limit: fetch_rss_feed(u, limit))
        elif w["type"] == "drive":
            source = o.get("source") or drivehealth.DEFAULT_SOURCE
            jobs[w["id"]] = (("drive", source), 30, 30, lambda s=source: drivehealth.read_snapshot(s))
        elif w["type"] == "downloads":
            show = tuple(o.get("show") or downloads.GENERIC)
            jobs[w["id"]] = (("downloads", show, downloads.adult_enabled()), 45, 20,
                             lambda show=show: downloads.collect(show))
    needed = {}
    for section in current.get("sections") or []:
        for item in section.get("items") or []:
            kind = item.get("stats")
            if kind and item.get("id"):
                needed[item["id"]] = kind
    if needed:
        key = ("tile_stats", tuple(sorted(needed.items())))
        jobs["_tile_stats"] = (key, 45, 20, lambda n=dict(needed): servicestats.collect(n))
    return jobs


def widget_loop():
    global widget_data
    with ThreadPoolExecutor(4) as ex:
        while True:
            with lock:
                widgets_changed.clear()
                current = config
            jobs = widget_jobs(current)
            keys = {job[0] for job in jobs.values()}
            with widget_lock:
                for key in widget_cache.keys() - keys:
                    del widget_cache[key]
            futures = {}
            for job in jobs.values():
                if job[0] not in futures:
                    futures[job[0]] = ex.submit(cached, *job)
            out = {}
            for wid, job in jobs.items():
                try:
                    out[wid] = futures[job[0]].result()
                except Exception:
                    out[wid] = None
            with lock:
                if current is config:
                    widget_data = out
            widgets_changed.wait(60)


def write_origin(host, origin):
    try:
        source = cfg.web_parts(origin)
        target = cfg.web_parts(source.scheme + "://" + host)
    except ValueError:
        return False
    if source.netloc.lower() != origin.partition("://")[2].lower() or target.netloc != host:
        return False
    # Plain HTTP is allowed: `tailscale serve --http` runs over the encrypted tailnet and still
    # sets Tailscale-User-Login. CSRF is blocked by the exact Origin match plus the custom header.
    default = 443 if source.scheme == "https" else 80
    return (source.hostname, source.port or default) == (target.hostname, target.port or default)


def editable_host(host, site_host):
    """DNS rebinding makes a hostile page same-origin with Beacon, but its Host is still the
    attacker's name. Only names this server is known by may edit."""
    name = host_name(host)
    return bool(name) and (name in ALLOWED_HOSTS or name.endswith(".ts.net") or name == site_host.lower())


class Handler(SimpleHTTPRequestHandler):
    timeout = 30
    server_version = "beacon"
    sys_version = ""
    code = 0
    body_read = False

    def finish(self):
        # Closing with an unread request body resets the connection, and the client can
        # lose the 403/404/413 reply. Discard a bounded amount first.
        lengths = self.headers.get_all("Content-Length", []) if getattr(self, "headers", None) else []
        if not self.body_read and len(lengths) == 1 and re.fullmatch(r"[0-9]{1,20}", lengths[0]):
            left = min(int(lengths[0]), 8 * 1024 * 1024)
            try:
                self.connection.settimeout(5)
                while left and (chunk := self.rfile.read1(min(left, 65536))):
                    left -= len(chunk)
            except OSError:
                pass
        super().finish()

    def __init__(self, *a, **k):
        super().__init__(*a, directory=WWW, **k)

    def log_message(self, *a):
        pass

    def route(self):
        return getattr(self, "path", "").split("?", 1)[0]

    def list_directory(self, path):
        self.send_error(404)
        return None

    def send_response(self, code, message=None):
        self.code = code
        super().send_response(code, message)

    def end_headers(self):
        p = self.route()
        if (p.startswith(("/api/", "/brand/")) or p in ("/", "/index.html", "/healthz", "/manifest.webmanifest")
                or self.code >= 400):
            cache = "no-store"
        elif p.startswith("/icons/") or (p in ("/tokens.css", "/style.css", "/app.js", "/i18n.js") and "?v=" in self.path):
            cache = "public, max-age=86400"
        else:
            cache = "no-cache"
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if p in ("/", "/index.html"):
            with lock:
                curr_cfg = config
            self.send_header("Content-Security-Policy", get_csp(curr_cfg))
        elif p.startswith(("/brand/", "/icons/")):
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        super().end_headers()

    def reply(self, code, ctype, body, filename=None, revision=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if revision is not None:
            self.send_header("ETag", revision)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json_reply(self, data, code=200, revision=None):
        self.reply(code, "application/json", json.dumps(data).encode(), revision=revision)

    def check_revision(self, path, current):
        versions = self.headers.get_all("If-Match", [])
        if versions and (versions != [etag(current)] or file_stamp(path) != current):
            raise EditConflict("The file changed. Reload Beacon before saving again.")

    def allowed_host(self):
        hosts = self.headers.get_all("Host", [])
        with lock:
            site_host = config["site"]["host"]
        return len(hosts) == 1 and editable_host(hosts[0], site_host)

    def can_edit(self):
        logins = self.headers.get_all("Tailscale-User-Login", [])
        return not REQUIRE_EDITOR or (len(logins) == 1 and logins[0] in EDITORS)

    def read_body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or self.headers.get_all("Transfer-Encoding")
                or not re.fullmatch(r"[0-9]{1,20}", lengths[0])):
            raise ValueError("A single Content-Length is required.")
        length = int(lengths[0])
        if length > limit:
            raise OverflowError(f"Request exceeds {limit} bytes.")
        self.body_read = True
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Incomplete request.")
        return body

    def edit(self, action):
        self.close_connection = True
        if not self.allowed_host():
            return self.json_reply({"error": "Editing is not allowed from this hostname. Open Beacon by an allowed "
                                             "name, or add this one to BEACON_ALLOWED_HOSTS."}, 403)
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (self.headers.get_all("X-Beacon-Edit") != ["1"]
                or len(origins) != 1 or not write_origin(hosts[0], origins[0])
                or not self.can_edit()):
            return self.json_reply({"error": "Editing is forbidden for this request."}, 403)

        mime = self.headers.get_content_type()
        allowed = {"application/json"}
        if action in ("import", "snippets-import"):
            allowed.add("text/yaml")
        if action == "branding":
            name = self.route()[14:]
            expected = branding.MIMES.get(name)
            if not expected:
                return self.json_reply({"error": "Invalid branding file name."}, 400)
            if self.command != "DELETE":
                allowed = {expected}
                if expected == "image/x-icon":
                    allowed.add("image/vnd.microsoft.icon")
        if len(self.headers.get_all("Content-Type", [])) != 1 or mime not in allowed:
            return self.json_reply({"error": "Unsupported Content-Type."}, 415)

        revision = None
        try:
            if self.command == "DELETE":
                lengths = self.headers.get_all("Content-Length", [])
                if lengths not in ([], ["0"]) or self.headers.get_all("Transfer-Encoding"):
                    raise ValueError("DELETE does not accept a request body.")
                result = self.remove_branding(name)
            elif action == "branding":
                body = self.read_body(branding.size_limit(name))
                if expected == "image/svg+xml":
                    branding.validate_svg(parse_xml(body, svg=True))
                elif not branding.RASTER[expected](body):
                    raise ValueError("Invalid image file.")
                self.install_branding(name, body)
                result = {"ok": True}
            else:
                body = self.read_body(cfg.LIMIT)
                is_json = mime == "application/json"
                if action in ("snippets", "snippets-import"):
                    result = cfg.decode_snippets(body, is_json)
                    with edit_lock:
                        self.check_revision(cfg.SNIPPETS, s_stamp)
                        update_snippets(result)
                        revision = etag(s_stamp)
                elif action == "setup":
                    return self.edit_setup(cfg.load(body, True))
                elif action == "restore":
                    args = cfg.load(body, True)
                    cfg.fields(args, "name", "Restore request")
                    name = cfg.value(args, "name", required=True)
                    with edit_lock:
                        if not cfg.BACKUP_NAME.fullmatch(name) or not (path := cfg.BACKUPS / name).is_file() or path.is_symlink():
                            return self.json_reply({"error": "Backup not found."}, 404)
                        self.check_revision(cfg.CONFIG, stamp)
                        result = cfg.decode(cfg.read_limited(path))
                        update_config(result)
                        revision = etag(stamp)
                else:
                    result = cfg.decode(body, is_json)
                    with edit_lock:
                        self.check_revision(cfg.CONFIG, stamp)
                        update_config(result)
                        revision = etag(stamp)
        except EditConflict as e:
            return self.json_reply({"error": str(e)}, 412)
        except OverflowError as e:
            return self.json_reply({"error": str(e)}, 413)
        except TimeoutError:
            return self.json_reply({"error": "Request timed out."}, 408)
        except (ValueError, ET.ParseError, expat.ExpatError) as e:
            return self.json_reply({"error": str(e)}, 400)
        except OSError:
            return self.json_reply({"error": "Could not read or write the requested file."}, 500)
        except Exception as e:
            print("Edit failed:", type(e).__name__)
            return self.json_reply({"error": "The request could not be completed."}, 500)
        self.json_reply(result, revision=revision)

    def edit_setup(self, args):
        global s_stamp, snippets
        cfg.fields(args, "choice", "Setup request")
        choice = cfg.value(args, "choice", required=True)
        if choice not in ("sample", "empty"):
            raise ValueError("Invalid setup choice.")
        data = cfg.decode(cfg.read_limited(SAMPLE)) if choice == "sample" else cfg.validate({})
        samples = (cfg.decode_snippets(cfg.read_limited(SNIPPETS_SAMPLE))
                   if choice == "sample" and SNIPPETS_SAMPLE.is_file() else [])
        with edit_lock:
            if cfg.CONFIG.exists():
                return self.json_reply({"error": "Beacon is already configured."}, 409)
            created_snippets = not cfg.SNIPPETS.exists()
            if created_snippets:
                update_snippets(samples)
            try:
                update_config(data)
            except (ValueError, OSError):
                if created_snippets:
                    cfg.SNIPPETS.unlink(missing_ok=True)
                    with lock:
                        s_stamp, snippets = None, []
                raise
        self.json_reply({"ok": True})

    def install_branding(self, name, body):
        with edit_lock:
            cfg.BRANDING_DIR.mkdir(parents=True, exist_ok=True)
            names = ("icon-192.png", "apple-touch-icon.png", name) if name == "icon-512.png" else (name,)
            paths = [cfg.BRANDING_DIR / name for name in names]
            before = {}
            for path in paths:
                if path.is_symlink():
                    raise ValueError("Invalid branding file.")
                if path.exists():
                    before[path] = cfg.read_limited(path, branding.size_limit(path.name))
            written = []
            try:
                for path in paths:
                    cfg.atomic(path, body)
                    written.append(path)
            except OSError:
                for path in reversed(written):
                    try:
                        if path in before:
                            cfg.atomic(path, before[path])
                        else:
                            path.unlink(missing_ok=True)
                    except OSError:
                        print(f"Could not roll back {path.name}.")
                raise

    def remove_branding(self, name):
        with edit_lock:
            path = cfg.BRANDING_DIR / name
            if path.is_symlink():
                raise ValueError("Invalid branding file.")
            if path.is_file():
                cfg.BRANDING_BACKUPS.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                cfg.atomic(cfg.BRANDING_BACKUPS / f"{stamp}-{name}", cfg.read_limited(path, branding.size_limit(name)))
                path.unlink()
                for p in sorted(cfg.BRANDING_BACKUPS.glob(f"*-{name}"))[:-20]:
                    try:
                        p.unlink()
                    except OSError:
                        print("Could not prune a branding backup.")
        return {"ok": True}

    def do_PUT(self):
        p = self.route()
        if p == "/api/config":
            self.edit("save")
        elif p == "/api/snippets":
            self.edit("snippets")
        else:
            self.send_error(404)

    def do_POST(self):
        p = self.route()
        action = {"/api/config/import": "import", "/api/config/restore": "restore"}.get(p)
        if action:
            self.edit(action)
        elif p.startswith("/api/branding/"):
            self.edit("branding")
        elif p == "/api/snippets/import":
            self.edit("snippets-import")
        elif p == "/api/setup":
            self.edit("setup")
        else:
            self.send_error(404)

    def do_DELETE(self):
        if self.route().startswith("/api/branding/"):
            self.edit("branding")
        else:
            self.send_error(404)

    def api(self):
        p = self.route()
        if p in ("/api/config", "/api/snippets"):
            with edit_lock:
                data, revision, error = ((config, stamp, config_error) if p == "/api/config"
                                         else (snippets, s_stamp, snippets_error))
            # After a failed reload the data is older than the file, so it must not carry the
            # file's revision: a conditional save would silently replace the hand edit.
            self.json_reply(data, revision='"unloaded"' if error else etag(revision))
        elif p == "/api/snippets/export":
            fmt = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("format", ["yaml"])[0]
            if fmt not in ("yaml", "json"):
                self.json_reply({"error": "Use format=yaml or format=json."}, 400)
            else:
                with lock:
                    data = snippets
                body = cfg.dump(data) if fmt == "yaml" else json.dumps(data, indent=2).encode()
                self.reply(200, "text/yaml" if fmt == "yaml" else "application/json", body,
                           filename=f"snippets.{fmt}")
        elif p == "/api/config/sample":
            try:
                self.json_reply(cfg.decode(cfg.read_limited(SAMPLE)))
            except (OSError, ValueError):
                self.json_reply({"error": "Sample configuration is unavailable."}, 500)
        elif p == "/api/config/backups":
            self.json_reply([path.name for path in cfg.backups()])
        elif p == "/api/config/export":
            fmt = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("format", ["yaml"])[0]
            if fmt not in ("yaml", "json"):
                self.json_reply({"error": "Use format=yaml or format=json."}, 400)
            else:
                self.reply(200, "text/yaml" if fmt == "yaml" else "application/json",
                           cfg.dump(config) if fmt == "yaml" else json.dumps(config, indent=2).encode(),
                           filename=f"beacon.{fmt}")
        elif p == "/api/icons":
            icons = Path(WWW) / "icons"
            self.json_reply(sorted(f"icons/{p.name}" for p in icons.glob("*")
                                   if p.is_file() and not p.is_symlink()
                                   and cfg.IMAGE.fullmatch(f"icons/{p.name}")))
        elif p == "/api/me":
            self.json_reply({"canEdit": self.allowed_host() and self.can_edit(), "needsSetup": not cfg.CONFIG.exists()})
        elif p == "/api/branding":
            modified = {}
            with edit_lock:
                for name in branding.MIMES:
                    path = cfg.BRANDING_DIR / name
                    if path.is_file() and not path.is_symlink():
                        modified[name] = path.stat().st_mtime_ns
            overrides = sorted(modified, key=modified.get, reverse=True)
            self.json_reply(overrides)
        elif p == "/api/widgets":
            with lock:
                ids = {w["id"] for w in config.get("widgets", [])}
                data = {k: v for k, v in widget_data.items() if k in ids}
            tile_stats = widget_data.get("_tile_stats") or {}
            self.json_reply({"widgets": data, "tileStats": tile_stats})
        elif p == "/api/status":
            with lock:
                fresh = time.monotonic() - state["weather_t"] < WEATHER_MAX_AGE
                body = json.dumps({"checked": state["checked"], "now": int(time.time()),
                                   "status": state["status"], "sys": state["sys"],
                                   "weather": state["weather"] if fresh else None,
                                   "configError": config_error or snippets_error})
            self.reply(200, "application/json", body.encode())
        elif p.startswith("/brand/"):
            name = p[7:]
            if name not in branding.MIMES:
                self.send_error(404)
                return True
            path = cfg.BRANDING_DIR / name
            if path.is_symlink() or not path.is_file():
                fallback = {"icon.svg": "icons/app-icon.svg", "icon-192.png": "icons/icon-192.png",
                            "icon-512.png": "icons/icon-512.png", "apple-touch-icon.png": "icons/apple-touch-icon.png",
                            "favicon.ico": "icons/favicon.ico"}
                if name in fallback:
                    path = Path(WWW) / fallback[name]
                else:
                    self.send_error(404)
                    return True
            try:
                body = cfg.read_limited(path, branding.size_limit(name))
            except (OSError, ValueError):
                self.send_error(404)
            else:
                self.reply(200, branding.MIMES[name], body)
            return True
        elif p == "/manifest.webmanifest":
            with lock:
                title = config["site"]["title"]
            with (Path(WWW) / "manifest.webmanifest").open(encoding="utf-8") as manifest:
                m = json.load(manifest)
            m.update(name=title, short_name=title)
            self.reply(200, "application/manifest+json", json.dumps(m).encode())
            return True
        elif p == "/healthz":
            ok = time.monotonic() - last_round < STALE
            self.reply(200 if ok else 503, "text/plain", b"ok" if ok else b"checker stalled")
        else:
            return False
        return True

    def do_GET(self):
        if self.api():
            return
        route = self.route()
        if route == "/":
            route = "/index.html"
        if route not in ("/index.html", "/tokens.css", "/style.css", "/app.js", "/i18n.js", "/sw.js", "/icons/favicon.ico"):
            if not cfg.IMAGE.fullmatch(urllib.parse.unquote(route.removeprefix("/"))):
                self.send_error(404)
                return
        root = Path(WWW).resolve()
        path = root / urllib.parse.unquote(route.lstrip("/"))
        if not path.is_file() or not path.resolve().is_relative_to(root):
            self.send_error(404)
            return
        if self.command == "HEAD":
            super().do_HEAD()
        else:
            super().do_GET()

    do_HEAD = do_GET


Handler.extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                          ".webmanifest": "application/manifest+json",
                          ".js": "text/javascript; charset=utf-8",
                          ".css": "text/css; charset=utf-8",
                          ".html": "text/html; charset=utf-8",
                          ".json": "application/json", ".svg": "image/svg+xml"}

class Server(ThreadingHTTPServer):
    slots = threading.BoundedSemaphore(48)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        timer = threading.Timer(30, shutdown_socket, (request,))
        timer.daemon = True
        timer.start()
        try:
            super().process_request_thread(request, client_address)
        finally:
            timer.cancel()
            self.slots.release()


if __name__ == "__main__":
    # PID 1 ignores SIGTERM unless told otherwise; exit promptly on docker stop.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    for target in (status_loop, weather_loop, config_loop, widget_loop):
        threading.Thread(target=target, daemon=True).start()
    listeners = [Server((BIND, PORT), Handler)]
    extra = os.environ.get("BEACON_EXTRA_PORTS", "")
    for raw in extra.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            port = int(raw)
        except ValueError:
            continue
        if port == PORT or port < 1 or port > 65535:
            continue
        try:
            listeners.append(Server((BIND, port), Handler))
        except OSError:
            # Port still occupied (e.g. the previous dashboard has not been moved yet).
            pass
    for extra_server in listeners[1:]:
        threading.Thread(target=extra_server.serve_forever, daemon=True).start()
    listeners[0].serve_forever()

