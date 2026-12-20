"""Size limits and header measurement for every image the shell is allowed to decode.

The shell's image decoder trusts a header's width and height, so a few hundred bytes can ask it for
gigabytes. Nothing from a card reaches it unless the helper has measured the bytes it is about to
hand over (the same bytes, in memory, that it then writes to its private cache) and they pass.
Anything that can't be measured with confidence is refused, never guessed.
"""
import os
import struct


class Refused(Exception):
    """`reason` is a protocol reason string the UI already knows how to show as 'no preview'."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


# Bytes. Previews are shown large, so they get the larger budget; a grid thumbnail that falls back to
# decoding the original is a smaller file than that, and many are cached, so it gets a tighter one.
MAX_BYTES = 40 * 1024 * 1024
THUMB_MAX_BYTES = 16 * 1024 * 1024

# Decoded pixels, by format: JPEG is decoded already scaled down, so it costs far less per pixel than
# the others, which are decoded whole at 4 bytes a pixel. For previews, 110 MP lets a 102 MP
# medium-format JPEG (11648 x 8736) through, and 64 MP is what Qt's 256 MB default allocation limit
# allows anyway. For grid thumbnails, 52 MP covers 48 MP phones and 50 MP bodies, 26 MP a 24 MP export.
# The per-side cap catches thin strips that stay under the area. Embedded EXIF thumbnails and video
# frames are tiny by nature.
MAX_PIXELS, MAX_SIDE = {"jpeg": 110_000_000, "other": 64_000_000}, 32768
THUMB_PIXELS, THUMB_SIDE = {"jpeg": 52_000_000, "other": 26_000_000}, 16384
EMBEDDED_PIXELS, EMBEDDED_SIDE = 4_000_000, 4096

_CHUNK = 1024 * 1024
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_PNG = b"\x89PNG\r\n\x1a\n"
EXT = {"jpeg": "jpg", "png": "png", "gif": "gif", "bmp": "bmp", "webp": "webp"}


def jpeg_size(data):
    """(width, height) of a JPEG, or None. Refuses (None) a second SOF before the scan, because
    decoders disagree about which one counts."""
    if data[:2] != b"\xff\xd8":
        return None
    i, n, dims = 2, len(data), None
    for _ in range(4096):
        if i + 2 > n or data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m == 0x01 or 0xD0 <= m <= 0xD8:
            i += 2
            continue
        if m == 0xD9:
            return None
        if i + 4 > n:
            return None
        ln = struct.unpack(">H", data[i + 2:i + 4])[0]
        if ln < 2:
            return None
        if m in _SOF:
            if dims or ln < 8 or i + 9 > n:
                return None
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            if not (w and h):
                return None
            dims = (w, h)
        elif m == 0xDA:
            return dims
        i += 2 + ln
    return None


def _png(d):
    if d[:8] == _PNG and d[8:16] == b"\0\0\0\x0dIHDR" and len(d) >= 24:
        return struct.unpack(">II", d[16:24])


def _gif(d):
    if d[:6] not in (b"GIF87a", b"GIF89a") or len(d) < 13:
        return None
    w, h = struct.unpack("<HH", d[6:10])
    i = 13 + (3 * (2 << (d[10] & 7)) if d[10] & 0x80 else 0)
    for _ in range(4096):                       # skip extensions up to the first frame
        if i >= len(d):
            return None
        if d[i] == 0x2C:                        # frame descriptor: it may be larger than the screen
            if i + 10 > len(d):
                return None
            fw, fh = struct.unpack("<HH", d[i + 5:i + 9])
            return max(w, fw), max(h, fh)
        if d[i] != 0x21 or i + 2 > len(d):
            return None
        i += 2
        while i < len(d) and d[i]:
            i += 1 + d[i]
        i += 1
    return None


def _bmp(d):
    if d[:2] != b"BM" or len(d) < 26:
        return None
    hs = struct.unpack("<I", d[14:18])[0]
    if hs == 12:
        return struct.unpack("<HH", d[18:22])
    if hs in (40, 52, 56, 64, 108, 124) and len(d) >= 26:
        w, h = struct.unpack("<ii", d[18:26])
        return (w, abs(h)) if w > 0 else None


def _webp(d):
    if d[:4] != b"RIFF" or d[8:12] != b"WEBP" or len(d) < 25:
        return None
    t = d[12:16]
    if t == b"VP8X" and len(d) >= 30:           # canvas size; animated files draw every frame inside it
        return (1 + int.from_bytes(d[24:27], "little"), 1 + int.from_bytes(d[27:30], "little"))
    if t == b"VP8 " and len(d) >= 30 and d[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", d[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if t == b"VP8L" and d[20] == 0x2F:
        bits = struct.unpack("<I", d[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1


def sniff(d):
    """Format by content, never by file name (Qt sniffs content too)."""
    if d[:2] == b"\xff\xd8":
        return "jpeg"
    if d[:8] == _PNG:
        return "png"
    if d[:4] == b"GIF8":
        return "gif"
    if d[:2] == b"BM":
        return "bmp"
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP":
        return "webp"
    if d[:4] in (b"II*\0", b"MM\0*"):
        return "tiff"
    return None


def check(data, max_pixels=MAX_PIXELS, max_side=MAX_SIDE, formats=None):
    """-> format name if `data` is a measurable image within the limits; else raises Refused."""
    fmt = sniff(data[:16])
    if fmt == "tiff":
        raise Refused("no-decoder")             # IFD chains, tiles and sub-pages: not measurable here
    if fmt is None or (formats and fmt not in formats):
        raise Refused("no-preview")
    dims = {"jpeg": jpeg_size, "png": _png, "gif": _gif, "bmp": _bmp, "webp": _webp}[fmt](data)
    if not dims or not (dims[0] and dims[1]):
        raise Refused("unreadable")
    if isinstance(max_pixels, dict):
        max_pixels = max_pixels.get(fmt, max_pixels["other"])
    if max(dims) > max_side or dims[0] * dims[1] > max_pixels:
        raise Refused("too-large")
    return fmt


def read_capped(fd, size, limit, token=None):
    """The first bytes of an open file, at most `limit`, via pread so the descriptor's offset never
    matters. A file bigger than `limit` (or one that grows past it while we read) is refused."""
    if size > limit:
        raise Refused("too-large")
    out, got = [], 0
    while True:
        if token:
            token.check()
        b = os.pread(fd, min(_CHUNK, limit + 1 - got), got)
        if not b:
            return b"".join(out)
        got += len(b)
        if got > limit:
            raise Refused("too-large")
        out.append(b)
