"""Shared helpers. Import this before any app module: it points the app at a scratch directory."""
import atexit
import http.client
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
EDITOR = "editor@example.com"

_scratch = tempfile.TemporaryDirectory()
atexit.register(_scratch.cleanup)
os.environ["BEACON_CONFIG_DIR"] = _scratch.name
os.environ["WWW"] = str(ROOT / "www")
os.environ.pop("BEACON_RSS_ALLOW_PRIVATE", None)
os.environ.pop("BEACON_EDITORS", None)
os.environ.pop("BEACON_ALLOWED_HOSTS", None)
sys.dont_write_bytecode = True
sys.path.insert(0, str(APP))

# The real server and handler on an ephemeral port. Only the file reload loop runs, so no
# test can cause a status, weather or feed request.
LAUNCH = """
import threading, server
httpd = server.Server(("127.0.0.1", 0), server.Handler)
threading.Thread(target=server.config_loop, daemon=True).start()
print(httpd.server_address[1], flush=True)
httpd.serve_forever()
"""

CONFIG = {
    "site": {"title": "Test Hub", "host": "hub.example.com", "weather": None},
    "sections": [{"id": "media", "name": "Media", "items": [
        {"id": "player", "name": "Player", "href": "http://${HOST}:8096"}]}],
    "widgets": [{"id": "clock", "type": "clock"}],
}


class Beacon:
    """A server subprocess with its own configuration directory."""

    def __init__(self, files=None, editors=EDITOR, allowed_hosts=None):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        for name, body in (files or {}).items():
            (self.dir / name).write_bytes(body if isinstance(body, bytes) else body.encode())
        env = {k: v for k, v in os.environ.items() if not k.startswith("BEACON_")}
        env.update(WWW=str(ROOT / "www"), PYTHONPATH=str(APP), PYTHONDONTWRITEBYTECODE="1",
                   BEACON_CONFIG_DIR=str(self.dir),
                   BEACON_SAMPLE=str(ROOT / "config/beacon.sample.yaml"),
                   BEACON_SNIPPETS_SAMPLE=str(ROOT / "config/snippets.sample.yaml"))
        if editors is not None:
            env["BEACON_EDITORS"] = editors
        if allowed_hosts is not None:
            env["BEACON_ALLOWED_HOSTS"] = allowed_hosts
        self.process = subprocess.Popen([sys.executable, "-c", LAUNCH], env=env, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        line = self.process.stdout.readline()
        if not line:
            self.close()
            raise RuntimeError("The server did not start.")
        self.port = int(line)
        self.host = f"127.0.0.1:{self.port}"

    def close(self):
        self.process.kill()
        self.process.wait()
        self.process.stdout.close()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return Reply(response.status, response.headers, response.read())
        finally:
            conn.close()

    def get(self, path, **headers):
        return self.request("GET", path, headers=headers)

    def headers(self, mime="application/json", **changes):
        """Headers of a valid editor request. Pass a value of None to leave one out."""
        result = {"X-Beacon-Edit": "1", "Origin": f"http://{self.host}",
                  "Tailscale-User-Login": EDITOR, "Content-Type": mime}
        result.update({k.replace("_", "-"): v for k, v in changes.items()})
        return {k: v for k, v in result.items() if v is not None}

    def edit(self, method, path, body=None, mime="application/json", **changes):
        if body is not None and not isinstance(body, bytes):
            body = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        return self.request(method, path, body, self.headers(mime, **changes))

    def wait_for(self, check, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.1)
        return False


class Reply:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def json(self):
        return json.loads(self.body)


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(width=2, height=2, rows=None):
    rows = b"".join(b"\0" + b"\x7f" * width for _ in range(height)) if rows is None else rows
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def ico(images, offsets=None):
    start = 6 + 16 * len(images)
    directory = b"\0\0\1\0" + struct.pack("<H", len(images))
    data = b""
    for index, image in enumerate(images):
        offset = start + len(data) if offsets is None else offsets[index]
        directory += struct.pack("<BBBBHHII", 2, 2, 0, 0, 1, 32, len(image), offset)
        if offsets is None or offset == start + len(data):
            data += image
    return directory + data


def svg(content="", attrs=""):
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{content}</svg>'.encode()
