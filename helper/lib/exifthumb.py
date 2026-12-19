"""Pull the embedded preview JPEG out of a JPG or CR2 by reading a few KB, never the whole file.

Canon stores a 160x120 JPEG in IFD1 of every JPG (inside the Exif APP1 segment) and every CR2
(TIFF IFD1), and a full-size JPEG in the CR2's IFD0 strip. Everything read here is hostile:
loops, huge counts, and offsets past EOF all end in NoPreview, never a hang.
"""
import os
import struct

from jobs import Cancelled

MAX_ENTRIES = 512
MAX_THUMB = 512 * 1024          # embedded thumbnails are ~10 KB
MAX_PREVIEW = 16 * 1024 * 1024  # CR2 IFD0 preview is ~2 MB
BLOCK = 4096
READ_BUDGET = 256 * 1024        # total bytes one thumbnail may read through the block cache

T_ORIENT, T_WIDTH, T_LENGTH = 0x0112, 0x0100, 0x0101
T_STRIP_OFF, T_STRIP_LEN = 0x0111, 0x0117
T_JPEG_OFF, T_JPEG_LEN = 0x0201, 0x0202
T_EXIF_IFD, T_PIXX, T_PIXY = 0x8769, 0xA002, 0xA003


class NoPreview(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class Reader:
    """pread() through a 4 KB block cache with a byte budget, so a hostile file can't make us
    read a lot and a flaky card isn't hit with many tiny reads."""

    def __init__(self, fd, size, token=None, budget=READ_BUDGET):
        self.fd, self.size, self.token, self.budget = fd, size, token, budget
        self._blocks = {}
        self.bytes_read = 0

    def read(self, off, n):
        if off < 0 or n < 0 or off + n > self.size:
            raise NoPreview("truncated")
        if n == 0:
            return b""
        first, last = off // BLOCK, (off + n - 1) // BLOCK
        out = []
        for b in range(first, last + 1):
            blk = self._blocks.get(b)
            if blk is None:
                if self.token:
                    self.token.check()
                self.bytes_read += BLOCK
                if self.bytes_read > self.budget:
                    raise NoPreview("too-large")
                blk = os.pread(self.fd, BLOCK, b * BLOCK)
                self._blocks[b] = blk
            out.append(blk)
        data = b"".join(out)
        start = off - first * BLOCK
        chunk = data[start:start + n]
        if len(chunk) != n:
            raise NoPreview("truncated")
        return chunk

    def read_big(self, off, n):
        """One direct read for an embedded image already validated against the file size."""
        if off < 0 or n < 0 or off + n > self.size:
            raise NoPreview("truncated")
        if self.token:
            self.token.check()
        data = os.pread(self.fd, n, off)
        if len(data) != n:
            raise NoPreview("truncated")
        return data


def jpeg_size(data):
    """(width, height) from the first SOF marker, or None."""
    if data[:2] != b"\xff\xd8":
        return None
    i, n = 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if m in (0xD9, 0xDA):
            return None
        ln = struct.unpack(">H", data[i + 2:i + 4])[0]
        if ln < 2:
            return None
        if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 9 > n:
                return None
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return (w, h) if w and h else None
        i += 2 + ln
    return None


class Tiff:
    """Just enough TIFF: IFD chain walking with hard limits."""

    def __init__(self, r, base, end):
        self.r, self.base, self.end = r, base, end        # end = first byte past the TIFF region
        hdr = r.read(base, 8)
        if hdr[:2] == b"II":
            self.e = "<"
        elif hdr[:2] == b"MM":
            self.e = ">"
        else:
            raise NoPreview("not-tiff")
        if struct.unpack(self.e + "H", hdr[2:4])[0] != 42:
            raise NoPreview("not-tiff")
        self.first = struct.unpack(self.e + "I", hdr[4:8])[0]
        self.is_cr2 = r.size >= base + 12 and r.read(base + 8, 2) == b"CR" if base == 0 else False

    def ifd(self, off):
        """-> (entries {tag: (type, count, valbytes)}, next_off)."""
        r, e = self.r, self.e
        if off < 8 or self.base + off + 2 > self.end:
            raise NoPreview("bad-offset")
        n = struct.unpack(e + "H", r.read(self.base + off, 2))[0]
        if n > MAX_ENTRIES or self.base + off + 2 + n * 12 + 4 > self.end:
            raise NoPreview("bad-ifd")
        raw = r.read(self.base + off + 2, n * 12 + 4)
        out = {}
        for k in range(n):
            tag, typ, cnt = struct.unpack(e + "HHI", raw[k * 12:k * 12 + 8])
            out[tag] = (typ, cnt, raw[k * 12 + 8:k * 12 + 12])
        return out, struct.unpack(e + "I", raw[n * 12:n * 12 + 4])[0]

    def chain(self, limit=3):
        seen, off, res = set(), self.first, []
        while off and off not in seen and len(res) < limit:
            seen.add(off)
            ents, off2 = self.ifd(off)
            res.append(ents)
            off = off2
        return res

    def num(self, ent):
        """First SHORT/LONG value of an entry (inline, or fetched from its offset)."""
        typ, cnt, val = ent
        size = {3: 2, 4: 4}.get(typ)
        if size is None or cnt < 1:
            return None
        if size * cnt <= 4:
            raw = val[:size]
        else:
            off = struct.unpack(self.e + "I", val)[0]
            if self.base + off + size > self.end:
                raise NoPreview("bad-offset")
            raw = self.r.read(self.base + off, size)
        return struct.unpack(self.e + ("H" if size == 2 else "I"), raw)[0]



def _find_tiff(r):
    """-> (kind, Tiff). kind is 'jpg' or 'tiff'."""
    head = r.read(0, min(4, r.size)) if r.size >= 4 else b""
    if head[:2] == b"\xff\xd8":
        pos = 2
        for _ in range(40):
            m = r.read(pos, 4)
            if m[0] != 0xFF:
                raise NoPreview("no-exif")
            mk = m[1]
            if mk == 0xFF:
                pos += 1
                continue
            if mk in (0xD9, 0xDA):
                raise NoPreview("no-exif")
            ln = struct.unpack(">H", m[2:4])[0]
            if ln < 2:
                raise NoPreview("corrupt")
            if mk == 0xE1 and ln >= 16 and r.read(pos + 4, 6) == b"Exif\x00\x00":
                base = pos + 10
                return "jpg", Tiff(r, base, pos + 2 + ln)
            pos += 2 + ln
        raise NoPreview("no-exif")
    if head[:2] in (b"II", b"MM"):
        return "tiff", Tiff(r, 0, r.size)
    raise NoPreview("unsupported-format")


def letterbox_crop(tw, th, sw, sh):
    """Canon letterboxes the photo's aspect into a 4:3 thumbnail. Return the (x, y, w, h)
    rectangle of real picture, in thumbnail pixels."""
    if not (sw and sh and tw and th):
        return (0, 0, tw, th)
    ta, sa = tw / th, sw / sh
    if abs(ta - sa) / sa < 0.02:
        return (0, 0, tw, th)
    if sa > ta:
        h = max(1, round(tw / sa))
        return (0, (th - h) // 2, tw, h)
    w = max(1, round(th * sa))
    return ((tw - w) // 2, 0, w, th)


def _info(r):
    """-> dict(kind, tiff, ifds, orient, src_w, src_h)."""
    kind, t = _find_tiff(r)
    ifds = t.chain()
    if not ifds:
        raise NoPreview("no-exif")
    ifd0 = ifds[0]
    orient = t.num(ifd0[T_ORIENT]) if T_ORIENT in ifd0 else 1
    if orient not in range(1, 9):
        orient = 1
    sw = sh = None
    if T_EXIF_IFD in ifd0:
        try:
            eoff = t.num(ifd0[T_EXIF_IFD])
            ex, _ = t.ifd(eoff)
            sw = t.num(ex[T_PIXX]) if T_PIXX in ex else None
            sh = t.num(ex[T_PIXY]) if T_PIXY in ex else None
        except NoPreview:
            pass
    return {"kind": kind, "tiff": t, "ifds": ifds, "orient": orient, "src_w": sw, "src_h": sh}


def _slice(t, ent_off, ent_len, cap, region):
    off, ln = t.num(ent_off), t.num(ent_len)
    if not off or not ln or ln > cap or t.base + off + ln > region:
        raise NoPreview("no-preview" if not ln else "bad-offset")
    return t.base + off, ln


def read_thumb(fd, size, token=None):
    """-> dict(data, orient, crop, tw, th, src_w, src_h). Raises NoPreview / Cancelled."""
    r = Reader(fd, size, token)
    info = _info(r)
    t, ifds = info["tiff"], info["ifds"]
    if len(ifds) < 2 or T_JPEG_OFF not in ifds[1] or T_JPEG_LEN not in ifds[1]:
        raise NoPreview("no-preview")
    start, ln = _slice(t, ifds[1][T_JPEG_OFF], ifds[1][T_JPEG_LEN], MAX_THUMB, t.end)
    data = r.read_big(start, ln)
    dims = jpeg_size(data)
    if not dims:
        raise NoPreview("corrupt")
    tw, th = dims
    crop = letterbox_crop(tw, th, info["src_w"], info["src_h"])
    return {"data": data, "orient": info["orient"], "crop": crop, "tw": tw, "th": th,
            "src_w": info["src_w"], "src_h": info["src_h"]}


def read_preview(fd, size, token=None):
    """Full-size embedded JPEG of a CR2 (IFD0 strip). -> dict(data, orient, w, h)."""
    r = Reader(fd, size, token)
    info = _info(r)
    if info["kind"] != "tiff" or not info["tiff"].is_cr2:
        raise NoPreview("unsupported-format")
    t, ifd0 = info["tiff"], info["ifds"][0]
    if T_STRIP_OFF not in ifd0 or T_STRIP_LEN not in ifd0:
        raise NoPreview("no-preview")
    start, ln = _slice(t, ifd0[T_STRIP_OFF], ifd0[T_STRIP_LEN], MAX_PREVIEW, size)
    data = r.read_big(start, ln)
    dims = jpeg_size(data[:65536])
    if not dims:
        raise NoPreview("corrupt")
    return {"data": data, "orient": info["orient"], "w": dims[0], "h": dims[1]}


def read_orientation(fd, size, token=None):
    return _info(Reader(fd, size, token))["orient"]


__all__ = ["read_thumb", "read_preview", "read_orientation", "NoPreview", "Cancelled",
           "letterbox_crop", "jpeg_size"]
