import os
import tempfile
import unittest

import support  # noqa: F401
import fsview as fv
from jobs import Cancelled, Token


def touch(path, mtime):
    with open(path, "wb") as f:
        f.write(b"x")
    os.utime(path, (mtime, mtime))


class Listing(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.r = self.d.name

    def tearDown(self):
        self.d.cleanup()

    def names(self, q=""):
        items, _ = fv.list_dir(self.r, q)
        return [i["name"] for i in items]

    def test_newest_first_ties_name_descending_folders_first(self):
        touch(f"{self.r}/IMG_0001.JPG", 1000)
        touch(f"{self.r}/IMG_0002.JPG", 3000)
        touch(f"{self.r}/IMG_0003.JPG", 2000)
        touch(f"{self.r}/IMG_0010.JPG", 2000)      # same mtime as 0003: higher name first
        touch(f"{self.r}/IMG_0004.JPG", 2000)
        os.mkdir(f"{self.r}/100CANON")
        os.utime(f"{self.r}/100CANON", (1, 1))
        self.assertEqual(self.names(), ["100CANON", "IMG_0002.JPG", "IMG_0010.JPG", "IMG_0004.JPG",
                                        "IMG_0003.JPG", "IMG_0001.JPG"])

    def test_clockless_camera_identical_mtimes(self):
        for n in ("a", "b", "c"):
            touch(f"{self.r}/{n}", 315532800)
        self.assertEqual(self.names(), ["c", "b", "a"])

    def test_hidden_and_symlinks_skipped(self):
        touch(f"{self.r}/.hidden", 1)
        os.mkdir(f"{self.r}/System Volume Information")
        touch(f"{self.r}/real.jpg", 1)
        os.symlink("/etc", f"{self.r}/escape")
        os.symlink(f"{self.r}/real.jpg", f"{self.r}/link.jpg")
        self.assertEqual(self.names(), ["real.jpg"])

    def test_hostile_names_roundtrip_and_display_clean(self):
        bad = [b"-rf", b"a b#c%d", b"line\nbreak.jpg", b"<img src=x onerror=1>.JPG", b"$(touch x).jpg",
               b"bidi\xe2\x80\xaeggpj.jpg", b"bad\xff\xfebytes.jpg"]
        for n in bad:
            with open(os.path.join(os.fsencode(self.r), n), "wb") as fh:
                fh.write(b"x")
        items, _ = fv.list_dir(self.r, "")
        self.assertEqual(len(items), len(bad))
        for it in items:
            self.assertNotIn("\n", it["name"])
            self.assertNotIn("‮", it["name"])
            self.assertTrue(it["uri"].startswith("file://") and " " not in it["uri"] and "\n" not in it["uri"])
            p = fv.resolve(self.r, it["q"])             # q gets back to the exact file
            self.assertTrue(os.path.isfile(p))
        self.assertIn("<img src=x onerror=1>.JPG", [i["name"] for i in items])   # kept as inert text

    def test_path_escape_rejected(self):
        os.mkdir(f"{self.r}/sub")
        os.symlink("/etc", f"{self.r}/sub/out")
        for q in ("..", "sub/../..", "/etc", "a//b", "sub/out", "x%00y", "%2e%2e/etc"):
            with self.subTest(q), self.assertRaises(fv.BadPath):
                fv.resolve(self.r, q) if q != "sub/out" else fv.list_dir(self.r, q)

    def test_cancelled_listing(self):
        for i in range(5):
            touch(f"{self.r}/f{i}", 1)
        t = Token()
        t.cancel()
        with self.assertRaises(Cancelled):
            fv.list_dir(self.r, "", t)

    def test_open_target(self):
        self.assertEqual(fv.open_target(self.r), {"camera": False, "q": "", "single": False})
        os.makedirs(f"{self.r}/dcim/100CANON")
        self.assertEqual(fv.open_target(self.r), {"camera": True, "q": "dcim/100CANON", "single": True})
        os.makedirs(f"{self.r}/dcim/101CANON")
        self.assertEqual(fv.open_target(self.r), {"camera": True, "q": "dcim", "single": False})


if __name__ == "__main__":
    unittest.main()
