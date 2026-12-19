import os
import tempfile
import threading
import time
import unittest

import support  # noqa: F401
from jobs import Cancelled, Pool, Registry, Token
from thumbcache import Cache, make_key

JPEG = b"\xff\xd8" + b"\0" * 1000


class Jobs(unittest.TestCase):
    def test_registry_cancels_by_volume_and_group(self):
        r = Registry()
        a, b, c = r.new("v1", "g1"), r.new("v1", "g2"), r.new("v2", "g1")
        self.assertEqual(r.cancel(group="g1"), 2)
        self.assertTrue(a.cancelled and c.cancelled and not b.cancelled)
        self.assertEqual(r.cancel(vol="v1"), 1)
        self.assertTrue(b.cancelled)
        with self.assertRaises(Cancelled):
            b.check()

    def test_cancelled_jobs_are_skipped_and_priority_order(self):
        p = Pool(1)
        gate, ran = threading.Event(), []
        p.submit(0, "v", None, gate.wait)
        t = Token("v")
        p.submit(2, "v", t, lambda: ran.append("cancelled"))
        p.submit(2, "v", None, lambda: ran.append("rest"))
        p.submit(1, "v", None, lambda: ran.append("near"))
        t.cancel()
        gate.set()
        end = time.time() + 2
        while len(ran) < 2 and time.time() < end:
            time.sleep(0.01)
        p.close()
        self.assertEqual(ran, ["near", "rest"])

    def test_abandon_replaces_a_worker_stuck_on_a_pulled_drive(self):
        p = Pool(1)
        stuck = threading.Event()
        started = threading.Event()
        p.submit(0, "gone", None, lambda: (started.set(), stuck.wait(5)))
        self.assertTrue(started.wait(2))
        p.submit(0, "gone", None, lambda: None)              # queued behind it: dropped
        self.assertEqual(p.abandon("gone"), 1)
        self.assertEqual(p.busy("gone"), 0)
        done = threading.Event()
        p.submit(0, "other", None, done.set)                 # a fresh worker serves other drives
        self.assertTrue(done.wait(2))
        stuck.set()
        p.close()


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.d.cleanup()

    def test_roundtrip_and_failure_memory(self):
        c = Cache(self.d.name, cap=10 ** 7)
        k = make_key("fs", "DCIM/IMG_1.JPG", 10, 5)
        self.assertIsNone(c.get(k))
        c.put(k, {"status": "ok", "orient": 6}, JPEG)
        m = c.get(k)
        self.assertEqual(m["orient"], 6)
        self.assertTrue(os.path.exists(m["file"]))
        k2 = make_key("fs", "x.CR2", 10, 5)
        c.put(k2, {"status": "none", "reason": "corrupt"})
        self.assertEqual(c.get(k2)["reason"], "corrupt")

    def test_key_changes_with_file_identity(self):
        a = make_key("fs", "a", 1, 1)
        for other in (make_key("fs2", "a", 1, 1), make_key("fs", "b", 1, 1), make_key("fs", "a", 2, 1),
                      make_key("fs", "a", 1, 2)):
            self.assertNotEqual(a, other)

    def test_corrupt_jpeg_is_a_miss(self):
        c = Cache(self.d.name)
        k = make_key("fs", "a", 1, 1)
        c.put(k, {"status": "ok", "orient": 1}, JPEG)
        with open(os.path.join(self.d.name, k + ".jpg"), "wb") as f:
            f.write(b"junk")
        self.assertIsNone(c.get(k))

    def test_size_cap_evicts_oldest(self):
        c = Cache(self.d.name, cap=20_000)
        keys = []
        for i in range(30):
            k = make_key("fs", str(i), 1, 1)
            c.put(k, {"status": "ok", "orient": 1}, JPEG)
            os.utime(os.path.join(self.d.name, k + ".jpg"), (1000 + i, 1000 + i))
            keys.append(k)
        c.prune()
        total = sum(os.path.getsize(os.path.join(self.d.name, n)) for n in os.listdir(self.d.name))
        self.assertLessEqual(total, 20_000)
        self.assertIsNotNone(c.get(keys[-1]))        # newest survives
        self.assertIsNone(c.get(keys[0]))            # oldest evicted

    def test_cache_dir_is_private(self):
        Cache(os.path.join(self.d.name, "sub"))
        self.assertEqual(os.stat(os.path.join(self.d.name, "sub")).st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
