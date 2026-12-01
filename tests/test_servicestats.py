import unittest
from unittest import mock
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import configuration as cfg
import servicestats


def section(stats, extra=None):
    item = {"id": "jf", "name": "Jellyfin", "href": "http://${HOST}:8096", "stats": stats}
    if extra:
        item.update(extra)
    return {
        "site": {"title": "My Hub", "host": "home.ts.net"},
        "sections": [{"id": "home", "name": "Home", "items": [item]}],
    }


class ServiceStatsTests(unittest.TestCase):
    def test_generic_types_exclude_live_only_names(self):
        self.assertIn("jellyfin", servicestats.GENERIC)
        self.assertIn("lifetime", servicestats.GENERIC)
        self.assertEqual(set(servicestats.GENERIC), set(servicestats.GENERIC) & set(servicestats.FETCHERS))

    def test_collect_unknown_type(self):
        self.assertEqual(servicestats.collect({"x": "not-a-type"}), {"x": {"error": "unknown"}})

    def test_collect_calls_fetcher(self):
        with mock.patch.dict(servicestats.FETCHERS, {"jellyfin": lambda: {"movies": 2}}):
            self.assertEqual(servicestats.collect({"jellyfin": "jellyfin"})["jellyfin"]["movies"], 2)

    def test_collect_swallows_fetcher_errors(self):
        def boom():
            raise RuntimeError("nope")
        with mock.patch.dict(servicestats.FETCHERS, {"jellyfin": boom}):
            self.assertEqual(servicestats.collect({"a": "jellyfin"})["a"], {"error": "unavailable"})

    def test_config_accepts_supported_stats(self):
        data = cfg.validate(section("jellyfin"))
        self.assertEqual(data["sections"][0]["items"][0]["stats"], "jellyfin")

    def test_config_rejects_unknown_stats_and_secret_fields(self):
        with self.assertRaisesRegex(ValueError, "supported service stats"):
            cfg.validate(section("not-a-type"))
        with self.assertRaisesRegex(ValueError, "unsupported fields"):
            cfg.validate(section("jellyfin", {"apiKey": "x"}))


class ExtraPortsTests(unittest.TestCase):
    def test_env_is_documented_in_example_compose_or_readme(self):
        root = Path(__file__).resolve().parents[1]
        text = (root / "README.md").read_text() + (root / "compose.example.yaml").read_text()
        self.assertIn("BEACON_EXTRA_PORTS", text)
