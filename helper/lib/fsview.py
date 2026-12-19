"""Safe path handling and folder listing for a mounted card.

Paths cross the helper boundary only as `q`: the path relative to the mount root, percent-encoded
from its raw bytes. That is lossless for any name a card can hold (newlines, leading dashes,
invalid UTF-8) and the same encoding a file:// URI needs. Names are never joined into a shell
string; the helper has no shell anywhere.
"""
import os
from urllib.parse import quote_from_bytes, unquote_to_bytes

from sanitize import display

HIDDEN_NAMES = {"system volume information", "$recycle.bin", "lost.dir", "lost+found",
                "found.000", "spotlight-v100", "fseventsd"}
MAX_ENTRIES = 50000

IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"}
NO_DECODER_IMAGE_EXT = {"heic", "heif", "avif"}
RAW_EXT = {"cr2", "cr3", "crw", "nef", "arw", "raf", "dng", "orf", "rw2", "pef"}
VIDEO_EXT = {"mov", "mp4", "m4v", "avi", "mkv", "mts", "m2ts", "mpg", "mpeg", "3gp", "webm"}


class BadPath(Exception):
    pass


def encode_q(rel_bytes):
    return quote_from_bytes(rel_bytes, safe="/")


def decode_q(q):
    """-> relative path bytes; raises BadPath for anything that could leave the root."""
    if not isinstance(q, str) or len(q) > 4096:
        raise BadPath("bad path")
    raw = unquote_to_bytes(q)
    if b"\0" in raw:
        raise BadPath("bad path")
    if raw == b"":
        return raw
    for part in raw.split(b"/"):
        if part in (b"", b".", b".."):
            raise BadPath("bad path")
    return raw


def resolve(mount, q):
    """Absolute path for `q` under `mount`; no `..`, and the real path must stay inside."""
    raw = decode_q(q)
    mount_b = os.fsencode(mount)
    path = os.path.join(mount_b, raw) if raw else mount_b
    real_root = os.path.realpath(mount_b)
    real = os.path.realpath(path)
    if real != real_root and not real.startswith(real_root + b"/"):
        raise BadPath("outside the drive")
    return os.fsdecode(path)


def kind_of(name, is_dir):
    if is_dir:
        return "dir"
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext in IMAGE_EXT or ext in NO_DECODER_IMAGE_EXT:
        return "image"
    if ext in RAW_EXT:
        return "raw"
    if ext in VIDEO_EXT:
        return "video"
    return "other"


def is_hidden(name):
    return name.startswith(".") or name.lower() in HIDDEN_NAMES


def find_dcim(mount):
    """Name of the DCIM folder at the card root (any case), or None. Not followed if a symlink."""
    try:
        with os.scandir(mount) as it:
            for e in it:
                if e.name.lower() == "dcim" and e.is_dir(follow_symlinks=False):
                    return e.name
    except OSError:
        return None
    return None


def sort_items(items):
    """Folders first, then modified time descending; ties by name descending (so clockless
    cameras with identical mtimes still list newest-numbered first)."""
    items.sort(key=lambda i: i["_raw"], reverse=True)
    items.sort(key=lambda i: i["_mtime"], reverse=True)
    items.sort(key=lambda i: not i["dir"])
    return items


def list_dir(mount, q, token=None, cap=MAX_ENTRIES):
    """-> (sorted items, truncated). Symlinks and hidden/system names are skipped; a file that
    can't be stat'ed is returned with error=True instead of failing the listing."""
    path = resolve(mount, q)
    base_q = q
    items = []
    truncated = False
    mount_b = os.fsencode(mount)
    with os.scandir(path) as it:
        for e in it:
            if token is not None:
                token.check()
            name = e.name
            if is_hidden(name):
                continue
            try:
                if e.is_symlink():
                    continue
                is_dir = e.is_dir(follow_symlinks=False)
                st = e.stat(follow_symlinks=False)
                size, mtime, err = st.st_size, st.st_mtime_ns, False
            except OSError:
                is_dir, size, mtime, err = False, 0, 0, True
            if len(items) >= cap:
                truncated = True
                break
            raw = os.fsencode(name)
            child_q = (base_q + "/" if base_q else "") + encode_q(raw)
            it_ = {
                "name": display(name),
                "q": child_q,
                "dir": is_dir,
                "kind": kind_of(name, is_dir),
                "size": 0 if is_dir else size,
                "mtime": mtime // 1_000_000_000,
                "uri": "file://" + encode_q(os.path.join(os.fsencode(path), raw)),
                "_raw": raw, "_mtime": mtime,
            }
            if err:
                it_["error"] = True
            items.append(it_)
    sort_items(items)
    for i in items:
        del i["_raw"], i["_mtime"]
    return items, truncated


def open_target(mount):
    """Where the panel should open. Camera card (DCIM present): the photo folder if there is
    exactly one, else the DCIM folder list. Anything else: the root."""
    dcim = find_dcim(mount)
    if dcim is None:
        return {"camera": False, "q": "", "single": False}
    dq = encode_q(os.fsencode(dcim))
    subs = []
    try:
        with os.scandir(os.path.join(mount, dcim)) as it:
            for e in it:
                if not is_hidden(e.name) and e.is_dir(follow_symlinks=False):
                    subs.append(e.name)
    except OSError:
        return {"camera": True, "q": dq, "single": False}
    if len(subs) == 1:
        return {"camera": True, "q": dq + "/" + encode_q(os.fsencode(subs[0])), "single": True}
    return {"camera": True, "q": dq, "single": False}
