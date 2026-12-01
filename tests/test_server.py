import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import support
from support import CONFIG, EDITOR, Beacon, ico, png, svg

import branding
import configuration as cfg
import server

NOTES = [{"id": "a", "title": "T", "body": "echo hi\necho bye", "tag": "ssh", "lang": "bash"}]
SECRET = "password" + "=hunter2"


def with_widget(kind, **options):
    return {**CONFIG, "widgets": [{"id": "w", "type": kind, "options": options}]}


class ServerCase(unittest.TestCase):
    files = {"beacon.yaml": cfg.dump(CONFIG), "snippets.yaml": cfg.dump(NOTES)}
    editors = EDITOR
    allowed_hosts = None

    def setUp(self):
        self.b = Beacon(self.files, self.editors, self.allowed_hosts)
        self.addCleanup(self.b.close)
        self.file = self.b.dir / "beacon.yaml"

    def assert_unchanged(self, reply, status):
        self.assertEqual(reply.status, status, reply.body)
        self.assertEqual(self.file.read_bytes(), self.files["beacon.yaml"])
        self.assertTrue(reply.json["error"])


class ReadTests(ServerCase):
    def test_static_allowlist(self):
        for path, mime in {"/": "text/html", "/index.html": "text/html", "/tokens.css": "text/css",
                           "/style.css": "text/css", "/app.js": "text/javascript",
                           "/i18n.js": "text/javascript", "/sw.js": "text/javascript",
                           "/manifest.webmanifest": "application/manifest+json",
                           "/icons/favicon.ico": None, "/icons/app-icon.svg": "image/svg+xml",
                           "/icons/icon-192.png": "image/png"}.items():
            with self.subTest(path=path):
                reply = self.b.get(path)
                self.assertEqual(reply.status, 200)
                self.assertTrue(reply.body)
                if mime:
                    self.assertEqual(reply.headers.get_content_type(), mime)
                self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(reply.headers["Referrer-Policy"], "no-referrer")

    def test_everything_else_is_404(self):
        for path in ("/nope", "/icons/", "/icons", "/server.py", "/../app/server.py", "/icons/../index.html",
                     "/icons/%2e%2e/%2e%2e/app/server.py", "/icons/..%2f..%2fapp%2fserver.py",
                     "/icons/a%00.png", "/icons/%ff.png", "//etc/passwd", "/.git/config", "/app.js/",
                     "/beacon.yaml", "/config/beacon.yaml", "/api/nope", "/brand/nope",
                     "/brand/../beacon.yaml", "http://x/api/config", "/index.html/"):
            with self.subTest(path=path):
                self.assertEqual(self.b.get(path).status, 404)

    def test_head(self):
        for path in ("/", "/app.js", "/api/config", "/brand/icon.svg"):
            with self.subTest(path=path):
                reply = self.b.request("HEAD", path)
                self.assertEqual((reply.status, reply.body), (200, b""))
                self.assertGreater(int(reply.headers["Content-Length"]), 0)

    def test_json_routes(self):
        for path, kind in {"/api/config": dict, "/api/snippets": list, "/api/config/sample": dict,
                           "/api/config/backups": list, "/api/icons": list, "/api/branding": list,
                           "/api/widgets": dict, "/api/status": dict, "/api/me": dict}.items():
            with self.subTest(path=path):
                reply = self.b.get(path)
                self.assertEqual(reply.status, 200)
                self.assertIsInstance(reply.json, kind)
                self.assertEqual(reply.headers["Cache-Control"], "no-store")
        self.assertEqual(set(self.b.get("/api/status").json),
                         {"checked", "now", "status", "sys", "weather", "configError"})

    def test_config_matches_the_file(self):
        self.assertEqual(self.b.get("/api/config").json, cfg.validate(CONFIG))
        self.assertEqual(self.b.get("/api/snippets").json, NOTES)

    def test_healthz(self):
        reply = self.b.get("/healthz")
        self.assertEqual((reply.status, reply.body), (200, b"ok"))

    def test_manifest_uses_the_title(self):
        manifest = self.b.get("/manifest.webmanifest").json
        self.assertEqual((manifest["name"], manifest["short_name"]), ("Test Hub", "Test Hub"))
        static = json.loads((support.ROOT / "www/manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest, {**static, "name": "Test Hub", "short_name": "Test Hub"})

    def test_manifest_shortcuts_and_icons(self):
        manifest = self.b.get("/manifest.webmanifest").json
        self.assertEqual(manifest["start_url"], "/#home")
        self.assertEqual(manifest["shortcuts"], [
            {"name": "Library", "url": "/#library"},
            {"name": "Server", "url": "/#server"},
            {"name": "Notes", "url": "/#notes"},
        ])
        maskable_sizes = set()
        for icon in manifest["icons"]:
            with self.subTest(icon=icon):
                reply = self.b.get(icon["src"])
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.headers["Content-Type"], icon["type"])
                if "maskable" in icon["purpose"].split():
                    self.assertEqual(icon["type"], "image/png")
                    self.assertTrue(branding.valid_png(reply.body))
                    width, height = struct.unpack_from(">II", reply.body, 16)
                    self.assertEqual(icon["sizes"], f"{width}x{height}")
                    maskable_sizes.add((width, height))
        self.assertEqual(maskable_sizes, {(192, 192), (512, 512)})
        self.assertTrue(any("any" in icon["purpose"].split() for icon in manifest["icons"]))

    def test_me(self):
        for login, can in ((EDITOR, True), ("other@example.com", False), (EDITOR.upper(), False), (None, False)):
            with self.subTest(login=login):
                headers = {"Tailscale-User-Login": login} if login else {}
                self.assertEqual(self.b.get("/api/me", **headers).json, {"canEdit": can, "needsSetup": False})

    def test_page_csp(self):
        csp = self.b.get("/").headers["Content-Security-Policy"]
        for part in ("default-src 'self'", "script-src 'self'", "frame-src 'none'", "frame-ancestors 'none'",
                     "base-uri 'none'", "object-src 'none'"):
            self.assertIn(part, csp)
        self.assertNotIn("unsafe", csp)

    def test_csp_adds_only_configured_origins(self):
        self.b.edit("PUT", "/api/config", {
            **with_widget("iframe", url="https://frame.example.com:8443/path;x?y"),
            "theme": {"wallpaper": "https://img.example.com/a.png"}})
        csp = self.b.get("/").headers["Content-Security-Policy"]
        self.assertIn("frame-src https://frame.example.com:8443;", csp)
        self.assertIn("img-src 'self' https://img.example.com;", csp)

    def test_brand_fallbacks_are_sandboxed(self):
        for name, mime in branding.MIMES.items():
            with self.subTest(name=name):
                reply = self.b.get("/brand/" + name)
                found = name in ("icon.svg", "icon-192.png", "icon-512.png", "apple-touch-icon.png", "favicon.ico")
                self.assertEqual(reply.status, 200 if found else 404)
                self.assertEqual(reply.headers["Content-Security-Policy"], "default-src 'none'; sandbox")
                self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(reply.headers["Cache-Control"], "no-store")
                if found:
                    self.assertEqual(reply.headers.get_content_type(), mime)

    def test_icons_are_sandboxed(self):
        self.assertEqual(self.b.get("/icons/app-icon.svg").headers["Content-Security-Policy"],
                         "default-src 'none'; sandbox")

    def test_exports(self):
        for name in ("config", "snippets"):
            for fmt, mime in (("yaml", "text/yaml"), ("json", "application/json")):
                reply = self.b.get(f"/api/{name}/export?format={fmt}")
                self.assertEqual(reply.status, 200)
                self.assertEqual(reply.headers.get_content_type(), mime)
                self.assertIn("attachment", reply.headers["Content-Disposition"])
            self.assertEqual(self.b.get(f"/api/{name}/export?format=xml").status, 400)

    def test_unknown_write_routes(self):
        for method in ("PUT", "POST", "DELETE"):
            self.assertEqual(self.b.edit(method, "/api/nope", b"{}").status, 404)
        self.assertEqual(self.b.request("PATCH", "/api/config").status, 501)

    def test_branding_symlink_is_not_served(self):
        (self.b.dir / "branding").mkdir()
        (self.b.dir / "branding/logo-light.png").symlink_to(self.file)
        self.assertEqual(self.b.get("/brand/logo-light.png").status, 404)


class WriteAuthTests(ServerCase):
    def test_every_write_route_is_protected(self):
        for method, path in (("PUT", "/api/config"), ("PUT", "/api/snippets"), ("POST", "/api/config/import"),
                             ("POST", "/api/config/restore"), ("POST", "/api/snippets/import"),
                             ("POST", "/api/setup"), ("POST", "/api/branding/icon.svg"),
                             ("DELETE", "/api/branding/icon.svg")):
            for change in ({"X_Beacon_Edit": None}, {"Tailscale_User_Login": None}, {"Origin": None},
                           {"Tailscale_User_Login": "other@example.com"},
                           {"Origin": "http://evil.example.com"}):
                with self.subTest(path=path, change=change):
                    self.assert_unchanged(self.b.edit(method, path, b"{}", **change), 403)

    def test_header_value(self):
        for value in ("0", "", "true", "1, 1"):
            self.assert_unchanged(self.b.edit("PUT", "/api/config", CONFIG, X_Beacon_Edit=value), 403)

    def test_identity(self):
        for login in ("", EDITOR.upper(), EDITOR + ",x", "x" + EDITOR):
            self.assert_unchanged(self.b.edit("PUT", "/api/config", CONFIG, Tailscale_User_Login=login), 403)

    def test_bad_origins(self):
        host, port = self.b.host, self.b.port
        for origin in ("null", "", f"http://{host}/", f"http://{host}?x", f"http://127.0.0.1:{port + 1}",
                       "http://127.0.0.1", f"http://localhost:{port}", f"ftp://{host}", f"http://u@{host}",
                       f"http://{host}.evil.com", f"http://{host} http://{host}", host):
            with self.subTest(origin=origin):
                self.assert_unchanged(self.b.edit("PUT", "/api/config", CONFIG, Origin=origin), 403)

    def test_duplicate_headers(self):
        good = self.b.headers()
        body = json.dumps(CONFIG).encode()
        for name in ("X-Beacon-Edit", "Origin", "Tailscale-User-Login", "Host", "Content-Type", "Content-Length"):
            with self.subTest(name=name):
                lines = {"Host": self.b.host, "Content-Length": str(len(body)), **good}
                raw = "PUT /api/config HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in lines.items())
                raw += f"{name}: {lines[name]}\r\n\r\n"
                with socket.create_connection(("127.0.0.1", self.b.port), 10) as s:
                    s.sendall(raw.encode() + body)
                    status = int(s.makefile("rb").readline().split()[1])
                self.assertIn(status, (400, 403, 415))
                self.assertEqual(self.file.read_bytes(), self.files["beacon.yaml"])

    def test_valid_editor(self):
        data = {**CONFIG, "site": {**CONFIG["site"], "title": "Changed"}}
        reply = self.b.edit("PUT", "/api/config", data)
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.json, cfg.validate(data))
        self.assertEqual(self.b.get("/api/config").json["site"]["title"], "Changed")
        self.assertEqual(cfg.load(self.file.read_bytes())["site"]["title"], "Changed")

    def test_proxied_origins(self):
        # Tailscale Serve: HTTPS, HTTPS on a custom port, and plain HTTP on the tailnet.
        for host, origin in (("hub.ts.net", "https://hub.ts.net"), ("hub.ts.net:8443", "https://hub.ts.net:8443"),
                             ("hub.ts.net", "http://hub.ts.net"), ("HUB.ts.net", "http://hub.ts.net"),
                             ("hub.ts.net:443", "https://hub.ts.net"), ("[::1]:4000", "http://[::1]:4000")):
            with self.subTest(origin=origin):
                self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG, Host=host, Origin=origin).status, 200)

    def test_content_types(self):
        body = json.dumps(CONFIG).encode()
        for mime in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", "text/yaml", None):
            with self.subTest(mime=mime):
                self.assert_unchanged(self.b.edit("PUT", "/api/config", body, mime), 415)
        self.assertEqual(self.b.edit("PUT", "/api/config", body, "application/json; charset=utf-8").status, 200)

    def test_body_framing(self):
        for length in ("-1", "x", "1_0", "+5"):
            self.assert_unchanged(self.b.edit("PUT", "/api/config", b"{}", Content_Length=length), 400)
        self.assert_unchanged(self.b.edit("PUT", "/api/config", b"{}", Transfer_Encoding="chunked"), 400)
        self.assert_unchanged(self.b.edit("DELETE", "/api/branding/icon.svg", b"{}"), 400)

    def test_rejections_reach_a_client_that_sent_a_large_body(self):
        # Without draining the request the close resets the connection and the reply is lost.
        body = b" " * (5 * 1024 * 1024)
        for _ in range(3):
            self.assert_unchanged(self.b.edit("PUT", "/api/config", body, Origin="http://evil.example.com"), 403)
            self.assert_unchanged(self.b.edit("PUT", "/api/config", body), 413)
            self.assertEqual(self.b.edit("PUT", "/api/nope", body).status, 404)


class HostTests(ServerCase):
    """DNS rebinding: Origin and Host agree, but the name is not one of ours."""

    ROUTES = (("PUT", "/api/config"), ("PUT", "/api/snippets"), ("POST", "/api/config/import"),
              ("POST", "/api/config/restore"), ("POST", "/api/snippets/import"), ("POST", "/api/setup"),
              ("POST", "/api/branding/icon.svg"), ("DELETE", "/api/branding/icon.svg"))
    ALLOWED = ("localhost", "localhost:4000", "LOCALHOST:4000", "127.0.0.1:4000", "[::1]", "[::1]:4000",
               "home.ts.net", "home.ts.net:8443",
               "home.ts.net:3002", "HOME.ts.net:8443",
               "hub.example.com", "hub.example.com:8443", "HUB.example.com")
    BLOCKED = ("evil.example.com", "evil.example.com:4000", "ts.net", "evilts.net", "x.ts.net.evil.com",
               "localhost.evil.com", "127.0.0.1.evil.com", "hub.example.com.evil.com", "sub.hub.example.com",
               "192.168.1.10:4000", "127.0.0.2", "0.0.0.0:4000", "[::2]:4000", "[::ffff:127.0.0.1]",
               "evil.com/.ts.net", "evil.com?.ts.net", "evil.com#.ts.net", "evil.com:1.ts.net",
               "u@x.ts.net", "evil.com,x.ts.net", "localhost:99999", "localhost:x", "")

    def save(self, host, scheme="http"):
        return self.b.edit("PUT", "/api/config", CONFIG, Host=host, Origin=f"{scheme}://{host}")

    def can_edit(self, host):
        return self.b.get("/api/me", **{"Host": host, "Tailscale-User-Login": EDITOR}).json["canEdit"]

    def test_allowed(self):
        for host in self.ALLOWED:
            with self.subTest(host=host):
                self.assertTrue(self.can_edit(host))
                self.assertEqual(self.save(host).status, 200)

    def test_tailscale_https(self):
        for host in ("home.ts.net:8443", "home.ts.net:3002"):
            self.assertEqual(self.save(host, "https").status, 200)

    def test_blocked(self):
        for host in self.BLOCKED:
            with self.subTest(host=host):
                reply = self.save(host)
                self.assert_unchanged(reply, 403)
                self.assertIn("BEACON_ALLOWED_HOSTS", reply.json["error"])
                self.assertEqual(reply.headers.get_content_type(), "application/json")
                self.assertFalse(self.can_edit(host))

    def test_every_write_route(self):
        for method, path in self.ROUTES:
            with self.subTest(method=method, path=path):
                reply = self.b.edit(method, path, b"{}", Host="evil.example.com", Origin="http://evil.example.com")
                self.assert_unchanged(reply, 403)
                self.assertIn("hostname", reply.json["error"])

    def test_the_allowlist_does_not_replace_the_origin_check(self):
        for origin in ("http://evil.example.com", "http://localhost"):
            self.assert_unchanged(
                self.b.edit("PUT", "/api/config", CONFIG, Host="hub.ts.net", Origin=origin), 403)

    def test_missing_or_repeated_host_cannot_edit(self):
        for lines in ("", "Host: localhost\r\nHost: localhost\r\n"):
            with self.subTest(lines=lines), socket.create_connection(("127.0.0.1", self.b.port), 10) as s:
                s.sendall(f"GET /api/me HTTP/1.0\r\n{lines}Tailscale-User-Login: {EDITOR}\r\n\r\n".encode())
                body = s.makefile("rb").read().partition(b"\r\n\r\n")[2]
                self.assertIs(json.loads(body)["canEdit"], False)

    def test_reads_work_from_any_host(self):
        for path in ("/", "/app.js", "/api/config", "/api/snippets", "/api/status", "/api/me", "/api/widgets",
                     "/api/config/export", "/manifest.webmanifest", "/brand/icon.svg", "/healthz"):
            with self.subTest(path=path):
                self.assertEqual(self.b.get(path, Host="evil.example.com").status, 200)

    def test_site_host_follows_the_configuration(self):
        data = {**CONFIG, "site": {**CONFIG["site"], "host": "new.example.com"}}
        self.assertEqual(self.b.edit("PUT", "/api/config", data).status, 200)
        self.assertTrue(self.can_edit("new.example.com"))
        self.assertFalse(self.can_edit("hub.example.com"))


class AllowedHostsTests(HostTests):
    files = {"beacon.yaml": cfg.dump({**CONFIG, "site": {"title": "T"}}), "snippets.yaml": cfg.dump(NOTES)}
    allowed_hosts = " Home.lan , hub.example.com:9000,192.168.1.20:4000,fd00::1,[fd00::2]:4000,,*.wild.lan,http://bad.lan"
    ALLOWED = HostTests.ALLOWED + ("home.lan", "home.lan:4000", "192.168.1.20", "[fd00::1]:4000", "[fd00:0::2]")
    BLOCKED = HostTests.BLOCKED + ("x.home.lan", "a.wild.lan", "bad.lan", "http")

    def test_site_host_follows_the_configuration(self):
        data = {**CONFIG, "site": {"host": "new.example.com"}}
        self.assertEqual(self.b.edit("PUT", "/api/config", data).status, 200)
        for host in ("new.example.com", "hub.example.com", "home.lan"):
            self.assertTrue(self.can_edit(host))


class NoEditorsTests(ServerCase):
    editors = ""

    def test_empty_list_disables_writes(self):
        self.assert_unchanged(self.b.edit("PUT", "/api/config", CONFIG), 403)
        self.assert_unchanged(self.b.edit("PUT", "/api/config", CONFIG, Tailscale_User_Login=""), 403)
        self.assertFalse(self.b.get("/api/me").json["canEdit"])


class OpenEditingTests(ServerCase):
    editors = None

    def test_unset_list_still_requires_csrf_headers(self):
        self.assertTrue(self.b.get("/api/me").json["canEdit"])
        self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG, Tailscale_User_Login=None).status, 200)
        for change in ({"X_Beacon_Edit": None}, {"Origin": "http://evil.example.com"}):
            self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG, **change).status, 403)


class SaveTests(ServerCase):
    def test_invalid_configurations(self):
        tile = {"id": "i", "name": "I"}
        for data in ({**CONFIG, "widgets": [{"id": "w", "type": "clock", "title": SECRET}]},
                     with_widget("clock", apiKey="x"),
                     with_widget("bookmarks", links=[{"name": "n", "href": "javascript:alert(1)"}]),
                     {"sections": [{"id": "s", "name": "S", "items": [{**tile, "href": "javascript:alert(1)"}]}]},
                     {**CONFIG, "theme": {"preset": "nope"}}, {"site": {"timezone": "x" * 300}}, [], None, 5):
            with self.subTest(data=data):
                self.assert_unchanged(self.b.edit("PUT", "/api/config", json.dumps(data)), 400)

    def test_malformed_json(self):
        for body in (b"", b"{", b"\xff", b'{"a":1,"a":2}', b"[" * 100000, b'{"site":{"title":"\\ud800"}}'):
            with self.subTest(body=body[:10]):
                self.assert_unchanged(self.b.edit("PUT", "/api/config", body), 400)

    def test_old_theme_is_migrated_on_save(self):
        reply = self.b.edit("PUT", "/api/config", {**CONFIG, "theme": {"preset": "nord"}})
        self.assertEqual(reply.json["theme"]["preset"], "graphite")

    def test_snippets(self):
        notes = [{**NOTES[0], "title": "New"}]
        self.assertEqual(self.b.edit("PUT", "/api/snippets", notes).json, notes)
        self.assertEqual(self.b.get("/api/snippets").json, notes)
        reply = self.b.edit("PUT", "/api/snippets", [{**NOTES[0], "body": SECRET}])
        self.assertEqual(reply.status, 400)
        self.assertEqual(self.b.get("/api/snippets").json, notes)

    def test_malformed_import_leaves_the_configuration_unchanged(self):
        for text in ("site:\n  title: [x\n", "site: !!int ''\n", "a: &x 1\nsite: *x\n", "site: {title: A, title: B}",
                     "site: !!bool zz", "site: 2020-99-99"):
            with self.subTest(text=text):
                before = self.b.get("/api/config").json
                reply = self.b.edit("POST", "/api/config/import", text, "text/yaml")
                self.assert_unchanged(reply, 400)
                self.assertIn("line", reply.json["error"])
                self.assertEqual(self.b.get("/api/config").json, before)
                self.assertEqual(self.b.get("/api/config/backups").json, [])

    def test_round_trip(self):
        rich = {**CONFIG, "site": {**CONFIG["site"], "title": "é: # 'q' \"d\" 😀 \x85  yes"},
                "theme": {"preset": "ember", "mode": "dark", "wallpaper": "brand:wallpaper", "blur": False},
                "widgets": [{"id": "n", "type": "notes", "title": "- x", "options": {"ids": ["a", "123"], "limit": 3}}]}
        saved = self.b.edit("PUT", "/api/config", rich).json
        self.assertEqual(saved["site"]["title"], rich["site"]["title"])
        for fmt, mime in (("yaml", "text/yaml"), ("json", "application/json")):
            with self.subTest(fmt=fmt):
                exported = self.b.get(f"/api/config/export?format={fmt}").body
                self.b.edit("PUT", "/api/config", CONFIG)
                self.assertEqual(self.b.edit("POST", "/api/config/import", exported, mime).json, saved)
                self.assertEqual(self.b.get("/api/config").json, saved)
                self.assertEqual(self.b.get(f"/api/config/export?format={fmt}").body, exported)

    def test_snippets_round_trip(self):
        notes = [{**NOTES[0], "body": "  a\n\n\tb: c\r\n# d \né\x85"}]
        self.assertEqual(self.b.edit("PUT", "/api/snippets", notes).json, notes)
        for fmt, mime in (("yaml", "text/yaml"), ("json", "application/json")):
            exported = self.b.get(f"/api/snippets/export?format={fmt}").body
            self.b.edit("PUT", "/api/snippets", [])
            self.assertEqual(self.b.edit("POST", "/api/snippets/import", exported, mime).json, notes)

    def test_concurrent_conditional_saves_have_one_winner(self):
        etag = self.b.get("/api/config").headers["ETag"]
        statuses = []
        threads = [threading.Thread(target=lambda: statuses.append(
            self.b.edit("PUT", "/api/config", CONFIG, If_Match=etag).status)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(statuses), [200] + [412] * 7)


class RevisionTests(ServerCase):
    def test_stale_revision(self):
        for path, body in (("/api/config", CONFIG), ("/api/snippets", NOTES)):
            with self.subTest(path=path):
                first = self.b.get(path).headers["ETag"]
                saved = self.b.edit("PUT", path, body, If_Match=first)
                self.assertEqual(saved.status, 200)
                self.assertNotEqual(saved.headers["ETag"], first)
                self.assertEqual(saved.headers["ETag"], self.b.get(path).headers["ETag"])
                self.assertEqual(self.b.edit("PUT", path, body, If_Match=first).status, 412)
                self.assertEqual(self.b.edit("PUT", path, body, If_Match=saved.headers["ETag"]).status, 200)
                self.assertEqual(self.b.edit("PUT", path, body).status, 200)

    def test_hand_edit_before_the_reload(self):
        etag = self.b.get("/api/config").headers["ETag"]
        self.file.write_bytes(b"site: {title: By hand}\n")
        self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG, If_Match=etag).status, 412)
        self.assertIn(b"By hand", self.file.read_bytes())

    def test_reload(self):
        self.file.write_bytes(b"site: {title: By hand}\n")
        self.assertTrue(self.b.wait_for(
            lambda: self.b.get("/api/config").json["site"]["title"] == "By hand"))

    def test_broken_file_keeps_the_last_good_configuration(self):
        self.file.write_bytes(b"site:\n  title: [x\n")
        self.assertTrue(self.b.wait_for(lambda: self.b.get("/api/status").json["configError"]))
        self.assertIn("line", self.b.get("/api/status").json["configError"])
        reply = self.b.get("/api/config")
        self.assertEqual(reply.json, cfg.validate(CONFIG))
        # The stale copy must not authorize a conditional overwrite of the newer file.
        self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG, If_Match=reply.headers["ETag"]).status, 412)
        self.assertEqual(self.b.edit("POST", "/api/config/import", CONFIG).status, 200)
        self.assertEqual(self.b.get("/api/status").json["configError"], "")

    def test_a_crashing_scalar_does_not_stop_the_reload_thread(self):
        self.file.write_bytes(b"site: !!int ''\n")
        self.assertTrue(self.b.wait_for(lambda: self.b.get("/api/status").json["configError"]))
        self.file.write_bytes(b"site: {title: Recovered}\n")
        self.assertTrue(self.b.wait_for(
            lambda: self.b.get("/api/config").json["site"]["title"] == "Recovered"))


class BrokenStartTests(ServerCase):
    files = {"beacon.yaml": b"site: !!int ''\n"}

    def test_starts_with_an_error(self):
        self.assertIn("line 1", self.b.get("/api/status").json["configError"])
        self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG).status, 200)


class OversizedFileTests(ServerCase):
    files = {"beacon.yaml": b"#" * (cfg.LIMIT + 1)}

    def test_import_recovers(self):
        self.assertIn("exceeds", self.b.get("/api/status").json["configError"])
        self.assertEqual(self.b.edit("POST", "/api/config/import", CONFIG).status, 200)
        self.assertEqual(self.b.get("/api/status").json["configError"], "")


class BackupTests(ServerCase):
    def test_restore(self):
        self.b.edit("PUT", "/api/config", {**CONFIG, "site": {**CONFIG["site"], "title": "Second"}})
        names = self.b.get("/api/config/backups").json
        self.assertEqual(len(names), 1)
        reply = self.b.edit("POST", "/api/config/restore", {"name": names[0]})
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.json, cfg.validate(CONFIG))
        self.assertEqual(len(self.b.get("/api/config/backups").json), 2)

    def test_only_twenty_are_kept(self):
        for _ in range(23):
            self.assertEqual(self.b.edit("PUT", "/api/config", CONFIG).status, 200)
        names = self.b.get("/api/config/backups").json
        self.assertEqual(len(names), 20)
        self.assertEqual(names, sorted(names, reverse=True))

    def test_bad_names(self):
        backups = self.b.dir / "backups"
        backups.mkdir()
        (backups / "20260101T000000000000Z.yaml").symlink_to(self.file)
        (backups / "notes.yaml").write_bytes(self.files["beacon.yaml"])
        for name in ("../beacon.yaml", "notes.yaml", "20260101T000000000000Z.yaml",
                     "20260102T000000000000Z.yaml", "/etc/passwd"):
            with self.subTest(name=name):
                self.assert_unchanged(self.b.edit("POST", "/api/config/restore", {"name": name}), 404)
        for body in ({}, {"name": ""}, {"name": 5}, {"name": "x", "y": 1}, []):
            self.assert_unchanged(self.b.edit("POST", "/api/config/restore", body), 400)

    def test_invalid_backup_is_not_applied(self):
        backups = self.b.dir / "backups"
        backups.mkdir()
        (backups / "20260101T000000000000Z.yaml").write_bytes(b"site: [x\n")
        self.assert_unchanged(
            self.b.edit("POST", "/api/config/restore", {"name": "20260101T000000000000Z.yaml"}), 400)


class SetupTests(ServerCase):
    files = {}

    def test_empty(self):
        self.assertTrue(self.b.get("/api/me").json["needsSetup"])
        self.assertEqual(self.b.edit("POST", "/api/setup", {"choice": "nope"}).status, 400)
        self.assertTrue(self.b.get("/api/me").json["needsSetup"])
        self.assertEqual(self.b.edit("POST", "/api/setup", {"choice": "empty"}).json, {"ok": True})
        self.assertFalse(self.b.get("/api/me").json["needsSetup"])
        self.assertEqual(self.b.edit("POST", "/api/setup", {"choice": "empty"}).status, 409)

    def test_sample(self):
        self.assertEqual(self.b.edit("POST", "/api/setup", {"choice": "sample"}).status, 200)
        self.assertEqual(self.b.get("/api/config").json, self.b.get("/api/config/sample").json)
        self.assertTrue(self.b.get("/api/snippets").json)

    def test_existing_notes_are_kept(self):
        self.b.edit("PUT", "/api/snippets", NOTES)
        self.assertEqual(self.b.edit("POST", "/api/setup", {"choice": "sample"}).status, 200)
        self.assertEqual(self.b.get("/api/snippets").json, NOTES)


class UploadTests(ServerCase):
    def upload(self, name, body, mime=None):
        return self.b.edit("POST", "/api/branding/" + name, body, mime or branding.MIMES[name])

    def test_svg(self):
        body = svg('<defs><linearGradient id="g"/></defs><rect fill="url(#g)" width="1" height="1"/>')
        self.assertEqual(self.upload("icon.svg", body).json, {"ok": True})
        reply = self.b.get("/brand/icon.svg")
        self.assertEqual(reply.body, body)
        self.assertEqual(reply.headers["Content-Security-Policy"], "default-src 'none'; sandbox")
        self.assertEqual(self.b.get("/api/branding").json, ["icon.svg"])

    def test_unsafe_svg(self):
        for body in (svg(attrs='onload="alert(1)"'), svg(attrs='ONLOAD="alert(1)"'),
                     svg('<g onclick="x"/>'), svg("<script>alert(1)</script>"), svg("<style>*{}</style>"),
                     svg("<foreignObject/>"), svg('<image href="https://a/x.png"/>'), svg('<a href="#x"/>'),
                     svg('<animate attributeName="href"/>'), svg('<use href="https://a/x#y"/>'),
                     svg('<use xmlns:x="http://www.w3.org/1999/xlink" x:href="javascript:alert(1)"/>'),
                     svg('<rect style="fill:red"/>'), svg('<rect fill="url(https://a/x)"/>'),
                     svg('<rect fill="u\\72l(https://a/x)"/>'), svg("<rect mask=\"image-set('https://a/x' 1x)\"/>"),
                     svg('<g xmlns="http://www.w3.org/1999/xhtml"/>'), b"<svg/>", b"<html/>", b"not xml", b"",
                     b'<!DOCTYPE svg [<!ENTITY a "b">]>' + svg(), b'<?xml-stylesheet href="x"?>' + svg(),
                     b'<?xml version="1.0" encoding="nope"?>' + svg(), svg("<g>" * 70 + "</g>" * 70),
                     svg("<g/>" * 10001)):
            with self.subTest(body=body[:80]):
                self.assertEqual(self.upload("icon.svg", body).status, 400)
        self.assertEqual(self.b.get("/api/branding").json, [])

    def test_png_installs_every_size(self):
        self.assertEqual(self.upload("icon-512.png", png()).status, 200)
        self.assertEqual(set(self.b.get("/api/branding").json),
                         {"icon-512.png", "icon-192.png", "apple-touch-icon.png"})

    def test_type_must_match_the_name(self):
        self.assertEqual(self.upload("icon.svg", svg(), "image/png").status, 415)
        self.assertEqual(self.upload("icon-192.png", png(), "image/svg+xml").status, 415)
        self.assertEqual(self.upload("icon-192.png", svg()).status, 400)
        self.assertEqual(self.upload("wallpaper.jpg", png()).status, 400)
        self.assertEqual(self.upload("wallpaper.webp", png()).status, 400)

    def test_unknown_names(self):
        for name in ("nope.png", "../beacon.yaml", "icon.svg/", "", "..%2fx.png"):
            with self.subTest(name=name):
                self.assertEqual(self.upload(name, svg(), "image/svg+xml").status, 400)

    def test_size_limit(self):
        self.assertEqual(self.upload("icon-192.png", b"x" * (1024 * 1024 + 1)).status, 413)
        self.assertEqual(self.upload("wallpaper.png", b"x" * (4 * 1024 * 1024 + 1)).status, 413)

    def test_delete_keeps_a_backup(self):
        self.upload("logo-light.png", png())
        self.assertEqual(self.b.edit("DELETE", "/api/branding/logo-light.png").json, {"ok": True})
        self.assertEqual(self.b.get("/brand/logo-light.png").status, 404)
        saved = list((self.b.dir / "backups/branding").iterdir())
        self.assertEqual([p.read_bytes() for p in saved], [png()])

    def test_symlink_is_not_followed(self):
        (self.b.dir / "branding").mkdir()
        (self.b.dir / "branding/icon.svg").symlink_to(self.file)
        self.assert_unchanged(self.upload("icon.svg", svg()), 400)
        self.assert_unchanged(self.b.edit("DELETE", "/api/branding/icon.svg"), 400)


class ImageTests(unittest.TestCase):
    def test_png(self):
        good = png()
        self.assertTrue(branding.valid_png(good))
        for bad in (b"", good[:-1], good + b"x", good.replace(b"IDAT", b"IDAX"), png(rows=b"\0" * 7),
                    png(rows=b"\0" * 5), good[:8] + good[33:]):
            self.assertFalse(branding.valid_png(bad))

    def test_png_inflate_bomb(self):
        self.assertFalse(branding.valid_png(png(rows=b"\0" * 10_000_000)))
        with self.assertRaises(ValueError):
            branding.valid_png(png(9000, 1))
        with self.assertRaises(ValueError):
            branding.valid_png(png(0, 1))

    def test_truncation_never_crashes(self):
        for check, data in ((branding.valid_png, png()), (branding.valid_ico, ico([png()])),
                            (branding.valid_jpeg, b"\xff\xd8\xff\xc0\0\x0b\x08\0\1\0\1\1\1\x11\0\xff\xda\0\2xx\xff\xd9"),
                            (branding.valid_webp, b"RIFF\x12\0\0\0WEBPVP8L\x06\0\0\0\x2f\0\0\0\0\0")):
            self.assertTrue(check(data), check.__name__)
            for size in range(len(data)):
                self.assertFalse(check(data[:size]), (check.__name__, size))

    def test_ico(self):
        self.assertTrue(branding.valid_ico(ico([png(), png(3, 3)])))
        self.assertFalse(branding.valid_ico(ico([b"x" * 50])))

    def test_ico_entries_cannot_share_one_image(self):
        shared = ico([png()] * 64, [6 + 16 * 64] * 64) + b"\0" * 8
        with mock.patch.object(branding, "valid_png", return_value=True) as check:
            self.assertFalse(branding.valid_ico(shared))
        self.assertLess(check.call_count, 64)


class FeedTests(unittest.TestCase):
    BLOCKED = ("127.0.0.1", "127.1.2.3", "0.0.0.0", "10.0.0.1", "172.16.0.1", "172.31.255.255", "192.168.1.1",
               "100.64.0.1", "169.254.169.254", "192.0.0.1", "192.0.2.1", "198.18.0.1", "198.51.100.1",
               "203.0.113.1", "192.88.99.1", "224.0.0.1", "240.0.0.1", "255.255.255.255",
               "::", "::1", "fe80::1", "fe80::1%eth0", "fc00::1", "fd12:3456:789a::1", "ff02::1", "fec0::1",
               "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "::ffff:192.168.0.1",
               "::ffff:100.64.0.1", "::ffff:7f00:1", "::127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::",
               "2001::1", "2001:db8::1", "3fff::1", "", "x", "127.1", "2130706433", "0x7f000001")
    ALLOWED = ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8")

    def address(self, ip, port=80):
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return (family, socket.SOCK_STREAM, 6, "", (ip, port))

    def test_vet_ip(self):
        for ip in self.BLOCKED:
            with self.subTest(ip=ip):
                self.assertFalse(server.vet_ip(ip))
        for ip in self.ALLOWED:
            with self.subTest(ip=ip):
                self.assertTrue(server.vet_ip(ip))

    def test_allow_private(self):
        with mock.patch.object(server, "RSS_ALLOW_PRIVATE", True):
            self.assertTrue(server.vet_ip("192.168.1.1"))
            for ip in ("0.0.0.0", "224.0.0.1", "::", "ff02::1", "::ffff:0.0.0.0"):
                self.assertFalse(server.vet_ip(ip))

    def test_blocked_before_connecting(self):
        for ips in (["127.0.0.1"], ["8.8.8.8", "10.0.0.1"], ["::ffff:127.0.0.1"], []):
            with self.subTest(ips=ips), \
                    mock.patch.object(server, "resolve_addresses", return_value=[self.address(ip) for ip in ips]), \
                    mock.patch.object(server.socket, "socket") as sock:
                self.assertEqual(server.fetch_rss_feed("http://feed.example.com/", 5), {"error": "blocked"})
                sock.assert_not_called()

    def test_port_must_match_the_scheme(self):
        with mock.patch.object(server, "resolve_addresses") as resolve:
            for url in ("http://example.com:8080/", "https://example.com:80/", "http://example.com:443/"):
                self.assertEqual(server.fetch_rss_feed(url, 5), {"error": "blocked"})
            resolve.assert_not_called()

    def test_redirects_are_revetted(self):
        response = mock.Mock(status=302)
        for location, expected in (("http://127.0.0.1/", "blocked"), ("http://[::1]/", "blocked"),
                                   ("http://169.254.169.254/latest", "blocked"), ("file:///etc/passwd", "unavailable"),
                                   ("http://a b/", "unavailable"), (None, "unavailable")):
            response.getheader.return_value = location
            real = server.fetch_response
            calls = []

            def fetch(url, deadline, **options):
                calls.append(url)
                if len(calls) > 1:
                    return real(url, deadline, **options)
                first = mock.MagicMock()
                first.__enter__.return_value = response
                return first

            with self.subTest(location=location), mock.patch.object(server, "fetch_response", fetch):
                self.assertEqual(server.fetch_rss_feed("http://example.com/", 5), {"error": expected})

    def test_redirect_limit(self):
        fetch = mock.MagicMock()
        response = fetch.return_value.__enter__.return_value
        response.status, response.getheader.return_value = 302, "/again"
        with mock.patch.object(server, "fetch_response", fetch):
            self.assertEqual(server.fetch_rss_feed("http://example.com/", 5), {"error": "unavailable"})
        self.assertEqual(fetch.call_count, 4)

    def feed(self, body, limit=5):
        fetch = mock.MagicMock()
        response = fetch.return_value.__enter__.return_value
        response.status, response.read.return_value = 200, body
        with mock.patch.object(server, "fetch_response", fetch):
            return server.fetch_rss_feed("http://example.com/", limit)

    def test_feeds(self):
        rss = (b"<rss><channel><title>T</title><item><title>&lt;b&gt;One&lt;/b&gt;</title><link>https://a/1</link></item>"
               b"<item><title>Two</title><link>javascript:alert(1)</link></item></channel></rss>")
        self.assertEqual(self.feed(rss), {"title": "T", "items": [
            {"title": "One", "link": "https://a/1", "date": ""}, {"title": "Two", "link": "", "date": ""}]})
        self.assertEqual(len(self.feed(rss, 1)["items"]), 1)
        atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title><entry><title>E</title>'
                b'<link href="https://a/e"/><updated>2026</updated></entry></feed>')
        self.assertEqual(self.feed(atom), {"title": "A", "items": [
            {"title": "E", "link": "https://a/e", "date": "2026"}]})

    def test_bad_feeds(self):
        for body in (b"", b"<rss>", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>', b"<a>" * 70 + b"</a>" * 70,
                     b'<?xml version="1.0" encoding="nope"?><rss/>', b"x" * (server.RSS_LIMIT + 1)):
            with self.subTest(body=body[:30]):
                self.assertEqual(self.feed(body), {"error": "unavailable"})


class FetchTests(unittest.TestCase):
    """Outbound requests against a loopback listener."""

    def setUp(self):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.listener.close)
        self.port = self.listener.getsockname()[1]
        self.seen = []
        thread = threading.Thread(target=self.serve, daemon=True)
        thread.start()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn:
                self.seen.append(conn.recv(65536))
                conn.sendall(b"HTTP/1.1 204 No Content\r\n\r\n")

    def test_non_ascii_paths_are_encoded(self):
        self.assertTrue(server.probe_once(f"http://127.0.0.1:{self.port}/café?q=é&x=%20")["up"])
        self.assertTrue(self.seen[0].startswith(b"GET /caf%C3%A9?q=%C3%A9&x=%20 HTTP/1.1\r\n"))

    def test_skips_addresses_it_cannot_use(self):
        good = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", self.port))
        unsupported = (9999, socket.SOCK_STREAM, 6, "", ("::1", self.port, 0, 0))
        with mock.patch.object(server, "resolve_addresses", return_value=[unsupported, good]):
            self.assertTrue(server.probe_once(f"http://example.com:{self.port}/")["up"])

    def test_one_dead_address_does_not_use_the_whole_deadline(self):
        real = socket.socket

        class Sock(real):
            def connect(self, address):
                if address[0] == "192.0.2.1":      # never answers; nothing is sent
                    time.sleep(self.gettimeout())
                    raise TimeoutError
                super().connect(address)

        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, self.port))
                     for ip in ("192.0.2.1", "127.0.0.1")]
        with mock.patch.object(server, "resolve_addresses", return_value=addresses), \
                mock.patch.object(server.socket, "socket", Sock):
            with server.fetch_response(f"http://example.com:{self.port}/", time.monotonic() + 1) as response:
                self.assertEqual(response.status, 204)

    def test_host_header_omits_the_default_https_port(self):
        good = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", self.port))
        plain = mock.Mock()
        plain.wrap_socket.side_effect = lambda sock, server_hostname: sock
        with mock.patch.object(server, "resolve_addresses", return_value=[good]), \
                mock.patch.object(server, "TLS", plain):
            with server.fetch_response("https://example.com/", time.monotonic() + 5):
                pass
        self.assertIn(b"\r\nHost: example.com\r\n", self.seen[0])

    def test_unexpected_probe_errors_are_contained(self):
        with mock.patch.object(server, "fetch_response", side_effect=AttributeError):
            self.assertFalse(server.probe_once("http://example.com/")["up"])


class ReloadTests(unittest.TestCase):
    def test_an_unreadable_file_is_retried(self):
        cfg.DIRECTORY.mkdir(exist_ok=True)
        cfg.CONFIG.write_bytes(b"site: {title: Readable}\n")
        self.addCleanup(server.reload_files)
        self.addCleanup(cfg.CONFIG.unlink)
        with mock.patch.object(cfg, "read_limited", side_effect=PermissionError("denied")):
            server.reload_files()
        self.assertIn("denied", server.config_error)
        server.reload_files()
        self.assertEqual((server.config_error, server.config["site"]["title"]), ("", "Readable"))



class WeatherTests(unittest.TestCase):
    def test_retry_wait_backs_off_on_overload(self):
        busy = server.WeatherFetchError("busy", status=503)
        limited = server.WeatherFetchError("limited", status=429)
        other = server.WeatherFetchError("error", status=500)
        self.assertEqual(server.weather_retry_wait(busy, 1), 30)
        self.assertEqual(server.weather_retry_wait(busy, 2), 60)
        self.assertEqual(server.weather_retry_wait(limited, 6), 900)
        self.assertEqual(server.weather_retry_wait(other, 3), 120)
        self.assertEqual(server.weather_retry_wait(ValueError("nope"), 1), 120)

    def test_fetch_weather_includes_the_http_status(self):
        fetch = mock.MagicMock()
        response = fetch.return_value.__enter__.return_value
        response.status = 503
        with mock.patch.object(server, "fetch_response", fetch):
            with self.assertRaises(server.WeatherFetchError) as raised:
                server.fetch_weather("latitude=1&longitude=2")
        self.assertEqual(raised.exception.status, 503)
        self.assertIn("503", str(raised.exception))

    def test_fetch_weather_parses_a_successful_body(self):
        body = json.dumps({
            "current": {"temperature_2m": 10.2, "weather_code": 1, "is_day": 1},
            "daily": {"temperature_2m_max": [12.0], "temperature_2m_min": [8.0]},
        }).encode()
        fetch = mock.MagicMock()
        response = fetch.return_value.__enter__.return_value
        response.status, response.read.return_value = 200, body
        with mock.patch.object(server, "fetch_response", fetch):
            data = server.fetch_weather("latitude=1&longitude=2")
        self.assertEqual(data["current"]["weather_code"], 1)


class MainTests(unittest.TestCase):
    def test_server_script_starts_and_stops(self):
        # No weather, checks or feeds are configured, so the background loops stay offline.
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as temp:
            env = {**os.environ, "PORT": str(port), "BIND": "127.0.0.1", "BEACON_CONFIG_DIR": temp}
            process = subprocess.Popen([sys.executable, str(support.APP / "server.py")], env=env)
            try:
                end = time.monotonic() + 10
                while True:
                    try:
                        socket.create_connection(("127.0.0.1", port), 1).close()
                        break
                    except OSError:
                        self.assertLess(time.monotonic(), end, "The server did not start.")
                        time.sleep(0.05)
                process.send_signal(signal.SIGTERM)
                self.assertEqual(process.wait(5), 0)
            finally:
                process.kill()
                process.wait()


if __name__ == "__main__":
    unittest.main()
