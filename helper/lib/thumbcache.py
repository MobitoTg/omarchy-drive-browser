"""On-disk thumbnail cache: ~/.cache/drivedrop/thumbs, capped, least-recently-used out first.

Keyed by (filesystem id, relative path, size, mtime), not by mount path, so re-inserting a card
is instant. Every key is a sha1 hex digest, so nothing from the card ever becomes a file name.
Failures are cached too (a `.json` with no `.jpg`) so a corrupt file isn't retried every scan.
"""
import hashlib
import json
import os
import threading

DEFAULT_CAP = 200 * 1024 * 1024
# Bump when what an entry may contain changes: old entries (made before the pixel limits) then miss.
KEY_VERSION = "2"
DECODE_EXT = {"jpg", "png", "gif", "bmp", "webp"}


def default_root():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "drivedrop", "thumbs")


def make_key(fs_id, q, size, mtime_ns):
    h = hashlib.sha1()
    for part in (KEY_VERSION, fs_id, q, str(size), str(mtime_ns)):
        h.update(part.encode("utf-8", "surrogateescape"))
        h.update(b"\0")
    return h.hexdigest()


class Cache:
    def __init__(self, root=None, cap=DEFAULT_CAP):
        self.root = root or default_root()
        self.cap = cap
        self._lock = threading.Lock()
        self._written = 0
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.prune()

    def _p(self, key, ext):
        return os.path.join(self.root, key + ext)

    def get(self, key):
        """-> meta dict (with 'file' when a jpg is cached) or None. Touches mtime for LRU."""
        try:
            with open(self._p(key, ".json"), "rb") as f:
                meta = json.loads(f.read(4096))
            if meta.get("status") == "decode" and meta.get("ext") in DECODE_EXT:
                jp = self._p(key, "." + meta["ext"])
                os.utime(jp)                          # missing copy: OSError, a miss
                meta["file"] = jp
            elif meta.get("status") == "ok":
                jp = self._p(key, ".jpg")
                with open(jp, "rb") as f:
                    if f.read(2) != b"\xff\xd8":          # corrupt entry: treat as a miss
                        return None
                meta["file"] = jp
                os.utime(jp)
            os.utime(self._p(key, ".json"))
            return meta
        except (OSError, ValueError):
            return None

    def put(self, key, meta, jpeg=None, ext=".jpg"):
        """Store meta (and the jpeg bytes if any). Atomic; failures to write are non-fatal."""
        try:
            if jpeg is not None:
                self._write(self._p(key, ext), jpeg)
            self._write(self._p(key, ".json"), json.dumps(meta).encode())
        except OSError:
            return
        self._written += len(jpeg or b"") + 200
        if self._written > self.cap // 10:
            self.prune()

    def put_file(self, key, meta, data, name_ext):
        """Store an extra file (preview) next to the entry; returns its path or None."""
        p = self._p(key, name_ext)
        try:
            self._write(p, data)
        except OSError:
            return None
        self._written += len(data)
        if self._written > self.cap // 10:
            self.prune()
        return p

    def _write(self, path, data):
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def prune(self):
        """Delete least-recently-used files until the cache is under 90% of the cap."""
        with self._lock:
            self._written = 0
            files = []
            total = 0
            try:
                with os.scandir(self.root) as it:
                    for e in it:
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if e.name.endswith(".tmp"):
                            if st.st_mtime < _now() - 3600:
                                _rm(e.path)
                            continue
                        files.append((st.st_mtime, st.st_size, e.path))
                        total += st.st_size
            except OSError:
                return 0
            if total <= self.cap:
                return 0
            files.sort()
            freed = 0
            for _, size, path in files:
                if total <= self.cap * 0.9:
                    break
                _rm(path)
                total -= size
                freed += size
            return freed


def _now():
    import time
    return time.time()


def _rm(p):
    try:
        os.unlink(p)
    except OSError:
        pass
