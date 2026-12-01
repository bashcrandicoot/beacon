#!/usr/bin/env python3
"""Read-only host collector for the Beacon drive-health widget.

Runs `smartctl -n standby -j -a` and `df` on internal disks and writes a JSON
snapshot. Never issues SMART self-tests, never writes to a disk, and never
opens a drive that is in standby (shows "asleep" instead). Mount prefixes in
--deny (defaults: /run/media, /media) and their parent disks are skipped
entirely, so archive and removable volumes are not queried.
"""
from __future__ import annotations

import argparse, json, os, re, stat, subprocess, sys, time
from pathlib import Path

SMARTCTL = os.environ.get("BEACON_SMARTCTL", "/usr/sbin/smartctl")
DEFAULT_DENY = ["/run/media", "/media"]

def prefixes_from_env():
    raw = os.environ.get("BEACON_DRIVE_DENY", "")
    return [p for p in raw.split(":") if p]

def is_denied_mount(path, deny):
    path = os.path.abspath(path)
    for prefix in deny:
        prefix = os.path.abspath(prefix)
        if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            return True
    return False

def mounts_by_device():
    """Return {device_node: [(mountpoint, fstype), ...]} from /proc/mounts."""
    out = {}
    try:
        lines = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mp, fstype = parts[0], parts[1].replace("\\040", " "), parts[2]
        out.setdefault(dev, []).append((mp, fstype))
    return out

def block_devices():
    """Disk-type devices only (sdX, nvmeXnY, vdX, hdX)."""
    devs = []
    sysblk = Path("/sys/block")
    if not sysblk.is_dir():
        return devs
    for entry in sorted(sysblk.iterdir()):
        name = entry.name
        if name.startswith(("loop", "ram", "sr", "fd", "dm-", "zd", "md")):
            continue
        if not re.match(r"^(sd[a-z]+|hd[a-z]+|vd[a-z]+|nvme\d+n\d+)$", name):
            continue
        devs.append(name)
    return devs

def partition_nodes(name):
    nodes = [f"/dev/{name}"]
    sysdev = Path("/sys/block") / name
    try:
        for part in sysdev.iterdir():
            if part.name.startswith(name) and part.is_dir():
                nodes.append(f"/dev/{part.name}")
    except OSError:
        pass
    return nodes

def block_name_of(dev):
    """Return the /sys/block name for a device node, after resolving symlinks."""
    try:
        real = os.path.realpath(dev)
    except OSError:
        real = dev
    name = os.path.basename(real)
    sysblk = Path("/sys/block")
    if (sysblk / name).is_dir():
        return name
    classdev = Path("/sys/class/block") / name
    try:
        parent = classdev.resolve().parent.name
        if (sysblk / parent).is_dir():
            return parent
    except OSError:
        pass
    m = re.match(r"(nvme\d+n\d+)p\d+$", name) or re.match(r"([shv]d[a-z]+)\d+$", name)
    return m.group(1) if m else name

def physical_disks(dev, seen=None):
    """Leaf physical block names under a device (follows dm/LVM/md slaves)."""
    if seen is None:
        seen = set()
    name = block_name_of(dev)
    if not name or name in seen:
        return seen
    slaves = Path("/sys/block") / name / "slaves"
    try:
        kids = list(slaves.iterdir()) if slaves.is_dir() else []
    except OSError:
        kids = []
    if kids:
        for child in kids:
            physical_disks(f"/dev/{child.name}", seen)
    else:
        seen.add(name)
    return seen

def disk_is_denied(name, deny, mounts):
    for dev, rows in mounts.items():
        if not any(is_denied_mount(mp, deny) for mp, _ in rows):
            continue
        if name in physical_disks(dev):
            return True
    for node in partition_nodes(name):
        candidates = {node}
        try:
            candidates.add(os.path.realpath(node))
        except OSError:
            pass
        for key in candidates:
            for mp, _ in mounts.get(key, []):
                if is_denied_mount(mp, deny):
                    return True
    return False

def df_for_mounts(paths):
    if not paths:
        return []
    try:
        proc = subprocess.run(
            ["df", "-kP", "--", *paths],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = []
    for line in proc.stdout.splitlines()[1:]:
        bits = line.split(None, 5)
        if len(bits) < 6:
            continue
        total, used, _, pct, mp = int(bits[1]), int(bits[2]), bits[3], bits[4], bits[5]
        try:
            used_pct = int(pct.strip("%"))
        except ValueError:
            used_pct = int(round(100 * used / total)) if total else 0
        rows.append({
            "path": mp,
            "total_kb": total,
            "used_kb": used,
            "used_pct": used_pct,
        })
    return rows

def attr_by_name(table, *names):
    want = {n.lower() for n in names}
    for row in table or []:
        name = str(row.get("name") or "").lower()
        if name in want:
            return row.get("raw", {}).get("value")
    return None

def parse_smart(payload, exit_code):
    """Map smartctl JSON to a compact, non-identifying snapshot."""
    if exit_code in (2,) or (payload.get("messages") and any(
            "standby" in str(m).lower() or "sleep" in str(m).lower()
            for m in payload.get("messages", []))):
        # smartctl -n standby exits 2 when the drive is asleep
        if exit_code == 2 or payload.get("power_mode_is_standby") or payload.get("device") and exit_code == 2:
            return {"state": "asleep", "smart": None, "asleep": True}

    # Some versions set power_mode
    mode = str(payload.get("device", {}).get("protocol") or "")
    messages = " ".join(
        (m.get("string") if isinstance(m, dict) else str(m))
        for m in payload.get("messages") or []
    ).lower()
    if exit_code == 2 or "standby" in messages or "sleeping" in messages or "device is in" in messages:
        return {"state": "asleep", "smart": None, "asleep": True}

    model = payload.get("model_name") or payload.get("scsi_model_name") or payload.get("device", {}).get("name") or ""
    smart = payload.get("smart_status") or {}
    passed = smart.get("passed")
    smart_label = "PASSED" if passed is True else "FAILED" if passed is False else None
    temp = None
    tinfo = payload.get("temperature") or {}
    if isinstance(tinfo, dict) and tinfo.get("current") is not None:
        temp = tinfo.get("current")
    hours = None
    pot = payload.get("power_on_time") or {}
    if isinstance(pot, dict) and pot.get("hours") is not None:
        hours = pot.get("hours")
    table = (payload.get("ata_smart_attributes") or {}).get("table")
    realloc = attr_by_name(table, "Reallocated_Sector_Ct", "Reallocated_Sector_Count")
    pending = attr_by_name(table, "Current_Pending_Sector", "Current_Pending_Sector_Ct")
    nvme = payload.get("nvme_smart_health_information_log") or {}
    if realloc is None and "media_errors" in nvme:
        realloc = nvme.get("media_errors")
    if temp is None and nvme.get("temperature") is not None:
        temp = nvme.get("temperature")
    if hours is None and payload.get("power_on_time", {}).get("hours") is not None:
        hours = payload["power_on_time"]["hours"]

    state = "ok"
    if passed is False or (isinstance(realloc, int) and realloc > 0) or (isinstance(pending, int) and pending > 0):
        state = "fail"
    elif isinstance(temp, (int, float)) and temp >= 60:
        state = "warn"
    return {
        "model": str(model),
        "smart": smart_label,
        "temperature_c": temp,
        "power_on_hours": hours,
        "reallocated_sectors": realloc,
        "pending_sectors": pending,
        "state": state,
        "asleep": False,
    }

def collect_smart(name):
    cmd = [SMARTCTL, "-n", "standby", "-j", "-a", f"/dev/{name}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError:
        return {"state": "unknown", "error": "smartctl_missing", "asleep": False}
    except subprocess.TimeoutExpired:
        return {"state": "unknown", "error": "timeout", "asleep": False}
    payload = {}
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {}
    # Exit bit 2 (drive in standby) is 2; other bits may also be set.
    if proc.returncode & 2 and not (proc.returncode & ~2 & ~1):  # standby (+ maybe CLI bit)
        # If JSON has no real SMART data, treat as asleep
        if not payload.get("smart_status") and not payload.get("ata_smart_attributes"):
            return {"state": "asleep", "smart": None, "asleep": True, "model": payload.get("model_name") or ""}
    if not payload:
        return {"state": "unknown", "error": "no_data", "asleep": False}
    parsed = parse_smart(payload, proc.returncode)
    return parsed

def collect(deny, output):
    mounts = mounts_by_device()
    disks = []
    for name in block_devices():
        if disk_is_denied(name, deny, mounts):
            continue
        # mounts on this disk that are not denied (shouldn't be, if parent skipped)
        mps = []
        skip_fs = ("squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "cgroup2")
        for dev, rows in mounts.items():
            if name not in physical_disks(dev) and dev not in partition_nodes(name):
                continue
            for mp, fstype in rows:
                if fstype in skip_fs:
                    continue
                if is_denied_mount(mp, deny):
                    continue
                if mp.startswith("/boot/efi"):
                    continue
                mps.append(mp)
        # unique, stable
        seen = []
        for mp in mps:
            if mp not in seen:
                seen.append(mp)
        smart = collect_smart(name)
        usage = df_for_mounts(seen)
        # usage can bump warn
        state = smart.get("state") or "unknown"
        if state == "ok":
            if any(u["used_pct"] >= 95 for u in usage):
                state = "fail"
            elif any(u["used_pct"] >= 90 for u in usage):
                state = "warn"
        disks.append({
            "id": name,
            "model": smart.get("model") or "",
            "state": state,
            "smart": smart.get("smart"),
            "temperature_c": smart.get("temperature_c"),
            "power_on_hours": smart.get("power_on_hours"),
            "reallocated_sectors": smart.get("reallocated_sectors"),
            "pending_sectors": smart.get("pending_sectors"),
            "asleep": bool(smart.get("asleep")),
            "mounts": usage,
        })
    snapshot = {"updated": int(time.time()), "disks": disks}
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".tmp")
    tmp.write_text(json.dumps(snapshot, indent=2) + "\n")
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    os.replace(tmp, output)
    return snapshot

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=os.environ.get("BEACON_DRIVE_HEALTH", "/data/drive-health.json"))
    parser.add_argument("--deny", action="append", default=[], help="Mount prefix to skip (repeatable).")
    args = parser.parse_args(argv)
    deny = list(DEFAULT_DENY) + prefixes_from_env() + list(args.deny or [])
    # normalize
    deny = [os.path.abspath(p) for p in deny if p]
    snapshot = collect(deny, args.output)
    print(f"wrote {args.output} ({len(snapshot['disks'])} disks)", file=sys.stderr)
    return 0

if __name__ == "__main__":
    sys.exit(main())
