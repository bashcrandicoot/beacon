import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support
import configuration as cfg


def widget(kind, **options):
    return {"widgets": [{"id": "w", "type": kind, "options": options}]}


class Case(unittest.TestCase):
    def ok(self, data):
        return cfg.validate(data)

    def bad(self, data, message=""):
        with self.assertRaisesRegex(ValueError, message):
            cfg.validate(data)

    def options(self, kind, **options):
        return self.ok(widget(kind, **options))["widgets"][0]["options"]


class SiteTests(Case):
    def test_defaults(self):
        data = self.ok({})
        self.assertEqual(set(data), {"site", "sections", "widgets", "theme", "branding"})
        self.assertEqual(data["site"]["title"], "Beacon")
        self.assertEqual([w["id"] for w in data["widgets"]], ["clock", "system"])

    def test_weather_adds_a_default_widget(self):
        data = self.ok({"site": {"weather": {"lat": 1, "lon": 2, "place": "X"}}})
        self.assertEqual([w["id"] for w in data["widgets"]], ["clock", "weather", "system"])
        self.assertEqual(data["site"]["weather"]["units"], "celsius")

    def test_validation_is_idempotent(self):
        once = self.ok(support.CONFIG)
        self.assertEqual(self.ok(once), once)

    def test_rejects_non_mappings_and_unknown_fields(self):
        for data in (None, [], "x", {"extra": 1}, {"site": None}, {"site": {"nope": 1}},
                     {"site": {"apiKey": "x"}}):
            with self.subTest(data=data):
                self.bad(data)

    def test_site_values(self):
        for site in ({"title": " "}, {"title": 5}, {"title": "a\nb"}, {"title": "\ud800"},
                     {"title": "x" * 2049}, {"host": "a/b"}, {"host": "-a"}, {"host": "a..b"},
                     {"host": "a" * 64}, {"accent": "red"}, {"background": "../secret.png"},
                     {"background": "https://example.com/a.png"}):
            with self.subTest(site=site):
                self.bad({"site": site})

    def test_timezones(self):
        self.ok({"site": {"timezone": "America/New_York"}})
        for name in ("Nope/Nope", "America", "../../etc/passwd", "/etc/passwd", "a" * 300, "."):
            with self.subTest(name=name):
                self.bad({"site": {"timezone": name}}, "IANA timezone")
                self.bad(widget("clock", timezone=name), "Invalid timezone")

    def test_timezone_io_errors_are_validation_errors(self):
        with mock.patch.object(cfg, "ZoneInfo", side_effect=IsADirectoryError):
            self.bad({"site": {"timezone": "America"}}, "IANA timezone")
            self.bad(widget("clock", timezone="America"), "Invalid timezone")

    def test_weather_range(self):
        for lat in (91, -91, True, "1", None, float("nan"), float("inf"), 10 ** 400):
            with self.subTest(lat=str(lat)[:8]):
                self.bad({"site": {"weather": {"lat": lat, "lon": 0, "place": "X"}}}, "lat")

    def test_disks(self):
        self.ok({"site": {"disks": [{"label": "Media", "path": "/disk/media"}]}})
        for path in ("disk", "/disk/../etc", "/disk/./x", "/", "/a//b", "/a b"):
            with self.subTest(path=path):
                self.bad({"site": {"disks": [{"label": "D", "path": path}]}})


class SectionTests(Case):
    def item(self, **values):
        return {"site": {"host": "h.example.com"}, "sections": [
            {"id": "s", "name": "S", "items": [{"id": "i", "name": "I", **values}]}]}

    def test_duplicate_and_invalid_ids(self):
        self.bad({"sections": [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]}, "unique")
        self.bad(self.item(id="s"), "unique")
        for ident in ("A", "a b", "", "a" * 65, "é"):
            with self.subTest(ident=ident):
                self.bad(self.item(id=ident))

    def test_tab_and_style(self):
        self.bad({"sections": [{"id": "a", "name": "A", "tab": "nope"}]}, "tab or style")
        self.bad({"sections": [{"id": "a", "name": "A", "style": "nope"}]}, "tab or style")

    def test_booleans_and_icons(self):
        self.ok(self.item(external=True, icon="icons/a b.png"))
        self.bad(self.item(external="yes"), "true or false")
        self.bad(self.item(fill=1), "true or false")
        for icon in ("icons/../x.png", "icons/a/b.png", "icons/a.html", "/icons/a.png", "icons/a.png\n"):
            with self.subTest(icon=icon):
                self.bad(self.item(icon=icon))

    def test_distinct_check_limit(self):
        def sections(distinct):
            return {"sections": [{"id": f"s{n}", "name": "S", "items": [
                {"id": f"i{n}-{m}", "name": "I", "check": f"http://127.0.0.1/{(n * 100 + m) % distinct}"}
                for m in range(100)]} for n in range(2)]}
        self.ok(sections(cfg.MAX_CHECKS))
        self.bad(sections(cfg.MAX_CHECKS + 1), "distinct check")

    def test_item_limits(self):
        self.bad({"sections": [{"id": f"s{n}", "name": "S"} for n in range(65)]}, "at most 64")
        self.bad({"sections": [{"id": "s", "name": "S", "items": [
            {"id": f"i{n}", "name": "I"} for n in range(129)]}]}, "at most 128")


class UrlTests(Case):
    GOOD = ("http://a", "https://a.example.com:8443/x?y=1#z", "HTTP://A/", "http://[::1]:80/",
            "http://192.168.1.2", "http://${HOST}:8096/x", "https://example.com/café")
    BAD = ("javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x", "file:///etc/passwd",
           "ftp://a", "//a", "/a", "a", "http://", "http://u:p@a", "http://u@a", "http://a:0",
           "http://a:99999", "http://a:x", "http://a b", "http://a\\@b", "http://a\n", "\thttp://a",
           "http://[::1", "http://[fe80::1%25eth0]/", "http://a_b/", "http://a;b/", "http://${OTHER}/",
           "http://a/?token=x", "http://a/?api_key=x", "http://a/#password=x", "http://a/#%74oken=x")

    def test_accepted(self):
        for url in self.GOOD:
            with self.subTest(url=url):
                cfg.url(url, "hub.example.com", "test")

    def test_rejected(self):
        for url in self.BAD:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "Invalid test URL"):
                cfg.url(url, "hub.example.com", "test")

    def test_host_placeholder_needs_a_host(self):
        with self.assertRaises(ValueError):
            cfg.url("http://${HOST}/", "", "test")

    def test_every_url_field_rejects_javascript(self):
        bad = "javascript:alert(1)"
        tile = {"id": "i", "name": "I"}
        for data in ({"site": {"baseUrl": bad}},
                     {"sections": [{"id": "s", "name": "S", "items": [{**tile, "href": bad}]}]},
                     {"sections": [{"id": "s", "name": "S", "items": [{**tile, "check": bad}]}]},
                     widget("bookmarks", links=[{"name": "n", "href": bad}]),
                     widget("iframe", url=bad), widget("rss", url=bad),
                     widget("search", engine="custom", url=bad + "{q}"), widget("search", url=bad),
                     {"theme": {"wallpaper": bad}}, {"branding": {"logo": {"light": bad}}}):
            with self.subTest(data=data):
                self.bad(data)


class WidgetTests(Case):
    def test_every_type_is_accepted(self):
        url = "https://example.com/feed"
        for kind, options in {
            "clock": {"timezone": "UTC", "hour12": False, "seconds": True},
            "weather": {"place": "X", "lat": 1.5, "lon": -2, "units": "fahrenheit"},
            "search": {"engine": "kagi"}, "notes": {"tag": "ssh", "ids": ["a"], "limit": 4},
            "status": {"sections": ["media"]}, "system": {"show": ["cpu", "mem"]},
            "bookmarks": {"links": [{"name": "N", "href": url}]},
            "iframe": {"url": url, "height": 120}, "rss": {"url": url, "limit": 20},
        }.items():
            with self.subTest(kind=kind):
                self.assertEqual(self.options(kind, **options), options)

    def test_basic_fields(self):
        w = {"id": "w", "type": "clock"}
        for change in ({"type": "nope"}, {"type": None}, {"id": "A"}, {"id": "a" * 41}, {"size": "xl"},
                       {"title": "x" * 61}, {"options": []}, {"options": None}, {"extra": 1}):
            with self.subTest(change=change):
                self.bad({"widgets": [{**w, **change}]})
        self.bad({"widgets": [w, w]}, "unique")
        self.bad({"widgets": {}}, "list")
        self.bad({"widgets": [{**w, "id": f"w{n}"} for n in range(25)]}, "at most 24")
        self.assertEqual(self.ok({"widgets": []})["widgets"], [])

    def test_bad_options(self):
        url = "https://example.com/"
        for kind, options in (
            ("clock", {"hour12": "yes"}), ("clock", {"url": url}), ("weather", {"lat": 91}),
            ("weather", {"lat": True}), ("weather", {"units": "kelvin"}), ("weather", {"place": "x" * 61}),
            ("search", {"engine": "nope"}), ("search", {"engine": "custom"}),
            ("search", {"engine": "custom", "url": url}), ("notes", {"limit": 0}),
            ("notes", {"limit": 21}), ("notes", {"limit": True}), ("notes", {"ids": [1]}),
            ("notes", {"tag": "x" * 41}), ("status", {"sections": ["a"] * 21}),
            ("system", {"show": "cpu"}), ("system", {"show": [["cpu"]]}), ("system", {"show": ["gpu"]}),
            ("bookmarks", {"links": ["x"]}), ("bookmarks", {"links": [{"name": "", "href": url}]}),
            ("iframe", {}), ("iframe", {"url": url, "height": 119}), ("iframe", {"url": url, "height": 801}),
            ("rss", {}), ("rss", {"url": url, "limit": 1.5}),
        ):
            with self.subTest(kind=kind, options=options):
                self.bad(widget(kind, **options))

    def test_custom_search_placeholder(self):
        self.options("search", engine="custom", url="https://example.com/?q={q}")
        self.bad(widget("search", engine="custom", url="https://{q}.example.com/"))


class ThemeTests(Case):
    def test_presets(self):
        self.assertEqual(self.ok({})["theme"],
                         {"preset": "night-sky", "mode": "auto", "wallpaper": "", "blur": True})
        for name in cfg.THEMES:
            self.assertEqual(self.ok({"theme": {"preset": name}})["theme"]["preset"], name)

    def test_old_names_are_migrated(self):
        for old, new in {"system": "night-sky", "night": "night-sky", "light": "daylight", "oled": "mono",
                         "nord": "graphite", "catppuccin": "aurora", "solarized": "ember"}.items():
            with self.subTest(old=old):
                self.assertEqual(self.ok({"theme": {"preset": old}})["theme"]["preset"], new)

    def test_rejected(self):
        for theme in ({"preset": "nope"}, {"preset": ""}, {"preset": None}, {"preset": ["mono"]},
                      {"mode": "dim"}, {"blur": 1}, {"extra": 1}, [], {"wallpaper": "http://a/x.png"}):
            with self.subTest(theme=theme):
                self.bad({"theme": theme})

    def test_wallpaper_sources(self):
        for path in ("", "icons/background.png", "brand:wallpaper", "https://example.com/a.jpg"):
            self.assertEqual(self.ok({"theme": {"wallpaper": path}})["theme"]["wallpaper"], path)


class BrandingTests(Case):
    def logo(self, **values):
        return {"branding": {"logo": values}}

    def test_every_reference(self):
        for name in cfg.BRAND_REFS:
            ref = f"brand:{name}"
            self.assertEqual(self.ok(self.logo(light=ref))["branding"]["logo"]["light"], ref)

    def test_bad_references(self):
        for ref in ("brand:", "brand:nope", "brand:../x", "brand:icon.svg", "Brand:icon", "icon",
                    "http://example.com/a.png", "https://${HOST}/a.png", "https://u:p@a/x.png"):
            with self.subTest(ref=ref):
                self.bad(self.logo(light=ref))
                self.bad(self.logo(dark=ref))

    def test_height_and_align(self):
        for values in ({"height": 15}, {"height": 97}, {"height": True}, {"height": 32.0},
                       {"height": "32"}, {"align": "right"}, {"extra": 1}):
            with self.subTest(values=values):
                self.bad(self.logo(**values))
        self.bad({"branding": {"logo": None}})

    def test_replace_title(self):
        data = self.ok(self.logo())
        self.assertTrue(data["branding"]["logo"]["replaceTitle"])
        self.assertFalse(self.ok(self.logo(replaceTitle=False))["branding"]["logo"]["replaceTitle"])
        self.assertTrue(self.ok(self.logo(replaceTitle=True))["branding"]["logo"]["replaceTitle"])
        self.bad(self.logo(replaceTitle="yes"))


class SecretTests(Case):
    # Assembled at run time so that secret scanners do not flag this file.
    SECRETS = ("password" + "=hunter2", "pwd: " + "x", "api_key" + "=abcd1234", "token" + ": abcd1234",
               "Bearer " + "abcdefgh12345678", "AKIA" + "A1B2C3D4E5F6G7H8", "ghp_" + "a1" * 15,
               "github_pat_" + "11ABCDE_" + "a1" * 15, "xoxb-" + "1", "sk-" + "a1" * 12,
               "sk-proj-" + "a1B2" * 6, "sk-ant-" + "api03-" + "a1B2" * 6, "AIza" + "a" * 35,
               "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 12, "deadbeef" * 5, "DEADBEEF" * 5,
               "aB3/" * 10, "abcdefgh" * 5, "JBSWY3DP" * 5,
               "-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN RSA " + "PRIVATE KEY-----",
               "-----BEGIN OPENSSH " + "PRIVATE KEY-----", "-----BEGIN ENCRYPTED " + "PRIVATE KEY-----")
    PLAIN = ("ssh admin@server", "docker logs -f beacon", "git log --oneline", "a short note",
             "/home/user/projects/something/another/place", "the task-list for today", "e3b0c442")

    def test_values(self):
        for text in self.SECRETS:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "sensitive"):
                cfg.reject_secrets(text)

    def test_plain_text_passes(self):
        for text in self.PLAIN:
            with self.subTest(text=text):
                cfg.reject_secrets(text)

    def test_widgets(self):
        secret = self.SECRETS[0]
        self.bad({"widgets": [{"id": "w", "type": "clock", "title": secret}]}, "sensitive")
        self.bad(widget("notes", tag=secret), "sensitive")
        self.bad(widget("bookmarks", links=[{"name": secret, "href": "https://a"}]), "sensitive")
        for key in ("apiKey", "token", "PASSWORD", "client_secret"):
            self.bad(widget("clock", **{key: "x"}), "sensitive")

    def test_wallpaper_url(self):
        self.bad({"theme": {"wallpaper": "https://example.com/" + "a1B2" * 12}}, "sensitive")

    def test_snippets(self):
        good = {"id": "a", "title": "T", "tag": "ssh", "body": "line 1\n\tline 2", "lang": "bash"}
        self.assertEqual(cfg.validate_snippets([good]), [good])
        for key in ("title", "tag", "body", "lang"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "sensitive"):
                cfg.validate_snippets([{**good, key: self.SECRETS[0]}])

    def test_snippet_structure(self):
        good = {"id": "a", "title": "T", "body": "B"}
        for data in ({}, None, [1], [good, good], [{**good, "id": "A"}], [{**good, "body": ""}],
                     [{**good, "body": "\0"}], [{**good, "title": "a\nb"}], [{**good, "extra": 1}],
                     [{**good, "id": f"i{n}"} for n in range(1001)]):
            with self.subTest(data=str(data)[:40]), self.assertRaises(ValueError):
                cfg.validate_snippets(data)


class LoadTests(unittest.TestCase):
    def error(self, text, is_json=False):
        with self.assertRaises(ValueError) as caught:
            cfg.load(text.encode(), is_json)
        return str(caught.exception)

    def test_syntax_errors_name_the_line(self):
        self.assertIn("line 3, column", self.error("site:\n  title: A\n  host: b]: c: d\n"))
        self.assertIn("line 2, column", self.error("site:\n\ttitle: A\n"))

    def test_duplicate_keys_name_the_line(self):
        message = self.error("site:\n  title: A\n  title: B\n")
        self.assertIn("line 3, column 3", message)
        self.assertIn("unique strings", message)

    def test_non_string_keys_name_the_line(self):
        for text in ("a: 1\n2: b\n", "a: 1\n? [x]\n: b\n", "a: 1\nyes: b\n"):
            with self.subTest(text=text):
                self.assertIn("line 2", self.error(text))

    def test_aliases_name_the_line(self):
        message = self.error("a: &x 1\nb: *x\n")
        self.assertIn("line 2, column 4", message)
        self.assertIn("aliases", message)

    def test_bad_scalars_name_the_line(self):
        # These escaped PyYAML as IndexError, KeyError, AttributeError or a bare ValueError.
        for value in ("!!int ''", "!!float ''", "!!bool zz", "!!timestamp zz", "2020-99-99", "9" * 5000):
            with self.subTest(value=value[:20]):
                self.assertIn("line 2, column 4", self.error(f"a: 1\nb: {value}\n"))

    def test_unsafe_tags(self):
        self.assertIn("line 1", self.error("!!python/object/apply:os.system ['true']"))

    def test_unreadable_input(self):
        for body in (b"\xff\xfe\xfa", b"a: \x01", b"a: " + b"[" * 5000):
            with self.subTest(body=body[:10]), self.assertRaises(ValueError):
                cfg.load(body)

    def test_json(self):
        self.assertIn("line 2, column", self.error('{\n"a": }', True))
        self.assertIn("unique", self.error('{"a": 1, "a": 2}', True))
        self.assertIn("Malformed", self.error("[" * 100000, True))

    def test_size_limit(self):
        self.assertIn("512 KiB", self.error(" " * (cfg.LIMIT + 1)))

    def test_samples_are_valid(self):
        config = support.ROOT / "config"
        cfg.decode((config / "beacon.sample.yaml").read_bytes())
        cfg.decode_snippets((config / "snippets.sample.yaml").read_bytes())

    def test_dump_round_trip(self):
        for text in ("plain", "a: b", "- x", "yes", "123", "2020-01-01", "", " pad ", "é😀", "tab\tnl\ncr\r",
                     "a\x85b", "\x85", "a b", "a  b", "﻿x", "#", "'\"", "~", "null"):
            with self.subTest(text=ascii(text)):
                self.assertEqual(cfg.load(cfg.dump({"k": text})), {"k": text})


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir / "beacon.yaml"
        for name, value in (("DIRECTORY", self.dir), ("BACKUPS", self.dir / "backups")):
            patch = mock.patch.object(cfg, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, data):
        return cfg.save(data, self.path)

    def test_save_backs_up_the_previous_file(self):
        self.path.write_bytes(b"# by hand\n")
        self.save({"a": "b"})
        self.assertEqual([p.read_bytes() for p in (self.dir / "backups").iterdir()], [b"# by hand\n"])
        self.assertEqual(cfg.load(self.path.read_bytes()), {"a": "b"})

    def test_an_oversized_file_can_still_be_replaced(self):
        self.path.write_bytes(b"#" * (cfg.LIMIT + 1))
        self.save({"a": "b"})
        self.assertEqual(cfg.load(self.path.read_bytes()), {"a": "b"})

    def test_failed_write_leaves_no_temporary_file(self):
        self.path.write_bytes(b"old")
        with mock.patch.object(cfg.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            cfg.atomic(self.path, b"new")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["beacon.yaml"])
        self.assertEqual(self.path.read_bytes(), b"old")

    def test_symlinks_and_special_files(self):
        target = self.dir / "target"
        target.write_bytes(b"x")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.save({})
        for path in (self.path, self.dir):
            with self.assertRaises(OSError):
                cfg.read_limited(path)

    def test_backup_names(self):
        for name in ("20260101T000000000000Z.yaml",):
            self.assertTrue(cfg.BACKUP_NAME.fullmatch(name))
        for name in ("../beacon.yaml", "snippets-20260101T000000000000Z.yaml", "x.yaml",
                     "20260101T000000000000Z.yaml\n"):
            self.assertFalse(cfg.BACKUP_NAME.fullmatch(name))


if __name__ == "__main__":
    unittest.main()


class NestingTests(unittest.TestCase):
    def test_deep_nesting_rejected_in_worker_thread(self):
        import threading
        bodies = ((b'["]",' * 60000, True), (b"[" * 100000, True), (b"[" * 100000, False),
                  (b'a: [' + b'"]",[' * 5000, False))
        for body, is_json in bodies:
            errors = []

            def run():
                try:
                    cfg.load(body, is_json)
                except ValueError as e:
                    errors.append(e)
            thread = threading.Thread(target=run)
            thread.start()
            thread.join()
            with self.subTest(body=body[:8], is_json=is_json):
                self.assertEqual(len(errors), 1)
