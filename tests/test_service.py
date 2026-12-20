import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import support  # noqa: F401
import fixtures as fx
from service import Service
from thumbcache import Cache

HELPER = os.path.join(support.HERE, "..", "helper", "drive-browser")


class FakeUdisks:
    """Stands in for udisks: a world of volumes whose mount state changes as the service asks."""

    def __init__(self, root, camera=False, media_ro=False, fstype="vfat", unmount_error=None):
        self.root, self.camera, self.unmount_error = root, camera, unmount_error
        self.calls, self.busy_times, self.last_stderr = [], 0, ""
        self.vol = {"id": "uuid:AAAA-1111", "device": "/dev/sdb1", "name": "CARD", "label": "CARD",
                    "uuid": "AAAA-1111", "fstype": fstype, "size": 1 << 30, "bus": "usb",
                    "state": "available", "mountpoint": None, "readonly": False,
                    "media_readonly": media_ro, "can_power_off": True,
                    "_drive": "/d", "_drive_dev": "/dev/sdb", "_siblings_mounted": 0}
        self.present = True
        if camera:
            os.makedirs(os.path.join(root, "DCIM", "100CANON"))

    def snapshot(self):
        return [copy.deepcopy(self.vol)] if self.present else []

    def mount(self, device, readonly):
        self.calls.append(("mount", readonly))
        self.vol.update(state="mounted", mountpoint=self.root, readonly=readonly)
        return True, "ok", "", self.root

    def unmount(self, device):
        self.calls.append(("unmount",))
        if self.busy_times:
            self.busy_times -= 1
            self.last_stderr = "Error unmounting /dev/sdb1: target is busy"
            return False, "busy", "busy"
        if self.unmount_error:
            return False, self.unmount_error, "busy"
        self.vol.update(state="available", mountpoint=None)
        return True, "ok", ""

    def power_off(self, device):
        self.calls.append(("power_off",))
        self.present = False
        return True, "ok", ""


class Harness:
    def __init__(self, holders=None, **kw):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "mnt")
        os.makedirs(self.root)
        self.out, self.lock = [], threading.Condition()
        self.ud = FakeUdisks(self.root, **kw)
        self.svc = Service(self._emit, udisks=self.ud, cache=Cache(os.path.join(self.tmp.name, "c")),
                           holders=holders or (lambda mp: [{"pid": 42, "name": "vlc"}]), automount=False)
        self.n = 0

    def _emit(self, line):
        with self.lock:
            self.out.append(json.loads(line))
            self.lock.notify_all()

    def call(self, op, **kw):
        self.n += 1
        rid = self.n
        self.svc.handle({"id": rid, "op": op, **kw})
        return self.wait(lambda m: m.get("id") == rid)

    def wait(self, pred, timeout=5):
        end = time.time() + timeout
        with self.lock:
            while True:
                for m in self.out:
                    if pred(m):
                        return m
                left = end - time.time()
                if left <= 0:
                    raise AssertionError("timed out; saw %r" % self.out[-5:])
                self.lock.wait(left)

    def events(self, name):
        with self.lock:
            return [m for m in self.out if m.get("event") == name]

    def close(self):
        self.svc.pool.close()
        self.tmp.cleanup()


class ServiceTests(unittest.TestCase):
    def tearDown(self):
        self.h.close()

    def test_camera_card_mounts_read_only_and_stays_so(self):
        self.h = h = Harness(camera=True)
        h.call("hello")
        r = h.call("mount", vol="uuid:AAAA-1111")
        self.assertTrue(r["ok"])
        self.assertEqual(h.ud.calls, [("mount", True)])
        self.assertTrue(r["volume"]["readonly"] and r["volume"]["camera"])
        o = h.call("open", vol="uuid:AAAA-1111")
        self.assertEqual((o["q"], o["single"]), ("DCIM/100CANON", True))

    def test_plain_drive_ends_up_read_write(self):
        self.h = h = Harness()
        h.call("hello")
        r = h.call("mount", vol="uuid:AAAA-1111")
        self.assertEqual(h.ud.calls, [("mount", True), ("unmount",), ("mount", False)])
        self.assertFalse(r["volume"]["readonly"])
        self.assertFalse(r["volume"]["camera"])

    def test_write_protected_card_stays_read_only(self):
        self.h = h = Harness(media_ro=True)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        self.assertEqual(h.ud.calls, [("mount", True)])

    def test_unsupported_filesystem_is_reported(self):
        self.h = h = Harness()
        h.ud.vol["state"] = "unsupported"
        h.call("hello")
        r = h.call("mount", vol="uuid:AAAA-1111")
        self.assertEqual((r["ok"], r["error"]["code"]), (False, "unsupported"))
        self.assertEqual(h.ud.calls, [])

    def test_list_streams_sorted_batches_and_thumbs_flow(self):
        self.h = h = Harness(camera=True)
        d = os.path.join(h.root, "DCIM", "100CANON")
        for i, (name, mt) in enumerate([("IMG_1.CR2", 100), ("IMG_2.JPG", 300), ("IMG_3.TXT", 200)]):
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(fx.make_cr2() if name.endswith("CR2") else fx.make_jpg() if name.endswith("JPG") else b"hi")
            os.utime(p, (mt, mt))
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        r = h.call("list", vol="uuid:AAAA-1111", q="DCIM/100CANON")
        self.assertEqual(r["total"], 3)
        batch = h.events("list.batch")[0]
        self.assertEqual([i["name"] for i in batch["items"]], ["IMG_2.JPG", "IMG_3.TXT", "IMG_1.CR2"])
        h.call("thumbs", vol="uuid:AAAA-1111", group="g", items=[i["q"] for i in batch["items"]])
        got = {}
        for _ in range(3):
            pass
        end = time.time() + 5
        while len(got) < 3 and time.time() < end:
            for m in h.events("thumb"):
                got[m["q"]] = m
            time.sleep(0.02)
        by = {os.path.basename(k): v for k, v in got.items()}
        self.assertEqual(by["IMG_1.CR2"]["status"], "ok")
        self.assertEqual(by["IMG_2.JPG"]["status"], "ok")
        self.assertEqual((by["IMG_3.TXT"]["status"], by["IMG_3.TXT"]["reason"]), ("none", "not-media"))
        self.assertFalse(by["IMG_1.CR2"]["cached"])
        # second pass is served from the cache
        before = len(h.events("thumb"))
        h.call("thumbs", vol="uuid:AAAA-1111", group="g2", items=[batch["items"][0]["q"]])
        h.wait(lambda m: m.get("event") == "thumb" and m.get("group") == "g2")
        self.assertTrue([m for m in h.events("thumb") if m["group"] == "g2"][0]["cached"])
        self.assertGreater(len(h.events("thumb")), before)

    def test_plain_jpeg_without_preview_asks_ui_to_decode(self):
        self.h = h = Harness()
        with open(os.path.join(h.root, "phone.jpg"), "wb") as f:
            f.write(fx.mini_jpeg(100, 100))
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        v = h.svc.vols["uuid:AAAA-1111"]
        self.assertEqual(h.svc.thumb(v, "phone.jpg")["status"], "decode")

    def test_preview_jpg_cr2_and_none(self):
        self.h = h = Harness()
        big = fx.mini_jpeg(5184, 3456, pad=3000)
        files = {"a.jpg": fx.make_jpg(orient=6), "b.cr2": fx.make_cr2(orient=8, strip=big),
                 "c.cr2": fx.make_cr2(), "d.txt": b"hi", "e.heic": b"x" * 64}
        for n, data in files.items():
            with open(os.path.join(h.root, n), "wb") as f:
                f.write(data)
        os.mkdir(os.path.join(h.root, "dir"))
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        pv = lambda q: h.call("preview", vol="uuid:AAAA-1111", q=q)
        r = pv("a.jpg")                                         # JPG: a checked copy in the private cache
        self.assertEqual((r["status"], r["orient"]), ("original", 6))
        self.assertTrue(r["path"].startswith(h.svc.cache.root + os.sep))
        with open(r["path"], "rb") as f:
            self.assertEqual(f.read(), files["a.jpg"])
        r = pv("b.cr2")                                         # CR2: the embedded full-size JPEG from IFD0
        self.assertEqual((r["status"], r["orient"], r["w"], r["h"]), ("ok", 8, 5184, 3456))
        with open(r["path"], "rb") as f:
            self.assertEqual(f.read(), big)
        self.assertEqual(pv("d.txt")["status"], "none")          # nothing to show: a glyph and the name
        self.assertEqual(pv("e.heic")["reason"], "no-decoder")
        self.assertEqual(pv("dir")["reason"], "not-a-file")
        self.assertEqual(pv("d.txt")["name"], "d.txt")
        for q in ("../x", "/etc/passwd"):
            self.assertEqual(pv(q)["error"]["code"], "bad_path")

    def test_preview_of_a_pulled_drive_is_gone(self):
        self.h = h = Harness()
        with open(os.path.join(h.root, "a.jpg"), "wb") as f:
            f.write(fx.make_jpg())
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.present = False
        h.svc.refresh()
        self.assertEqual(h.call("preview", vol="uuid:AAAA-1111", q="a.jpg")["error"]["code"], "gone")

    def test_hostile_q_is_refused(self):
        self.h = h = Harness()
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        for q in ("../../etc", "/etc/passwd", "a/../../b"):
            r = h.call("list", vol="uuid:AAAA-1111", q=q)
            self.assertEqual((r["ok"], r["error"]["code"]), (False, "bad_path"), q)

    def test_eject_busy_names_the_holder_and_keeps_volume(self):
        self.h = h = Harness(camera=True, unmount_error="busy")
        h.ud.unmount_error = None
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.unmount_error = "busy"
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertEqual((r["ok"], r["error"]["code"]), (False, "busy"))
        self.assertEqual(r["error"]["holders"], [{"pid": 42, "name": "vlc"}])
        self.assertNotIn(("power_off",), h.ud.calls)

    def test_eject_success_powers_off_and_second_eject_is_harmless(self):
        self.h = h = Harness(camera=True)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertTrue(r["ok"] and r["unmounted"] and r["powered_off"] and r["safe_to_remove"])
        r2 = h.call("eject", vol="uuid:AAAA-1111")
        self.assertTrue(r2["ok"] or r2["error"]["code"] == "gone")      # never an error dialog, never a hang
        rm = h.events("volume.removed")
        self.assertTrue(rm and rm[-1]["ejected"] and not rm[-1]["unsafe"])

    def test_eject_leaves_a_card_reader_on_and_sees_the_card_again(self):
        self.h = h = Harness(camera=True)
        h.ud.vol["card_reader"] = True
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertTrue(r["ok"] and r["unmounted"] and r["safe_to_remove"])
        self.assertFalse(r["powered_off"])
        self.assertNotIn(("power_off",), h.ud.calls)
        rm = h.events("volume.removed")
        self.assertTrue(len(rm) == 1 and rm[0]["ejected"] and not rm[0]["unsafe"])
        self.assertEqual(h.call("hello")["volumes"], [])            # still in its slot, but done with
        h.ud.present = False                                        # taken out
        self.assertEqual(h.call("hello")["volumes"], [])
        h.ud.present = True                                         # and put back
        self.assertEqual([v["id"] for v in h.call("hello")["volumes"]], ["uuid:AAAA-1111"])
        self.assertTrue(h.call("mount", vol="uuid:AAAA-1111")["ok"])

    def test_another_card_shows_up_after_an_eject(self):
        self.h = h = Harness(camera=True)
        h.ud.vol["card_reader"] = True
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.call("eject", vol="uuid:AAAA-1111")
        h.ud.vol.update(id="uuid:BBBB-2222", uuid="BBBB-2222")      # swapped between two looks
        self.assertEqual([v["id"] for v in h.call("hello")["volumes"]], ["uuid:BBBB-2222"])

    def test_eject_is_not_safe_while_another_partition_is_mounted(self):
        self.h = h = Harness(camera=True)
        h.ud.vol.update(card_reader=True, _siblings_mounted=1)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertFalse(r["safe_to_remove"])
        self.assertEqual(len(h.call("hello")["volumes"]), 1)        # not hidden

    def _remount_at_look(self, h, n):
        """Something else mounts the card again just before the nth look after the unmount."""
        real_unmount, real_snapshot, looks = h.ud.unmount, h.ud.snapshot, []

        def unmount(device):
            r = real_unmount(device)
            looks.append(0)
            return r

        def snapshot():
            if looks:
                looks[0] += 1
                if looks[0] == n:
                    h.ud.vol.update(state="mounted", mountpoint=h.root)
            return real_snapshot()
        h.ud.unmount, h.ud.snapshot = unmount, snapshot

    def test_eject_is_not_safe_when_the_volume_is_mounted_again(self):
        for reader in (True, False):
            for look in ((1, 2) if reader else (1,)):
                with self.subTest(card_reader=reader, look=look):
                    self.h = h = Harness(camera=True)
                    h.ud.vol["card_reader"] = reader
                    h.call("hello")
                    h.call("mount", vol="uuid:AAAA-1111")
                    self._remount_at_look(h, look)
                    r = h.call("eject", vol="uuid:AAAA-1111")
                    self.assertFalse(r["safe_to_remove"] or r["powered_off"] or r["unmounted"])
                    self.assertNotIn(("power_off",), h.ud.calls)
                    vols = h.call("hello")["volumes"]
                    self.assertEqual([v["state"] for v in vols], ["mounted"])       # not hidden
                    h.close()

    def test_a_hidden_card_comes_back_when_it_is_mounted_elsewhere(self):
        self.h = h = Harness(camera=True)
        h.ud.vol["card_reader"] = True
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        self.assertTrue(h.call("eject", vol="uuid:AAAA-1111")["safe_to_remove"])
        h.ud.vol.update(state="mounted", mountpoint=h.root)
        self.assertEqual([v["state"] for v in h.call("hello")["volumes"]], ["mounted"])

    def test_eject_busy_then_try_again_succeeds(self):
        self.h = h = Harness(camera=True)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.unmount_error = "busy"
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertEqual(r["error"]["code"], "busy")
        self.assertEqual(h.events("volume.removed"), [])            # still there, nothing was claimed
        h.ud.unmount_error = None                                   # the holder let go
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertTrue(r["ok"] and r["safe_to_remove"])
        self.assertEqual(h.ud.calls.count(("power_off",)), 1)       # only the successful try powers off

    def test_eject_busy_without_a_holder_retries_and_logs_stderr(self):
        import service
        from log import log_path
        self.h = h = Harness(camera=True, holders=lambda mp: [])
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.busy_times = 2                                         # kernel still letting go, then fine
        old, service.BUSY_RETRY_DELAY = service.BUSY_RETRY_DELAY, 0.01
        try:
            r = h.call("eject", vol="uuid:AAAA-1111")
        finally:
            service.BUSY_RETRY_DELAY = old
        self.assertTrue(r["ok"] and r["safe_to_remove"])
        self.assertEqual(h.ud.calls.count(("unmount",)), 3)
        with open(log_path()) as f:
            self.assertIn("stderr='Error unmounting /dev/sdb1: target is busy'", f.read())

    def test_eject_busy_with_no_holder_gives_up_after_the_retries(self):
        import service
        self.h = h = Harness(camera=True, holders=lambda mp: [{"pid": os.getpid(), "name": "helper"}])
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.busy_times = 99
        old, service.BUSY_RETRY_DELAY = service.BUSY_RETRY_DELAY, 0.01
        try:
            r = h.call("eject", vol="uuid:AAAA-1111")
        finally:
            service.BUSY_RETRY_DELAY = old
        self.assertEqual((r["ok"], r["error"]["code"]), (False, "busy"))
        self.assertEqual(h.ud.calls.count(("unmount",)), 1 + service.BUSY_RETRIES)

    def test_eject_busy_with_an_outside_holder_does_not_retry(self):
        self.h = h = Harness(camera=True)                           # default holder: pid 42 "vlc"
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.busy_times = 99
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertEqual(r["error"]["holders"], [{"pid": 42, "name": "vlc"}])
        self.assertEqual(h.ud.calls.count(("unmount",)), 1)

    def test_eject_cancels_this_drives_jobs(self):
        self.h = h = Harness(camera=True)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        tok = h.svc.registry.new("uuid:AAAA-1111", "thumbs")
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertTrue(r["ok"])
        self.assertTrue(tok.cancelled)

    def test_eject_after_the_drive_is_pulled_reports_gone(self):
        self.h = h = Harness(camera=True)
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        h.ud.present = False
        h.svc.refresh()
        r = h.call("eject", vol="uuid:AAAA-1111")
        self.assertEqual((r["ok"], r["error"]["code"]), (False, "gone"))
        self.assertNotIn(("unmount",), h.ud.calls)                  # nothing was asked of udisks
        self.assertNotIn(("power_off",), h.ud.calls)

    def test_pulled_drive_cancels_jobs_and_flags_unsafe_rw(self):
        self.h = h = Harness()
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")                   # read-write plain drive
        tok = h.svc.registry.new("uuid:AAAA-1111", "thumbs")
        stuck, started = threading.Event(), threading.Event()
        h.svc.pool.submit(0, "uuid:AAAA-1111", tok, lambda: (started.set(), stuck.wait(5)))
        self.assertTrue(started.wait(2))
        h.ud.present = False                                    # yank it
        h.call("refresh") if hasattr(h.svc, "op_refresh") else h.svc.refresh()
        ev = h.wait(lambda m: m.get("event") == "volume.removed")
        self.assertTrue(ev["unsafe"] and not ev["ejected"])
        self.assertTrue(tok.cancelled)
        self.assertEqual(h.svc.pool.busy("uuid:AAAA-1111"), 0)
        r = h.call("list", vol="uuid:AAAA-1111", q="")          # nothing hangs; a clear error
        self.assertEqual(r["error"]["code"], "gone")
        stuck.set()

    def test_unknown_op_and_garbage(self):
        self.h = h = Harness()
        for bad in ({"id": 1, "op": "rm -rf"}, {"id": 2, "op": "__init__"}, {"id": 3}, "str"):
            h.svc.handle(bad)
        self.assertEqual(len(h.out), 4)
        self.assertTrue(all(not m["ok"] for m in h.out))


class SafeReads(unittest.TestCase):
    """Card files are untrusted: reads go through one beneath-the-root fd, and the shell is only
    ever handed a size- and pixel-checked private copy."""

    def setUp(self):
        self.h = h = Harness()
        self.root, self.cache = h.root, h.svc.cache.root
        h.call("hello")
        h.call("mount", vol="uuid:AAAA-1111")
        self.v = h.svc.vols["uuid:AAAA-1111"]

    def tearDown(self):
        self.h.close()

    def put(self, name, data):
        p = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def pv(self, q):
        return self.h.call("preview", vol="uuid:AAAA-1111", q=q)

    def in_cache(self, r):
        self.assertTrue(r["path"].startswith(self.cache + os.sep), r)

    def test_thumb_decode_is_a_private_copy_and_normal_images_work(self):
        for name, data in {"a.png": fx.png(800, 600), "b.gif": fx.gif(64, 64), "c.bmp": fx.bmp(64, 64),
                           "d.webp": fx.webp(64, 64), "e.jpg": fx.mini_jpeg(4000, 3000)}.items():
            self.put(name, data)
            r = self.h.svc.thumb(self.v, name)
            self.assertEqual(r["status"], "decode", name)
            self.in_cache(r)
            with open(r["path"], "rb") as f:
                self.assertEqual(f.read(), data)
            self.assertTrue(self.h.svc.thumb(self.v, name)["cached"])      # and again from the cache
        r = self.h.svc.thumb(self.v, "a.png")
        self.assertTrue(r["path"].endswith(".png"))

    def test_pixel_bombs_get_a_glyph_in_every_format_for_thumb_and_preview(self):
        bombs = {"a.png": fx.png(60000, 60000), "b.gif": fx.gif(60000, 60000), "c.bmp": fx.bmp(60000, 60000),
                 "d.webp": fx.webp(60000, 60000), "e.jpg": fx.mini_jpeg(60000, 60000),
                 "f.jpeg": fx.mini_jpeg(30000, 30000), "g.png": fx.png(20000, 20000)}      # last two: 900 MP / 400 MP
        for name, data in bombs.items():
            self.put(name, data)
            r = self.h.svc.thumb(self.v, name)
            self.assertEqual((r["status"], r.get("reason")), ("none", "too-large"), name)
            r = self.pv(name)
            self.assertEqual((r["status"], r.get("reason")), ("none", "too-large"), name)
        self.assertEqual(self.h.svc.thumb(self.v, "a.png")["reason"], "too-large")      # the refusal is cached

    def test_tiff_original_is_not_decoded_but_the_embedded_thumb_still_is(self):
        self.put("a.tif", b"II*\0" + b"\0" * 100)
        self.assertEqual(self.h.svc.thumb(self.v, "a.tif")["status"], "none")
        self.assertEqual(self.pv("a.tif")["reason"], "no-decoder")
        self.put("b.tif", fx.tiff_body())
        self.assertEqual(self.h.svc.thumb(self.v, "b.tif")["status"], "ok")

    def test_header_must_match_content_not_the_extension(self):
        self.put("bomb.jpg", fx.png(60000, 60000))                # PNG bomb dressed as a JPEG
        self.put("bomb.png", fx.mini_jpeg(60000, 60000))          # and the other way round
        self.put("fine.png", fx.mini_jpeg(100, 100))              # honest mismatch: sniffed, copied as .jpg
        for n in ("bomb.jpg", "bomb.png"):
            self.assertEqual(self.h.svc.thumb(self.v, n)["status"], "none", n)
            self.assertEqual(self.pv(n)["status"], "none", n)
        r = self.h.svc.thumb(self.v, "fine.png")
        self.assertEqual(r["status"], "decode")
        self.assertTrue(r["path"].endswith(".jpg"))
        self.put("text.jpg", b"not an image at all")
        self.assertEqual(self.h.svc.thumb(self.v, "text.jpg")["status"], "none")

    def test_two_sof_jpeg_and_bomb_embedded_in_an_exif_thumbnail_are_refused(self):
        self.put("two.jpg", fx.two_sof_jpeg((10, 10), (60000, 60000)))
        self.assertEqual(self.h.svc.thumb(self.v, "two.jpg")["status"], "none")
        self.assertEqual(self.pv("two.jpg")["status"], "none")
        self.put("th.jpg", fx.make_jpg(thumb=fx.mini_jpeg(30000, 30000)))     # tiny file, huge EXIF thumbnail
        self.assertEqual(self.h.svc.thumb(self.v, "th.jpg")["status"], "none")
        self.put("big.cr2", fx.make_cr2(strip=fx.mini_jpeg(60000, 60000, pad=100)))
        self.assertEqual(self.pv("big.cr2")["status"], "none")

    def test_oversized_jpeg_preview_by_bytes_is_refused_and_thumb_gets_the_tighter_cap(self):
        import imgsafe
        self.put("big.jpg", fx.mini_jpeg(4000, 3000, pad=imgsafe.MAX_BYTES))
        self.assertEqual((self.pv("big.jpg")["status"], self.pv("big.jpg")["reason"]), ("none", "too-large"))
        self.put("mid.png", fx.png(100, 100) + b"\0" * imgsafe.THUMB_MAX_BYTES)      # fine to preview, too big to grid-decode
        self.assertEqual(self.h.svc.thumb(self.v, "mid.png")["reason"], "too-large")
        self.assertEqual(self.pv("mid.png")["status"], "original")

    def test_symlinks_anywhere_are_bad_path_not_followed(self):
        self.put("real/a.png", fx.png(10, 10))
        os.symlink("real", os.path.join(self.root, "lnk"))
        os.symlink("real/a.png", os.path.join(self.root, "leaf.png"))
        import fsview
        for q in ("lnk/a.png", "leaf.png"):
            with self.assertRaises(fsview.BadPath):
                self.h.svc.thumb(self.v, q)
            self.assertEqual(self.pv(q)["error"]["code"], "bad_path")
        self.h.svc._thumb_job(self.v, "lnk/a.png", "g", self.h.svc.registry.new("x", "g"))
        m = self.h.wait(lambda m: m.get("event") == "thumb")
        self.assertEqual((m["status"], m["reason"]), ("none", "bad-path"))

    def swap_after_open(self, monkey_target):
        """Swap sub/ for a link to outside/ the moment the helper first asks for a cache key, which
        is after the old code had checked the path and before it reopened it by name."""
        import service
        outside = os.path.join(os.path.dirname(self.root), "outside")
        os.makedirs(outside)
        sub = os.path.join(self.root, "sub")
        done = []
        real = service.make_key

        def key(*a):
            if not done:
                done.append(1)
                os.rename(sub, sub + ".old")
                os.symlink(outside, sub)
            return real(*a)
        monkey_target(key)
        return outside

    def test_intermediate_dir_swapped_for_a_symlink_mid_request_does_not_redirect(self):
        import service
        inside = fx.make_jpg(thumb=fx.mini_jpeg(160, 120, pad=11))
        self.put("sub/a.jpg", inside)
        outside = self.swap_after_open(lambda k: setattr(service, "make_key", k))
        with open(os.path.join(outside, "a.jpg"), "wb") as f:
            f.write(fx.make_jpg(thumb=fx.mini_jpeg(160, 120, pad=99)))
        try:
            r = self.h.svc.thumb(self.v, "sub/a.jpg")
        finally:
            import thumbcache
            service.make_key = thumbcache.make_key
        self.assertEqual(r["status"], "ok")
        with open(r["path"], "rb") as f:
            self.assertEqual(len(f.read()), len(fx.mini_jpeg(160, 120, pad=11)))     # the inside file's thumbnail

    def test_preview_swap_mid_request_still_reads_the_inside_file(self):
        import service
        big = fx.mini_jpeg(5184, 3456, pad=3000)
        self.put("sub/a.cr2", fx.make_cr2(strip=big))
        outside = self.swap_after_open(lambda k: setattr(service, "make_key", k))
        with open(os.path.join(outside, "a.cr2"), "wb") as f:
            f.write(fx.make_cr2(strip=fx.mini_jpeg(100, 100, pad=5)))
        try:
            r = self.pv("sub/a.cr2")
        finally:
            import thumbcache
            service.make_key = thumbcache.make_key
        self.assertEqual((r["status"], r["w"]), ("ok", 5184))

    def test_stale_decode_entry_from_the_old_version_cannot_bypass_the_checks(self):
        import hashlib, json
        self.put("bomb.png", fx.png(60000, 60000))
        st = os.stat(os.path.join(self.root, "bomb.png"))
        h = hashlib.sha1()                                          # the key the previous version used
        for part in (self.v["uuid"], "bomb.png", str(st.st_size), str(st.st_mtime_ns)):
            h.update(part.encode() + b"\0")
        with open(os.path.join(self.cache, h.hexdigest() + ".json"), "w") as f:
            json.dump({"status": "decode"}, f)
        r = self.h.svc.thumb(self.v, "bomb.png")
        self.assertEqual((r["status"], r["reason"]), ("none", "too-large"))
        # a missing copy behind a decode entry is a miss, not a dangling path
        self.put("ok.png", fx.png(10, 10))
        r = self.h.svc.thumb(self.v, "ok.png")
        os.unlink(r["path"])
        self.assertEqual(self.h.svc.thumb(self.v, "ok.png")["cached"], False)

    @unittest.skipUnless(shutil.which("ffmpegthumbnailer") and shutil.which("ffmpeg"), "needs ffmpeg")
    def test_video_thumbnail_works_from_the_open_fd(self):
        p = os.path.join(self.root, "sub")
        os.makedirs(p)
        for name, extra in (("clip.mp4", []), ("clip.avi", [])):
            subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=1",
                            *extra, os.path.join(p, name)], check=True)
        for name in ("clip.mp4", "clip.avi"):
            r = self.h.svc.thumb(self.v, "sub/" + name)
            self.assertEqual((r["status"], r["tw"] <= 256), ("ok", True), (name, r))
        # a name with a wrong extension still plays: the child gets /proc/self/fd/N, probed by content
        os.rename(os.path.join(p, "clip.mp4"), os.path.join(p, "noext.mov"))
        self.assertEqual(self.h.svc.thumb(self.v, "sub/noext.mov")["status"], "ok")


class Process(unittest.TestCase):
    def test_helper_speaks_json_lines_and_exits_on_eof(self):
        env = {"PATH": os.environ["PATH"], "HOME": tempfile.mkdtemp(), "XDG_CACHE_HOME": "", "XDG_STATE_HOME": ""}
        p = subprocess.Popen([sys.executable, "-I", HELPER, "--no-automount"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, env=env)
        try:
            p.stdin.write('{"id":1,"op":"hello"}\n')
            p.stdin.flush()
            hello = None
            for line in p.stdout:                       # events may come first; hello is the reply
                m = json.loads(line)
                if m.get("id") == 1:
                    hello = m
                    break
            p.stdin.close()
            p.wait(timeout=10)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
            shutil.rmtree(env["HOME"], ignore_errors=True)
        self.assertTrue(hello["ok"])
        self.assertEqual(hello["version"], 1)
        self.assertIsInstance(hello["volumes"], list)
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
