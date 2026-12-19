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
        r = pv("a.jpg")                                         # JPG: the UI decodes the file itself
        self.assertEqual((r["status"], r["orient"], r["path"]), ("original", 6, os.path.join(h.root, "a.jpg")))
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
