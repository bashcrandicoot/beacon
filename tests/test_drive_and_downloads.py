import json
import os
import tempfile
import unittest
from pathlib import Path

import support
import configuration as cfg
import drivehealth
import downloads


def widget(kind, **options):
    return {"widgets": [{"id": "w", "type": kind, "title": "", "size": "l", "options": options}]}


class DriveHealthTests(unittest.TestCase):
    def test_missing_file(self):
        self.assertEqual(drivehealth.read_snapshot("/data/does-not-exist.json")["error"], "missing")

    def test_reads_snapshot(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"updated": 1, "disks": [{"id": "sdb", "model": "Test", "state": "ok",
                       "smart": "PASSED", "temperature_c": 30, "power_on_hours": 10,
                       "reallocated_sectors": 0, "pending_sectors": 0, "asleep": False,
                       "mounts": [{"path": "/", "used_pct": 20, "used_kb": 1, "total_kb": 5}]}]}, fh)
            path = fh.name
        try:
            data = drivehealth.read_snapshot(path)
            self.assertEqual(data["disks"][0]["model"], "Test")
            self.assertEqual(data["disks"][0]["smart"], "PASSED")
            self.assertTrue(data.get("stale"))
        finally:
            Path(path).unlink(missing_ok=True)

    def test_source_must_be_under_data(self):
        cfg.validate(widget("drive", source="/data/drive-health.json"))
        with self.assertRaises(ValueError):
            cfg.validate(widget("drive", source="/etc/passwd"))
        with self.assertRaises(ValueError):
            cfg.validate(widget("drive", source="/data/../etc/passwd.json"))

    def test_rejects_symlink_and_oversize(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.json"
            real.write_text('{"updated": 1, "disks": []}')
            link = root / "link.json"
            link.symlink_to(real)
            self.assertEqual(drivehealth.read_snapshot(str(link))["error"], "invalid")
            huge = root / "huge.json"
            huge.write_bytes(b"{" + b"0" * (drivehealth.MAX_BYTES + 8) + b"}")
            self.assertEqual(drivehealth.read_snapshot(str(huge))["error"], "invalid")
            self.assertEqual(drivehealth.read_snapshot("relative.json")["error"], "invalid")


class DownloadsConfigTests(unittest.TestCase):
    def test_generic_sources_allowed(self):
        out = cfg.validate(widget("downloads", show=["sabnzbd", "qbittorrent", "sonarr", "radarr", "lidarr"]))
        self.assertEqual(out["widgets"][0]["options"]["show"],
                         ["sabnzbd", "qbittorrent", "sonarr", "radarr", "lidarr"])

    def test_unknown_source_rejected(self):
        with self.assertRaises(ValueError):
            cfg.validate(widget("downloads", show=["not-a-service"]))


class DownloadsSecretTests(unittest.TestCase):
    def test_collect_without_keys_is_unconfigured_and_has_no_secrets(self):
        os.environ.pop("BEACON_SECRETS_DIR", None)
        os.environ.pop("BEACON_DOWNLOADS_ADULT", None)
        for name in list(os.environ):
            if name.startswith("BEACON_SAB") or name.startswith("BEACON_QBIT") or name.endswith("_API_KEY"):
                os.environ.pop(name, None)
        result = downloads.collect(["sabnzbd", "qbittorrent", "sonarr", "radarr", "lidarr"])
        self.assertEqual(set(result), set(downloads.GENERIC))
        blob = json.dumps(result)
        self.assertNotIn("apikey", blob.lower())
        self.assertNotIn("password", blob.lower())
        for val in result.values():
            self.assertEqual(val.get("error"), "unconfigured")

    def test_adult_flag_off_by_default(self):
        os.environ.pop("BEACON_DOWNLOADS_ADULT", None)
        self.assertFalse(downloads.adult_enabled())
