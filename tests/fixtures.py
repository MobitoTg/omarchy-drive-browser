"""Synthetic JPG / CR2 builders, so tests need no personal photos and can be made hostile."""
import struct

SOI, EOI = b"\xff\xd8", b"\xff\xd9"


def mini_jpeg(w, h, pad=0):
    """Not decodable, but has a valid SOI/SOF/EOI skeleton, which is all the reader inspects."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return SOI + sof + b"\xff\xda\x00\x02" + b"\0" * pad + EOI


def _ifd(entries, next_off, e="<"):
    """entries: list of (tag, type, count, value-int-or-bytes). Returns bytes (offsets already final)."""
    out = struct.pack(e + "H", len(entries))
    for tag, typ, cnt, val in entries:
        v = val if isinstance(val, bytes) else struct.pack(e + ("H" if typ == 3 else "I"), val).ljust(4, b"\0")
        out += struct.pack(e + "HHI", tag, typ, cnt) + v
    return out + struct.pack(e + "I", next_off)


def tiff_body(orient=1, src=(5184, 3456), thumb=None, strip=None, e="<", cr2=False, loop=False,
              ifd1_count=None, thumb_off_override=None):
    """TIFF structure at offset 0 of the returned bytes: IFD0 (+Exif IFD) -> IFD1 (thumb)."""
    thumb = mini_jpeg(160, 120) if thumb is None else thumb
    hdr_len = 16 if cr2 else 8
    ifd0_off = hdr_len
    n0 = 3 + (2 if strip else 0)
    ifd0_len = 2 + n0 * 12 + 4
    exif_off = ifd0_off + ifd0_len
    exif_len = 2 + 2 * 12 + 4
    ifd1_off = exif_off + exif_len
    n1 = ifd1_count if ifd1_count is not None else 2
    ifd1_len = 2 + n1 * 12 + 4 if n1 < 1000 else 0
    data_off = ifd1_off + ifd1_len
    strip_off = data_off + len(thumb)
    ent0 = [(0x0112, 3, 1, orient), (0x8769, 4, 1, exif_off), (0x0100, 4, 1, 100)]
    if strip:
        ent0 += [(0x0111, 4, 1, strip_off), (0x0117, 4, 1, len(strip))]
    exif = [(0xA002, 4, 1, src[0]), (0xA003, 4, 1, src[1])]
    toff = data_off if thumb_off_override is None else thumb_off_override
    ent1 = [(0x0201, 4, 1, toff), (0x0202, 4, 1, len(thumb))][:n1]
    head = (b"II" if e == "<" else b"MM") + struct.pack(e + "HI", 42, ifd0_off)
    if cr2:
        head += b"CR\x02\x00" + struct.pack(e + "I", 0)
    body = head + _ifd(ent0, ifd1_off, e) + _ifd(exif, 0, e)
    body += _ifd(ent1, ifd0_off if loop else 0, e) if n1 < 1000 else struct.pack(e + "H", 60000)
    return body + thumb + (strip or b"")


def make_cr2(**kw):
    return tiff_body(cr2=True, **kw)


def make_jpg(orient=1, src=(5184, 3456), thumb=None, **kw):
    """JPEG with an Exif APP1 holding the TIFF structure (offsets are relative to the TIFF header)."""
    tiff = tiff_body(orient=orient, src=src, thumb=thumb, **kw)
    payload = b"Exif\x00\x00" + tiff
    return SOI + b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload + mini_jpeg(src[0], src[1])[2:]
