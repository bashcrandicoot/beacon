"""Validation and atomic storage for the editable configuration."""
import ipaddress
import json
import math
import os
import re
import servicestats
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

DIRECTORY = Path(os.environ.get("BEACON_CONFIG_DIR", "/config"))
CONFIG = DIRECTORY / "beacon.yaml"
SNIPPETS = DIRECTORY / "snippets.yaml"
BACKUPS = DIRECTORY / "backups"
BRANDING_DIR = DIRECTORY / "branding"
BRANDING_BACKUPS = BACKUPS / "branding"
LIMIT = 512 * 1024
MAX_CHECKS = 192
IMAGE = re.compile(r"icons/[A-Za-z0-9_. -]+\.(?:svg|png|jpe?g|webp|gif|avif|ico)", re.I)
BRAND_REFS = {"icon", "wordmark-light", "wordmark-dark", "logo-light", "logo-dark", "wallpaper"}
THEMES = ("night-sky", "daylight", "graphite", "aurora", "ember", "mono")  # first = default
OLD_THEMES = {"system": "night-sky", "night": "night-sky", "light": "daylight", "oled": "mono",
              "nord": "graphite", "catppuccin": "aurora", "solarized": "ember"}  # migrated on load
BACKUP_NAME = re.compile(r"\d{8}T\d{12}Z\.yaml")
SNIPPET_BACKUP_NAME = re.compile(r"snippets-\d{8}T\d{12}Z\.yaml")
SENSITIVE = re.compile(r"key|token|password|secret|passwd|credential", re.I)
# Secrets: assignments, tokens, keys, long high-entropy base64/hex
SECRETS = [
    re.compile(r"(?:password|passwd|pwd)\s*[:=]\s*\S+", re.I),
    re.compile(r"(?:token|secret|api[_-]?key)\s*[:=]\s*\S{4,}", re.I),
    re.compile(r"bearer\s+[A-Za-z0-9._~+/-]{8,}", re.I),
    re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[abpr]-"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-(?:proj|ant|svcacct|admin)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"[a-f0-9]{40,}", re.I)
]
# A long base64 run is a secret, unless it has slashes and no mixed classes (a file or URL path).
LONG_RUN = re.compile(r"[A-Za-z0-9+/]{40,}")
EMPTY = {"site": {"title": "Beacon", "host": "", "accent": "#0A84FF",
                  "background": "icons/background.png", "weather": None,
                  "timezone": "", "disks": []}, "sections": []}

def reject_secrets(text):
    for pattern in SECRETS:
        if pattern.search(text):
            raise ValueError("Configuration contains potentially sensitive information.")
    for run in LONG_RUN.findall(text):
        if "/" not in run or all(re.search(group, run) for group in ("[a-z]", "[A-Z]", "[0-9]")):
            raise ValueError("Configuration contains potentially sensitive information.")

def validate_snippets(data):
    if not isinstance(data, list) or len(data) > 1000:
        raise ValueError("Snippets must be a list of at most 1000 entries.")
    ids = set()
    result = []
    for item in data:
        fields(item, "id title tag body lang", "Snippet")
        ident = value(item, "id", required=True)
        if not re.fullmatch(r"[a-z0-9-]{1,64}", ident) or ident in ids:
            raise ValueError("Snippet IDs must be unique and use lowercase letters, digits and hyphens.")
        ids.add(ident)
        body = value(item, "body", required=True, multiline=True)
        reject_secrets(body)
        reject_secrets(value(item, "title", required=True))
        tag = value(item, "tag")
        if tag:
            reject_secrets(tag)
        snippet = {
            "id": ident,
            "title": item["title"],
            "body": body,
            "tag": tag,
            "lang": value(item, "lang")
        }
        reject_secrets(snippet["lang"])
        result.append(snippet)
    return result


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise ValueError("Mapping keys must be unique strings.")
        result[key] = value
    return result


class ConfigLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.constructor.ConstructorError(
                None, None, "aliases are unsupported", self.peek_event().start_mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        pairs = self.construct_pairs(node, deep=deep)
        seen = set()
        for (key, _), (key_node, _) in zip(pairs, node.value):
            if not isinstance(key, str) or key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, "mapping keys must be unique strings", key_node.start_mark)
            seen.add(key)
        return dict(pairs)

    def construct_object(self, node, deep=False):
        # SafeLoader lets IndexError, KeyError, AttributeError and others escape on bad scalars.
        try:
            return super().construct_object(node, deep)
        except (yaml.YAMLError, RecursionError):
            raise
        except Exception:
            raise yaml.constructor.ConstructorError(
                None, None, "invalid value", node.start_mark) from None


class ConfigDumper(yaml.SafeDumper):
    pass


def represent_str(dumper, text):
    # PyYAML does not round-trip Unicode line breaks in plain or single-quoted scalars.
    style = '"' if re.search("[\x85\u2028\u2029]", text) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


ConfigDumper.add_representer(str, represent_str)


MAX_DEPTH = 64


def too_deep(body, is_json=False):
    """Reject absurd bracket nesting before a parser recurses on it (C-stack safety in worker threads)."""
    text = body if isinstance(body, (bytes, bytearray)) else str(body).encode("utf-8", "replace")
    depth, quoted, escaped = 0, False, False
    for byte in text:
        if is_json and quoted:
            if escaped:
                escaped = False
            elif byte == 0x5C:
                escaped = True
            elif byte == 0x22:
                quoted = False
            continue
        if is_json and byte == 0x22:
            quoted = True
        elif byte in (0x5B, 0x7B):
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif byte in (0x5D, 0x7D) and depth:
            depth -= 1
    return False


def load(body, is_json=False):
    if len(body) > LIMIT:
        raise ValueError("Configuration exceeds 512 KiB.")
    if too_deep(body, is_json):
        raise ValueError("Malformed configuration: nesting is too deep.")
    try:
        data = (json.loads(body, object_pairs_hook=unique_pairs) if is_json
                else yaml.load(body, Loader=ConfigLoader))
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise ValueError(f"Malformed YAML{where}: {e.problem or e.context}. "
                         "Fix the file or restore a backup.") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"Malformed JSON at line {e.lineno}, column {e.colno}: {e.msg}.") from None
    except (UnicodeError, yaml.YAMLError, RecursionError):
        raise ValueError("Malformed configuration.") from None
    return data


def decode(body, is_json=False):
    return validate(load(body, is_json))


def decode_snippets(body, is_json=False):
    return validate_snippets(load(body, is_json))


def read_limited(path, limit=LIMIT):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError(f"{path.name} must be a regular file.")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds {limit} bytes.")
    return data


def fields(data, allowed, context):
    if not isinstance(data, dict):
        raise ValueError(f"{context} must be a mapping.")
    for key in data:
        if SENSITIVE.search(key) or key not in allowed.split():
            raise ValueError(f"{context} contains unsupported fields.")


def value(data, key, default="", required=False, multiline=False):
    v = data.get(key, default)
    if (not isinstance(v, str) or len(v) > 2048
            or any((ord(c) < 32 and not (multiline and c in "\n\r\t"))
                   or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in v)
            or required and not v.strip()):
        raise ValueError(f"Invalid {key}.")
    return v


def array(data, key, limit):
    v = data.get(key, [])
    if not isinstance(v, list) or len(v) > limit:
        raise ValueError(f"{key} must be a list of at most {limit} entries.")
    return v


def valid_host(host):
    return len(host) <= 253 and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", host) and all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
        for part in host.split("."))


def web_parts(raw):
    if re.search(r"[\s\\\x00-\x1f\x7f]", raw):
        raise ValueError("Invalid characters in URL.")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or parts.port == 0:
        raise ValueError("Expected an HTTP(S) URL.")
    authority = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::[0-9]{1,5})?", parts.netloc)
    if not authority:
        raise ValueError("Invalid URL authority.")
    if authority[1].startswith("["):
        ipaddress.IPv6Address(parts.hostname)
    elif not valid_host(parts.hostname):
        raise ValueError("Invalid hostname.")
    return parts


def url(raw, host, label):
    resolved = raw.replace("${HOST}", host)
    try:
        if "${" in resolved or "${HOST}" in raw and not host:
            raise ValueError("Unresolved host.")
        parts = web_parts(resolved)
        if any(SENSITIVE.search(k) for k, _ in parse_qsl(parts.query) + parse_qsl(unquote(parts.fragment))):
            raise ValueError("Sensitive URL parameter.")
    except ValueError:
        raise ValueError(f"Invalid {label} URL. Use HTTP(S) without credentials.") from None
    return resolved


def image(path):
    if path and not IMAGE.fullmatch(path):
        raise ValueError("Choose an image in icons/.")
    return path


def media(path, label):
    """Logo/wallpaper source: empty, icons/ path, brand:<name>, or an https URL."""
    if not path or IMAGE.fullmatch(path):
        return path
    if path.startswith("brand:"):
        if path[6:] not in BRAND_REFS:
            raise ValueError(f"Unknown branding file for {label}.")
        return path
    if not path.startswith("https://") or "${" in path:
        raise ValueError(f"{label} must be an icons/ image, an uploaded file or an https URL.")
    url(path, "", label)
    reject_secrets(path)
    return path


def walk_strings(obj):
    if isinstance(obj, str):
        reject_secrets(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            walk_strings(k)
            walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            walk_strings(v)


def integer(v, lo, hi, label):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError(f"{label} must be a whole number from {lo} to {hi}.")
    return v


def validate(data):
    fields(data, "site sections widgets theme branding", "Configuration")
    site = data.get("site", {})
    fields(site, "title host baseUrl accent background weather timezone disks", "Site")
    result = {key: value(site, key, default, key == "title")
              for key, default in EMPTY["site"].items() if isinstance(default, str)}
    host = result["host"]
    if host and (len(host) > 253 or not valid_host(host)):
        raise ValueError("Host must be a hostname or IPv4 address.")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", result["accent"]):
        raise ValueError("Accent must be a six-digit hex color.")
    image(result["background"])
    if base := value(site, "baseUrl"):
        url(base, host, "baseUrl")
        result["baseUrl"] = base
    if result["timezone"]:
        try:
            ZoneInfo(result["timezone"])
        except (ValueError, OSError, ZoneInfoNotFoundError):
            raise ValueError("Use an IANA timezone such as America/New_York.") from None
    weather = site.get("weather")
    if weather is not None:
        fields(weather, "lat lon place units", "Weather")
        for key, maximum in (("lat", 90), ("lon", 180)):
            n = weather.get(key)
            if type(n) not in (int, float) or not -maximum <= n <= maximum or not math.isfinite(n):
                raise ValueError(f"Weather {key} is out of range.")
        units = value(weather, "units", "celsius")
        if units not in ("celsius", "fahrenheit"):
            raise ValueError("Use celsius or fahrenheit for weather units.")
        weather = {**weather, "units": units, "place": value(weather, "place", required=True)}
    result["weather"] = weather
    result["disks"] = []
    for disk in array(site, "disks", 32):
        fields(disk, "label path", "Disk")
        path = value(disk, "path", required=True)
        if not re.fullmatch(r"/(?:[\w.-]+/)*[\w.-]+", path) or {".", ".."} & set(path.split("/")):
            raise ValueError("Disk paths must be absolute container paths.")
        result["disks"].append({"label": value(disk, "label", required=True), "path": path})
    ids = set()
    sections = []
    check_urls = set()
    for section in array(data, "sections", 64):
        fields(section, "id name tab style items", "Section")
        entry = named(section, ids)
        entry["tab"] = value(section, "tab", "home")
        entry["style"] = value(section, "style", "cards")
        if entry["tab"] not in ("home", "library", "server") or entry["style"] not in ("apps", "cards"):
            raise ValueError("Invalid section tab or style.")
        entry["items"] = []
        for item in array(section, "items", 128):
            fields(item, "id name desc href icon check external copy fill stats", "Item")
            tile = named(item, ids)
            for key in ("desc", "href", "icon", "copy", "check"):
                if key in item:
                    tile[key] = value(item, key)
            image(tile.get("icon", ""))
            if tile.get("href"):
                url(tile["href"], host, "href")
            if "check" in tile:
                check_urls.add(url(tile["check"], host, "check"))
                if len(check_urls) > MAX_CHECKS:
                    raise ValueError(f"Use at most {MAX_CHECKS} distinct check URLs.")
            for key in ("external", "fill"):
                if key in item:
                    if type(item[key]) is not bool:
                        raise ValueError(f"{key} must be true or false.")
                    tile[key] = item[key]
            if "stats" in item:
                kind = value(item, "stats")
                allowed = set(servicestats.GENERIC)
                if kind not in allowed:
                    raise ValueError("stats must be a supported service stats type.")
                tile["stats"] = kind
            entry["items"].append(tile)
        sections.append(entry)

    # Widgets validation
    w_list = data.get("widgets")
    if w_list is None:
        widgets = [{"id": "clock", "type": "clock", "title": "", "size": "s", "options": {}},
                   {"id": "system", "type": "system", "title": "", "size": "m", "options": {}}]
        if weather is not None:
            widgets.insert(1, {"id": "weather", "type": "weather", "title": "", "size": "s", "options": {}})
    else:
        if not isinstance(w_list, list) or len(w_list) > 24:
            raise ValueError("Widgets must be a list of at most 24 entries.")
        w_ids = set()
        widgets = []
        for w in w_list:
            fields(w, "id type title size options", "Widget")
            wid = value(w, "id", required=True)
            if not re.fullmatch(r"[a-z0-9-]{1,40}", wid) or wid in w_ids:
                raise ValueError("Widget IDs must be unique and use lowercase letters, digits and hyphens.")
            w_ids.add(wid)
            wtype = value(w, "type", required=True)
            if wtype not in ("clock", "weather", "search", "notes", "status", "system", "bookmarks", "iframe", "rss", "drive", "downloads"):
                raise ValueError("Invalid widget type.")
            title = value(w, "title")
            if len(title) > 60:
                raise ValueError("Widget title too long.")
            size = value(w, "size", "m")
            if size not in ("s", "m", "l"):
                raise ValueError("Invalid widget size.")
            opts = w.get("options", {})
            if not isinstance(opts, dict):
                raise ValueError("Widget options must be a mapping.")
            for ok in opts:
                if SENSITIVE.search(ok):
                    raise ValueError("Widget options contain sensitive keys.")
            
            clean_opts = {}
            if wtype == "clock":
                fields(opts, "timezone hour12 seconds", "Clock options")
                tz = value(opts, "timezone")
                if tz:
                    try:
                        ZoneInfo(tz)
                    except (ValueError, OSError, ZoneInfoNotFoundError):
                        raise ValueError("Invalid timezone.")
                    clean_opts["timezone"] = tz
                for k in ("hour12", "seconds"):
                    if k in opts:
                        if not isinstance(opts[k], bool):
                            raise ValueError(f"{k} must be boolean.")
                        clean_opts[k] = opts[k]
            elif wtype == "weather":
                fields(opts, "place lat lon units", "Weather options")
                place = value(opts, "place")
                if place:
                    if len(place) > 60:
                        raise ValueError("Place too long.")
                    clean_opts["place"] = place
                for k, lim in (("lat", 90), ("lon", 180)):
                    if k in opts:
                        n = opts[k]
                        if type(n) not in (int, float) or not -lim <= n <= lim or not math.isfinite(n):
                            raise ValueError(f"Weather {k} out of range.")
                        clean_opts[k] = n
                units = value(opts, "units")
                if units:
                    if units not in ("celsius", "fahrenheit"):
                        raise ValueError("Invalid units.")
                    clean_opts["units"] = units
            elif wtype == "search":
                fields(opts, "engine url", "Search options")
                engine = value(opts, "engine", "duckduckgo")
                if engine not in ("duckduckgo", "google", "bing", "startpage", "kagi", "custom"):
                    raise ValueError("Invalid search engine.")
                clean_opts["engine"] = engine
                s_url = value(opts, "url")
                if engine == "custom":
                    if not s_url or "{q}" not in s_url:
                        raise ValueError("Custom search URL requires {q}.")
                    url(s_url, host, "search url")
                    if not any("{q}" in part for part in urlsplit(s_url)[2:]):
                        raise ValueError("Place {q} in the search path or query.")
                    clean_opts["url"] = s_url
                elif s_url:
                    url(s_url, host, "search url")
                    clean_opts["url"] = s_url
            elif wtype == "notes":
                fields(opts, "tag ids limit", "Notes options")
                tag = value(opts, "tag")
                if tag:
                    if len(tag) > 40:
                        raise ValueError("Tag too long.")
                    clean_opts["tag"] = tag
                ids_opt = opts.get("ids")
                if ids_opt is not None:
                    if not isinstance(ids_opt, list) or len(ids_opt) > 20:
                        raise ValueError("Notes ids must be a list of at most 20 entries.")
                    clean_opts["ids"] = [value({"i": i}, "i", required=True) for i in ids_opt]
                lim = opts.get("limit")
                if lim is not None:
                    integer(lim, 1, 20, "Notes limit")
                    clean_opts["limit"] = lim
            elif wtype == "status":
                fields(opts, "sections", "Status options")
                secs = opts.get("sections")
                if secs is not None:
                    if not isinstance(secs, list) or len(secs) > 20:
                        raise ValueError("Status sections must be at most 20 entries.")
                    clean_opts["sections"] = [value({"s": s}, "s", required=True) for s in secs]
            elif wtype == "system":
                fields(opts, "show", "System options")
                show = opts.get("show")
                if show is not None:
                    if not isinstance(show, list):
                        raise ValueError("System show must be a list.")
                    allowed_show = {"cpu", "mem", "load", "disks", "uptime"}
                    for s in show:
                        if not isinstance(s, str) or s not in allowed_show:
                            raise ValueError("Invalid system show item.")
                    clean_opts["show"] = list(dict.fromkeys(show))
            elif wtype == "bookmarks":
                fields(opts, "links", "Bookmarks options")
                links = opts.get("links", [])
                if not isinstance(links, list) or len(links) > 30:
                    raise ValueError("Bookmarks links must be at most 30 entries.")
                clean_links = []
                for l in links:
                    fields(l, "name href", "Bookmark link")
                    name = value(l, "name", required=True)
                    if len(name) > 60:
                        raise ValueError("Bookmark name too long.")
                    href = value(l, "href", required=True)
                    url(href, host, "bookmark href")
                    clean_links.append({"name": name, "href": href})
                clean_opts["links"] = clean_links
            elif wtype == "iframe":
                fields(opts, "url height", "Iframe options")
                i_url = value(opts, "url", required=True)
                url(i_url, host, "iframe url")
                clean_opts["url"] = i_url
                h = opts.get("height")
                if h is not None:
                    integer(h, 120, 800, "Iframe height")
                    clean_opts["height"] = h
            elif wtype == "rss":
                fields(opts, "url limit", "RSS options")
                r_url = value(opts, "url", required=True)
                url(r_url, host, "rss url")
                clean_opts["url"] = r_url
                lim = opts.get("limit")
                if lim is not None:
                    integer(lim, 1, 20, "RSS limit")
                    clean_opts["limit"] = lim
            elif wtype == "drive":
                fields(opts, "source", "Drive options")
                source = value(opts, "source", "/data/drive-health.json")
                if not source.startswith("/data/") or ".." in source or not source.endswith(".json"):
                    raise ValueError("Drive source must be a /data/*.json path.")
                clean_opts["source"] = source
            elif wtype == "downloads":
                fields(opts, "show", "Downloads options")
                show = opts.get("show")
                allowed = {"sabnzbd", "qbittorrent", "sonarr", "radarr", "lidarr"}
                if show is not None:
                    if not isinstance(show, list) or len(show) > 8:
                        raise ValueError("Downloads show must be a short list.")
                    for s in show:
                        if not isinstance(s, str) or s not in allowed:
                            raise ValueError("Invalid downloads source.")
                    clean_opts["show"] = list(dict.fromkeys(show))

            walk_strings(clean_opts)
            reject_secrets(title)
            widgets.append({"id": wid, "type": wtype, "title": title, "size": size, "options": clean_opts})

    # Theme validation
    t_map = data.get("theme")
    if t_map is None:
        theme = {"preset": THEMES[0], "mode": "auto", "wallpaper": "", "blur": True}
    else:
        fields(t_map, "preset mode wallpaper blur", "Theme")
        preset = value(t_map, "preset", THEMES[0])
        preset = OLD_THEMES.get(preset, preset)
        if preset not in THEMES:
            raise ValueError("Invalid theme preset.")
        mode = value(t_map, "mode", "auto")
        if mode not in ("auto", "light", "dark"):
            raise ValueError("Invalid theme mode.")
        wallpaper = value(t_map, "wallpaper")
        media(wallpaper, "Wallpaper")
        blur = t_map.get("blur", True)
        if not isinstance(blur, bool):
            raise ValueError("Blur must be boolean.")
        theme = {"preset": preset, "mode": mode, "wallpaper": wallpaper, "blur": blur}

    # Branding validation
    b_map = data.get("branding")
    if b_map is None:
        branding = {"logo": {"light": "", "dark": "", "height": 32, "align": "left", "replaceTitle": True}}
    else:
        fields(b_map, "logo", "Branding")
        l_map = b_map.get("logo", {})
        fields(l_map, "light dark height align replaceTitle", "Logo")
        light = value(l_map, "light")
        media(light, "Logo (light)")
        dark = value(l_map, "dark")
        media(dark, "Logo (dark)")
        h = l_map.get("height", 32)
        integer(h, 16, 96, "Logo height")
        align = value(l_map, "align", "left")
        if align not in ("left", "center"):
            raise ValueError("Logo align must be left or center.")
        replace_title = True
        if "replaceTitle" in l_map:
            if type(l_map["replaceTitle"]) is not bool:
                raise ValueError("replaceTitle must be true or false.")
            replace_title = l_map["replaceTitle"]
        branding = {"logo": {"light": light, "dark": dark, "height": h, "align": align, "replaceTitle": replace_title}}

    return {"site": result, "sections": sections, "widgets": widgets, "theme": theme, "branding": branding}


def named(data, ids):
    ident = value(data, "id", required=True)
    if not re.fullmatch(r"[a-z0-9-]{1,64}", ident) or ident in ids:
        raise ValueError("IDs must be unique and use lowercase letters, digits and hyphens.")
    ids.add(ident)
    return {"id": ident, "name": value(data, "name", required=True)}


def dump(data):
    return yaml.dump(data, Dumper=ConfigDumper, sort_keys=False, allow_unicode=True).encode()


def atomic(path, body):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
            info = os.fstat(f.fileno())
            f.close()
            os.replace(temp, path)
            return info.st_ino, info.st_size, info.st_mtime_ns
        finally:
            temp.unlink(missing_ok=True)


def backups(pattern=BACKUP_NAME, custom_backups_dir=BACKUPS):
    return sorted((p for p in custom_backups_dir.glob("*.yaml")
                   if pattern.fullmatch(p.name) and p.is_file() and not p.is_symlink()),
                  reverse=True)


def save(data, path=CONFIG, pattern=BACKUP_NAME, prefix=""):
    body = dump(data)
    if len(body) > LIMIT:
        raise ValueError("Configuration exceeds 512 KiB when saved as YAML.")
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(f"{path.name} must be a regular file.")
    if path.exists():
        BACKUPS.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        atomic(BACKUPS / f"{prefix}{stamp}.yaml", read_limited(path, 16 * LIMIT))
    stamp = atomic(path, body)
    for p in backups(pattern)[20:]:
        try:
            p.unlink()
        except OSError:
            print(f"Could not prune a backup for {path.name}.")

    return stamp
