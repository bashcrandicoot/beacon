"""Read the host-side drive-health JSON snapshot. The collector never runs in-process."""
from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

DEFAULT_SOURCE = os.environ.get("BEACON_DRIVE_HEALTH", "/data/drive-health.json")
MAX_AGE = 2 * 60 * 60  # hide stale snapshots rather than show very old numbers
MAX_BYTES = 512 * 1024


def read_snapshot(source=None):
    path = Path(source or DEFAULT_SOURCE)
    if not path.is_absolute():
        return {"error": "invalid"}
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            return {"error": "invalid"}
        if st.st_size > MAX_BYTES:
            return {"error": "invalid"}
        fd = os.open(path, flags)
        try:
            raw = os.read(fd, MAX_BYTES + 1)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return {"error": "missing"}
    if len(raw) > MAX_BYTES:
        return {"error": "invalid"}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"error": "invalid"}
    if not isinstance(data, dict) or not isinstance(data.get("disks"), list):
        return {"error": "invalid"}
    updated = data.get("updated")
    if isinstance(updated, (int, float)) and time.time() - updated > MAX_AGE:
        data = {**data, "stale": True}
    # Only pass the compact fields the page is allowed to show.
    disks = []
    for raw_disk in data["disks"][:32]:
        if not isinstance(raw_disk, dict):
            continue
        mounts = []
        for m in raw_disk.get("mounts") or []:
            if not isinstance(m, dict):
                continue
            mounts.append({
                "path": str(m.get("path") or "")[:200],
                "used_pct": m.get("used_pct"),
                "used_kb": m.get("used_kb"),
                "total_kb": m.get("total_kb"),
            })
        disks.append({
            "id": str(raw_disk.get("id") or "")[:32],
            "model": str(raw_disk.get("model") or "")[:80],
            "state": raw_disk.get("state") if raw_disk.get("state") in {"ok", "warn", "fail", "asleep", "unknown"} else "unknown",
            "smart": raw_disk.get("smart") if raw_disk.get("smart") in {"PASSED", "FAILED", None} else None,
            "temperature_c": raw_disk.get("temperature_c"),
            "power_on_hours": raw_disk.get("power_on_hours"),
            "reallocated_sectors": raw_disk.get("reallocated_sectors"),
            "pending_sectors": raw_disk.get("pending_sectors"),
            "asleep": bool(raw_disk.get("asleep")),
            "mounts": mounts,
        })
    return {"updated": data.get("updated"), "stale": bool(data.get("stale")), "disks": disks}
