"""Drive Browser helper protocol: JSON lines in on stdin, JSON lines out on stdout.

Request   {"id": 7, "op": "list", ...}      -> exactly one {"id": 7, "ok": true, ...} or
                                               {"id": 7, "ok": false, "error": {"code", "message", ...}}
Events    {"event": "volumes" | "volume.removed" | "list.batch" | "thumb" | "volume.error", ...}

Ops: hello, refresh, mount, open, list, thumbs, preview, cancel, eject, shutdown.
Volumes are named by the id from the `volumes` event; paths are always `q` (see fsview).
"""
import json
import os
import stat as statmod
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import exifthumb
import fsview
import imgsafe
import udisks as ud
from jobs import Cancelled, Pool, Registry
from log import log
from sanitize import display
from thumbcache import Cache, make_key

BATCH = 200
VIDEO_TIMEOUT = 20
BUSY_RETRIES = 2                       # extra unmount tries when "busy" has no outside holder
BUSY_RETRY_DELAY = 0.7
MAX_VIDEO_THUMB = 512 * 1024
NO_EMBEDDED = {"no-exif", "no-preview", "not-tiff", "unsupported-format"}
PRIO_VISIBLE, PRIO_NEAR, PRIO_REST, PRIO_VIDEO = 0, 1, 2, 3


class Err(Exception):
    def __init__(self, code, message="", **extra):
        super().__init__(code)
        self.code, self.message, self.extra = code, message, extra


class Service:
    def __init__(self, emit, udisks=None, cache=None, holders=ud.holders, automount=True, workers=2):
        self._emit = emit
        self._emit_lock = threading.Lock()
        self.ud = udisks or ud.Udisks()
        self.cache = cache or Cache()
        self.holders = holders
        self.automount = automount
        self.registry = Registry()
        self.pool = Pool(workers)
        self.exec = ThreadPoolExecutor(8, thread_name_prefix="op")
        self.video_lock = threading.Lock()          # one ffmpegthumbnailer at a time
        self.vols = {}                              # id -> volume (with private fields)
        self.ours = set()                           # volumes we mounted
        self.camera = {}                            # id -> bool, learnt when opened/mounted
        self.busy = {}                              # id -> "mounting" | "ejecting"
        self.attempted = set()                      # volumes automount has already tried
        self.ejected = set()
        self.parked = set()                         # ejected, but the card is still in its slot: hidden until it is taken out
        self._state_lock = threading.RLock()
        self._vol_locks = {}
        self.stopping = threading.Event()

    # ------------------------------------------------------------ plumbing

    def emit(self, obj):
        line = json.dumps(obj, separators=(",", ":"))
        with self._emit_lock:
            self._emit(line)

    def _vlock(self, vid):
        with self._state_lock:
            return self._vol_locks.setdefault(vid, threading.Lock())

    def handle(self, msg):
        """Dispatch one decoded request. Returns immediately; work runs on the op pool."""
        rid = msg.get("id") if isinstance(msg, dict) else None
        op = msg.get("op") if isinstance(msg, dict) else None
        fn = getattr(self, "op_" + op, None) if isinstance(op, str) and op.isidentifier() else None
        if fn is None:
            self.emit({"id": rid, "ok": False, "error": {"code": "bad_request", "message": "unknown op"}})
            return
        if op in ("cancel", "shutdown"):
            self._run(rid, op, fn, msg)
        else:
            self.exec.submit(self._run, rid, op, fn, msg)

    def _run(self, rid, op, fn, msg):
        try:
            res = fn(msg, rid) or {}
            self.emit({"id": rid, "ok": True, **res})
        except Cancelled:
            self.emit({"id": rid, "ok": False, "error": {"code": "cancelled", "message": "Cancelled"}})
        except Err as e:
            log("op.error", op=op, code=e.code)
            self.emit({"id": rid, "ok": False, "error": {"code": e.code, "message": e.message, **e.extra}})
        except fsview.BadPath:
            self.emit({"id": rid, "ok": False, "error": {"code": "bad_path", "message": "Bad path"}})
        except OSError as e:
            code = "gone" if e.errno in (5, 19, 2, 107) else "io"
            log("op.oserror", op=op, errno=e.errno)
            self.emit({"id": rid, "ok": False, "error": {"code": code, "message": "Can't read the drive"}})
        except Exception as e:                      # a bug must not take the helper down
            log("op.crash", op=op, err=type(e).__name__)
            self.emit({"id": rid, "ok": False, "error": {"code": "internal", "message": "Internal error"}})

    def _vol(self, msg):
        vid = msg.get("vol")
        with self._state_lock:
            v = self.vols.get(vid)
        if v is None:
            raise Err("gone", "That drive isn't there any more")
        return v

    def _mounted(self, msg):
        v = self._vol(msg)
        if not v.get("mountpoint"):
            raise Err("not_mounted", "Not mounted")
        return v

    # ------------------------------------------------------------ volumes

    def _public(self, v):
        out = ud.public(v)
        vid = v["id"]
        out["state"] = self.busy.get(vid) or v["state"]
        out["camera"] = self.camera.get(vid)
        out["mounted_by_us"] = vid in self.ours
        return out

    def volumes(self):
        with self._state_lock:
            return [self._public(v) for v in self.vols.values()]

    def refresh(self):
        """Re-read udisks; emit `volumes` when anything changed, and clean up after pulled drives."""
        fresh = {v["id"]: v for v in self.ud.snapshot()}
        with self._state_lock:
            # a volume that is mounted (again) is in use, so it is never hidden
            self.parked &= {k for k, v in fresh.items() if v["state"] != "mounted"}
            fresh = {k: v for k, v in fresh.items() if k not in self.parked}
            before = {k: self._public(v) for k, v in self.vols.items()}
            gone = [k for k in self.vols if k not in fresh]
            old = {k: self.vols[k] for k in gone}
            self.vols = fresh
            for k in gone:
                self.camera.pop(k, None)
                self.attempted.discard(k)
                self.ours.discard(k)
            new = [k for k in fresh if k not in before]
            after = {k: self._public(v) for k, v in self.vols.items()}
        for k in gone:
            v = old[k]
            n = self.registry.cancel(vol=k)
            stuck = self.pool.abandon(k)
            ejected = k in self.ejected
            self.ejected.discard(k)
            log("volume.removed", cancelled=n, stuck=stuck, ejected=ejected)
            # a read-write drive pulled without eject may be dirty; a read-only one can't be
            self.emit({"event": "volume.removed", "vol": k, "name": v["name"], "ejected": ejected,
                       "unsafe": bool(v["state"] == "mounted" and not v["readonly"] and not ejected)})
        if before != after:
            self.emit({"event": "volumes", "volumes": list(after.values())})
        if self.automount:
            for k in new:
                if fresh[k]["state"] == "available" and k not in self.attempted:
                    self.attempted.add(k)
                    self.exec.submit(self._auto, k)
        return list(after.values())

    def _auto(self, vid):
        try:
            self._do_mount(vid)
        except Err as e:
            self.emit({"event": "volume.error", "vol": vid, "code": e.code, "message": e.message})
        except Exception as e:
            log("automount.crash", err=type(e).__name__)

    def op_hello(self, msg, rid):
        return {"version": 1, "volumes": self.refresh()}

    op_refresh = op_hello

    def _set_busy(self, vid, what):
        with self._state_lock:
            if what:
                self.busy[vid] = what
            else:
                self.busy.pop(vid, None)
        self.emit({"event": "volumes", "volumes": self.volumes()})

    # ------------------------------------------------------------ mount

    def op_mount(self, msg, rid):
        return self._do_mount(msg.get("vol"))

    def _do_mount(self, vid):
        with self._state_lock:
            v = self.vols.get(vid)
        if v is None:
            raise Err("gone", "That drive isn't there any more")
        if v["state"] == "locked":
            raise Err("locked", "Locked: unlock it in Removable Drives")
        if v["state"] == "unsupported":
            raise Err("unsupported", "This filesystem can't be opened")
        lock = self._vlock(vid)
        if not lock.acquire(blocking=False):
            return {"volume": self._public(v), "duplicate": True}
        try:
            if v["mountpoint"]:                     # mounted by someone else (or already by us): use as is
                self.camera[vid] = fsview.find_dcim(v["mountpoint"]) is not None
                return {"volume": self._public(v), "already": True}
            self._set_busy(vid, "mounting")
            try:
                self._mount_locked(vid, v)
            finally:
                self._set_busy(vid, None)
        finally:
            lock.release()
        self.refresh()
        with self._state_lock:
            return {"volume": self._public(self.vols[vid])} if vid in self.vols else {"volume": None}

    def _mount_locked(self, vid, v):
        # Whether it's a camera card is only visible once mounted, so look read-only first and
        # remount read-write only for drives that turn out not to have a DCIM folder.
        ok, code, msg, mp = self.ud.mount(v["device"], True)
        if not ok:
            raise Err(code, msg)
        if code == "ok":
            self.ours.add(vid)
        if not mp:
            self.refresh()
            mp = (self.vols.get(vid) or {}).get("mountpoint")
        camera = bool(mp) and fsview.find_dcim(mp) is not None
        self.camera[vid] = camera
        if not ud.decide_mount_readonly(camera, v["media_readonly"]) and mp and vid in self.ours:
            ok, code, msg = self.ud.unmount(v["device"])
            if ok:
                ok, code, msg, mp = self.ud.mount(v["device"], False)
            if not ok:                              # leave it read-only rather than unmounted
                ok2, _, _, mp = self.ud.mount(v["device"], True)
                if not ok2:
                    raise Err(code, msg)
        log("mounted", camera=camera)

    # ------------------------------------------------------------ eject

    def op_eject(self, msg, rid):
        vid = msg.get("vol")
        v = self._vol(msg)
        lock = self._vlock(vid)
        if not lock.acquire(blocking=False):
            return {"duplicate": True}              # a second click while one is running
        try:
            self._set_busy(vid, "ejecting")
            try:
                self.registry.cancel(vol=vid)
                # give in-flight reads a moment to notice, so we don't report ourselves as the holder
                end = time.monotonic() + 2
                while self.pool.busy(vid) and time.monotonic() < end:
                    time.sleep(0.02)
                mp = v.get("mountpoint")
                if mp:
                    self._unmount_with_retry(vid, v["device"], mp)
                self.ours.discard(vid)
                self.ejected.add(vid)
                self.refresh()
                with self._state_lock:
                    cur = self.vols.get(vid)
                    # the volume itself counts too: something may have mounted it again since the unmount
                    remounted = bool(cur) and cur["state"] == "mounted"
                    in_use = remounted or bool(cur and cur["_siblings_mounted"])
                off = False
                # a card reader stays on, or the next card would not be seen until it is replugged
                powers_off = v["can_power_off"] and not v.get("card_reader")
                if cur and powers_off and v["_drive_dev"] and not in_use:
                    off, code, message = self.ud.power_off(v["_drive_dev"])
                safe = off or (not powers_off and not in_use)
                if cur and not safe:
                    self.ejected.discard(vid)
                elif cur and not off:
                    with self._state_lock:
                        self.parked |= {k for k, o in self.vols.items() if o["_drive"] == v["_drive"]}
                    self.refresh()                  # report it gone, as if it had been powered off
                    with self._state_lock:          # still listed: mounted again before it was hidden
                        back = [o for o in self.vols.values() if o["_drive"] == v["_drive"]]
                        remounted = any(o["id"] == vid for o in back)
                    if back:
                        safe = False
                        self.ejected.discard(vid)
                return {"unmounted": not remounted, "powered_off": off, "safe_to_remove": bool(safe)}
            finally:
                self._set_busy(vid, None)
        finally:
            lock.release()

    def _unmount_with_retry(self, vid, device, mp):
        """Unmount; on "busy" look for who holds the drive. A real holder is reported at once. If
        nobody (or only this helper, whose reads we just cancelled) holds it, the kernel is most
        likely still letting go of a just-closed file, so wait a moment and retry."""
        for attempt in range(1 + BUSY_RETRIES):
            ok, code, message = self.ud.unmount(device)
            if ok:
                return
            if code != "busy":
                raise Err(code, message)
            hs = self.holders(mp)
            others = [h for h in hs if h["pid"] != os.getpid()]
            log("eject.busy", attempt=attempt, holders=len(hs), others=len(others),
                stderr=getattr(self.ud, "last_stderr", ""))
            if others or attempt == BUSY_RETRIES:
                raise Err(code, message, holders=others)
            self.registry.cancel(vol=vid)
            time.sleep(BUSY_RETRY_DELAY)

    # ------------------------------------------------------------ browse

    def op_open(self, msg, rid):
        v = self._mounted(msg)
        t = fsview.open_target(v["mountpoint"])
        self.camera[v["id"]] = t["camera"]
        return t

    def op_list(self, msg, rid):
        v = self._mounted(msg)
        token = self.registry.new(v["id"], msg.get("group") or f"list:{rid}")
        try:
            items, truncated = fsview.list_dir(v["mountpoint"], msg.get("q", ""), token)
            for i in range(0, len(items), BATCH):
                token.check()
                self.emit({"event": "list.batch", "req": rid, "vol": v["id"], "items": items[i:i + BATCH]})
            return {"total": len(items), "truncated": truncated}
        finally:
            self.registry.done(token)

    # ------------------------------------------------------------ thumbnails

    def op_cancel(self, msg, rid):
        n = self.registry.cancel(vol=msg.get("vol"), group=msg.get("group"))
        return {"cancelled": n}

    def op_thumbs(self, msg, rid):
        v = self._mounted(msg)
        group = msg.get("group") or "thumbs"
        items = msg.get("items")
        if not isinstance(items, list) or len(items) > 5000:
            raise Err("bad_request", "bad items")
        token = self.registry.new(v["id"], group)
        left, lk = [len(items)], threading.Lock()

        def finish():                       # free the token once its last job has run
            with lk:
                left[0] -= 1
                last = left[0] <= 0
            if last:
                self.registry.done(token)

        for it in items:
            q = it.get("q") if isinstance(it, dict) else it
            prio = it.get("prio", PRIO_REST) if isinstance(it, dict) else PRIO_REST
            if not isinstance(q, str) or prio not in (0, 1, 2):
                continue
            self.pool.submit(prio, v["id"], token, lambda q=q: self._thumb_job(v, q, group, token, finish))
        return {"queued": len(items)}

    def _thumb_job(self, v, q, group, token, finish=lambda: None):
        res = {"event": "thumb", "vol": v["id"], "group": group, "q": q}
        try:
            res.update(self.thumb(v, q, token))
        except Cancelled:
            return
        except fsview.BadPath:
            res.update(status="none", reason="bad-path")
        except OSError as e:
            res.update(status="none", reason="unreadable", transient=True)
            log("thumb.oserror", errno=e.errno)
        finally:
            finish()
        if not token.cancelled:
            self.emit(res)

    def thumb(self, v, q, token=None):
        """-> dict(status ok|decode|none, ...). `ok`: path to a cached JPEG plus orient/crop for
        the UI. `decode`: no embedded preview, `path` is a private cached copy the UI can decode
        (already size- and pixel-checked). The shell never opens a card file. `none`: glyph."""
        fd = fsview.open_beneath(v["mountpoint"], q)
        try:
            return self._thumb_fd(v, q, fd, token)
        finally:
            os.close(fd)

    def _thumb_fd(self, v, q, fd, token):
        st = os.fstat(fd)
        if not statmod.S_ISREG(st.st_mode):
            return {"status": "none", "reason": "not-a-file"}
        fs_id = v["uuid"] or f"{v['size']}:{v['label']}"
        key = make_key(fs_id, q, st.st_size, st.st_mtime_ns)
        meta = self.cache.get(key)
        if meta is not None:
            return self._from_meta(meta, True)
        name = fsview.name_of(q)
        kind = fsview.kind_of(name, False)
        ext = os.path.splitext(name)[1].lower().lstrip(".")
        if kind == "video":
            return self._video(key, fd, token)
        if kind == "raw" and ext != "cr2":
            return {"status": "none", "reason": "unsupported-raw"}      # CR3/NEF/ARW...: later milestone
        if kind not in ("image", "raw"):
            return {"status": "none", "reason": "not-media"}
        if ext in fsview.NO_DECODER_IMAGE_EXT:
            return {"status": "none", "reason": "no-decoder"}
        if token:
            token.check()
        try:
            t = exifthumb.read_thumb(fd, st.st_size, token)
            imgsafe.check(t["data"], imgsafe.EMBEDDED_PIXELS, imgsafe.EMBEDDED_SIDE, ("jpeg",))
        except imgsafe.Refused as e:
            return self._refuse(key, e.reason)
        except exifthumb.NoPreview as e:
            # no embedded preview at all (phone JPG, PNG, edited file): hand the UI a checked private
            # copy to decode; a damaged file (corrupt/truncated/loops) just gets a glyph
            if not (e.reason in NO_EMBEDDED and ext in fsview.IMAGE_EXT):
                return self._refuse(key, "no-preview" if e.reason in NO_EMBEDDED else e.reason)
            try:
                data = imgsafe.read_capped(fd, st.st_size, imgsafe.THUMB_MAX_BYTES, token)
                fmt = imgsafe.check(data, imgsafe.THUMB_PIXELS, imgsafe.THUMB_SIDE)
            except imgsafe.Refused as r:
                return self._refuse(key, r.reason)
            e_ = imgsafe.EXT[fmt]
            self.cache.put(key, {"status": "decode", "ext": e_}, data, "." + e_)
            meta = self.cache.get(key)
            return self._from_meta(meta, False) if meta else {"status": "none", "reason": "unreadable"}
        meta = {"status": "ok", "orient": t["orient"], "crop": list(t["crop"]), "tw": t["tw"], "th": t["th"]}
        self.cache.put(key, meta, t["data"])
        meta = self.cache.get(key) or {**meta, "file": self.cache._p(key, ".jpg")}
        return self._from_meta(meta, False)

    def _refuse(self, key, reason):
        meta = {"status": "none", "reason": reason}
        self.cache.put(key, meta)
        return self._from_meta(meta, False)

    def _from_meta(self, meta, cached):
        s = meta.get("status")
        if s == "ok":
            return {"status": "ok", "path": meta["file"], "orient": meta["orient"], "crop": meta["crop"],
                    "tw": meta["tw"], "th": meta["th"], "cached": cached}
        if s == "decode":
            return {"status": "decode", "path": meta["file"], "cached": cached}
        return {"status": "none", "reason": meta.get("reason", "no-preview"), "cached": cached}

    def _video(self, key, fd, token):
        out = self.cache._p(key, ".jpg")
        with self.video_lock:
            if token:
                token.check()
            try:
                # the already-open file, not its name: the child's /proc/self/fd/N reopens that inode
                p = subprocess.Popen(["ffmpegthumbnailer", "-i", f"/proc/self/fd/{fd}", "-o", out + ".part.jpg",
                                      "-s", "256", "-f"], pass_fds=(fd,),
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return {"status": "none", "reason": "no-decoder"}
            end = time.monotonic() + VIDEO_TIMEOUT
            while p.poll() is None:
                if (token and token.cancelled) or time.monotonic() > end:
                    p.kill()
                    p.wait()
                    try:
                        os.unlink(out + ".part.jpg")
                    except OSError:
                        pass
                    if token:
                        token.check()
                    return {"status": "none", "reason": "timeout"}
                time.sleep(0.02)
        try:
            with open(out + ".part.jpg", "rb") as f:
                data = f.read(MAX_VIDEO_THUMB + 1)
            os.unlink(out + ".part.jpg")
        except OSError:
            data = b""
        try:
            if p.returncode != 0 or len(data) > MAX_VIDEO_THUMB:
                raise imgsafe.Refused("unreadable")
            imgsafe.check(data, imgsafe.EMBEDDED_PIXELS, imgsafe.EMBEDDED_SIDE, ("jpeg",))
        except imgsafe.Refused:
            meta = {"status": "none", "reason": "unreadable"}
            self.cache.put(key, meta)
            return {**meta, "cached": False}
        dims = imgsafe.jpeg_size(data)
        meta = {"status": "ok", "orient": 1, "crop": [0, 0, dims[0], dims[1]], "tw": dims[0], "th": dims[1]}
        self.cache.put(key, meta, data)
        return {"status": "ok", "path": out, "orient": 1, "crop": meta["crop"], "tw": dims[0], "th": dims[1],
                "cached": False}

    def op_preview(self, msg, rid):
        """Large preview for Space. Always a private cached copy, never the card file: JPG and the
        other plain formats are copied from the open file after their header passes the limits; CR2
        gets its embedded full-size JPEG extracted. Anything else: a clear `none`."""
        v = self._mounted(msg)
        q = msg.get("q", "")
        fd = fsview.open_beneath(v["mountpoint"], q)
        token = self.registry.new(v["id"], msg.get("group") or f"preview:{rid}")
        try:
            st = os.fstat(fd)
            if not statmod.S_ISREG(st.st_mode):
                return {"status": "none", "reason": "not-a-file", "name": display(fsview.name_of(q)),
                        "size": st.st_size, "mtime": int(st.st_mtime)}
            name = fsview.name_of(q)
            ext = os.path.splitext(name)[1].lower().lstrip(".")
            info = {"name": display(name), "size": st.st_size, "mtime": int(st.st_mtime)}
            key = make_key(v["uuid"] or str(v["size"]), q, st.st_size, st.st_mtime_ns) + "p"
            if ext == "cr2":
                try:
                    r = exifthumb.read_preview(fd, st.st_size, token)
                    imgsafe.check(r["data"], formats=("jpeg",))
                except exifthumb.NoPreview as e:
                    return {**info, "status": "none", "reason": e.reason}
                except imgsafe.Refused as e:
                    return {**info, "status": "none", "reason": e.reason}
                p = self.cache.put_file(key, {}, r["data"], ".jpg")
                if p is None:
                    return {**info, "status": "none", "reason": "unreadable"}
                return {**info, "status": "ok", "path": p, "orient": r["orient"], "w": r["w"], "h": r["h"]}
            if ext in fsview.NO_DECODER_IMAGE_EXT:
                return {**info, "status": "none", "reason": "no-decoder"}
            if ext in fsview.IMAGE_EXT:
                try:
                    data = imgsafe.read_capped(fd, st.st_size, imgsafe.MAX_BYTES, token)
                    fmt = imgsafe.check(data)
                except imgsafe.Refused as e:
                    return {**info, "status": "none", "reason": e.reason}
                o = 1
                if fmt == "jpeg":
                    try:
                        o = exifthumb.read_orientation(fd, st.st_size, token)
                    except exifthumb.NoPreview:
                        pass
                p = self.cache.put_file(key, {}, data, "." + imgsafe.EXT[fmt])
                if p is None:
                    return {**info, "status": "none", "reason": "unreadable"}
                return {**info, "status": "original", "path": p, "orient": o}
            return {**info, "status": "none", "reason": "no-preview"}
        finally:
            os.close(fd)
            self.registry.done(token)

    def op_shutdown(self, msg, rid):
        self.stopping.set()
        return {}


# ---------------------------------------------------------------- change watching

WATCH_SOURCES = [
    ["gdbus", "monitor", "--system", "--dest", "org.freedesktop.UDisks2"],
    ["udevadm", "monitor", "--udev", "--subsystem-match=block"],
]


def _die_with_parent():                 # SIGKILL of the helper must not leave a monitor behind
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, 15)      # PR_SET_PDEATHSIG, SIGTERM
    except Exception:
        pass


class Watcher(threading.Thread):
    """Calls `refresh` (debounced) whenever udisks changes. The monitor's output is only a nudge;
    the truth always comes from a fresh snapshot. Falls back from gdbus to udevadm to polling."""

    def __init__(self, refresh, debounce=0.3, poll=3.0, sources=None):
        super().__init__(daemon=True)
        self.refresh, self.debounce, self.poll = refresh, debounce, poll
        self.sources = WATCH_SOURCES if sources is None else sources
        self.nudge = threading.Event()
        self.stop = threading.Event()
        self.source = None            # which source is live, for diagnostics

    def run(self):
        threading.Thread(target=self._refresher, daemon=True).start()
        idx = 0
        while not self.stop.is_set():
            if idx >= len(self.sources):
                self.source = "poll"
                self.nudge.set()
                self.stop.wait(self.poll)
                continue
            started = time.monotonic()
            self.source = self.sources[idx][0]
            try:
                p = subprocess.Popen(self.sources[idx], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     stdin=subprocess.DEVNULL, text=True, errors="replace",
                                     preexec_fn=_die_with_parent)
            except OSError:
                idx += 1
                continue
            self.proc = p
            for _ in p.stdout:
                self.nudge.set()
            p.wait()
            if time.monotonic() - started < 3:          # dies right away: try the next source
                idx += 1

    def _refresher(self):
        while not self.stop.is_set():
            self.nudge.wait()
            time.sleep(self.debounce)
            self.nudge.clear()
            try:
                self.refresh()
            except Exception as e:
                log("refresh.fail", err=type(e).__name__)

    def close(self):
        self.stop.set()
        self.nudge.set()
        p = getattr(self, "proc", None)
        if p and p.poll() is None:
            p.terminate()
