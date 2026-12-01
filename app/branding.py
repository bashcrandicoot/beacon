"""Validate branding containers before storing them under a fixed media type."""
import re
import struct
import zlib

MIMES = {
    "icon.svg": "image/svg+xml", "icon-192.png": "image/png",
    "icon-512.png": "image/png", "apple-touch-icon.png": "image/png",
    "favicon.ico": "image/x-icon", "wordmark-dark.svg": "image/svg+xml",
    "wordmark-light.svg": "image/svg+xml", "wordmark-dark.png": "image/png",
    "wordmark-light.png": "image/png", "logo-light.svg": "image/svg+xml",
    "logo-dark.svg": "image/svg+xml", "logo-light.png": "image/png",
    "logo-dark.png": "image/png", "logo-light.webp": "image/webp",
    "logo-dark.webp": "image/webp", "wallpaper.png": "image/png",
    "wallpaper.jpg": "image/jpeg", "wallpaper.webp": "image/webp",
}
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_ELEMENTS = set("""svg g defs symbol use title desc path rect circle ellipse line
polyline polygon text tspan textPath linearGradient radialGradient stop clipPath mask
pattern marker filter feBlend feColorMatrix feComponentTransfer feComposite
feConvolveMatrix feDiffuseLighting feDisplacementMap feDistantLight feDropShadow
feFlood feFuncA feFuncB feFuncG feFuncR feGaussianBlur feMerge feMergeNode
feMorphology feOffset fePointLight feSpecularLighting feSpotLight feTile feTurbulence""".split())
FRAGMENT = r"#[A-Za-z0-9_.:-]+"
PAINT_URL = re.compile(r"url\(\s*(['\"]?)(" + FRAGMENT + r")\1\s*\)", re.I)


def size_limit(name):
    return (4 if name.startswith("wallpaper.") else 1) * 1024 * 1024


def dimensions(width, height):
    if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 24_000_000):
        raise ValueError("Image dimensions exceed the allowed size.")


def validate_svg(root):
    if root.tag != SVG_NS + "svg":
        raise ValueError("Expected an SVG document.")
    for node in root.iter():
        if not node.tag.startswith(SVG_NS) or node.tag[len(SVG_NS):] not in SVG_ELEMENTS:
            raise ValueError("SVG contains an unsupported element.")
        for attr, value in node.attrib.items():
            name = attr.rsplit("}", 1)[-1].lower()
            if (name.startswith("on") or name in ("style", "base", "src")
                    or name == "href" and not re.fullmatch(FRAGMENT, value)
                    or "\\" in value or "/*" in value
                    or re.search(r"(?:url|image-set|src)\s*\(", PAINT_URL.sub("", value), re.I)):
                raise ValueError("SVG contains an unsafe attribute.")


def png_scanline_size(width, height, bits, interlace):
    if not interlace:
        return height * (1 + (width * bits + 7) // 8)
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
              (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    total = 0
    for x, y, step_x, step_y in passes:
        w = (width - x + step_x - 1) // step_x
        h = (height - y + step_y - 1) // step_y
        if w and h:
            total += h * (1 + (w * bits + 7) // 8)
    return total


def inflate_size(chunks, expected):
    stream = zlib.decompressobj()
    try:
        for chunk in chunks:
            while chunk:
                out = stream.decompress(chunk, min(expected + 1, 65536))
                expected -= len(out)
                if expected < 0 or stream.unused_data:
                    return False
                chunk = stream.unconsumed_tail
    except zlib.error:
        return False
    return expected == 0 and stream.eof


def valid_png(data):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    pos = 8
    pixels = []
    palette = False
    end_pixels = False
    expected = 0
    for _ in range(4096):
        if pos + 12 > len(data):
            break
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + length
        if end + 4 > len(data) or zlib.crc32(data[pos + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            return False
        if pos == 8:
            if kind != b"IHDR" or length != 13:
                return False
            width, height, depth, color, compression, filtering, interlace = struct.unpack_from(">IIBBBBB", data, pos + 8)
            dimensions(width, height)
            depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
            if depth not in depths.get(color, ()) or compression or filtering or interlace > 1:
                return False
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
            expected = png_scanline_size(width, height, depth * channels[color], interlace)
        elif kind in (b"IHDR", b"acTL", b"fcTL", b"fdAT"):
            return False
        if kind == b"PLTE":
            if palette or pixels or color in (0, 4) or not 3 <= length <= 768 or length % 3:
                return False
            if color == 3 and length // 3 > 2 ** depth:
                return False
            palette = True
        if kind == b"IDAT":
            if end_pixels or (color == 3 and not palette):
                return False
            pixels.append(memoryview(data)[pos + 8:end])
        elif pixels:
            end_pixels = True
        if kind == b"IEND":
            return length == 0 and end + 4 == len(data) and inflate_size(pixels, expected)
        pos = end + 4
    return False


def valid_jpeg(data):
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    pos = 2
    has_dimensions = False
    while pos < len(data) - 2 and data[pos] == 255:
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos + 3 > len(data):
            return False
        marker = data[pos]
        length = int.from_bytes(data[pos + 1:pos + 3], "big")
        if length < 2 or pos + 1 + length > len(data) - 2:
            return False
        if marker in (0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf):
            if length < 8 or length != 8 + 3 * data[pos + 8]:
                return False
            height, width = struct.unpack_from(">HH", data, pos + 4)
            dimensions(width, height)
            has_dimensions = True
        if marker == 0xda:
            return has_dimensions and pos + 1 + length < len(data) - 2
        pos += 1 + length
    return False


def valid_webp(data):
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    if int.from_bytes(data[4:8], "little") != len(data) - 8:
        return False
    pos, images = 12, 0
    while pos + 8 <= len(data):
        kind, length = struct.unpack_from("<4sI", data, pos)
        start = pos + 8
        pos = start + length + (length & 1)
        if pos > len(data):
            return False
        if kind == b"VP8X":
            if start != 20 or length != 10 or data[start] & 0x02:
                return False
            width = 1 + int.from_bytes(data[start + 4:start + 7], "little")
            height = 1 + int.from_bytes(data[start + 7:start + 10], "little")
        elif kind == b"VP8 ":
            if length <= 10 or data[start] & 1 or data[start + 3:start + 6] != b"\x9d\x01\x2a":
                return False
            width, height = (v & 0x3fff for v in struct.unpack_from("<HH", data, start + 6))
            images += 1
        elif kind == b"VP8L":
            if length <= 5 or data[start] != 0x2f:
                return False
            bits = struct.unpack_from("<I", data, start + 1)[0]
            if bits >> 29:
                return False
            width, height = 1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff)
            images += 1
        elif kind in (b"ANIM", b"ANMF"):
            return False
        else:
            continue
        dimensions(width, height)
    return pos == len(data) and images == 1


def valid_ico(data):
    if len(data) < 22 or data[:4] != b"\x00\x00\x01\x00":
        return False
    count = int.from_bytes(data[4:6], "little")
    end = 6 + 16 * count
    if not 1 <= count <= 64 or end > len(data):
        return False
    total = 0
    for entry in range(6, end, 16):
        length, offset = struct.unpack_from("<II", data, entry + 8)
        total += length
        if total > len(data):  # entries sharing one image would multiply the inflate work
            return False
        if not end <= offset or not 0 < length <= len(data) - offset:
            return False
        image = data[offset:offset + length]
        if image.startswith(b"\x89PNG"):
            if not valid_png(image):
                return False
        elif len(image) >= 40 and int.from_bytes(image[:4], "little") in (40, 108, 124):
            width, height = struct.unpack_from("<ii", image, 4)
            if not (1 <= width <= 256 and 2 <= height <= 512):
                return False
        else:
            return False
    return True


RASTER = {"image/png": valid_png, "image/jpeg": valid_jpeg,
          "image/webp": valid_webp, "image/x-icon": valid_ico}
