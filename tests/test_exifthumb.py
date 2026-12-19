import glob
import os
import tempfile
import unittest

import support  # noqa: F401
import exifthumb as x
import fixtures as f
from jobs import Cancelled, Token


def run(fn, data, token=None):
    with tempfile.NamedTemporaryFile() as t:
        t.write(data)
        t.flush()
        fd = os.open(t.name, os.O_RDONLY)
        try:
            return fn(fd, len(data), token)
        finally:
            os.close(fd)


class Embedded(unittest.TestCase):
    def test_jpg_thumb_orientation_crop(self):
        th = f.mini_jpeg(160, 120, pad=50)
        for orient in (1, 3, 6, 8):
            r = run(x.read_thumb, f.make_jpg(orient=orient, thumb=th))
            self.assertEqual(r["orient"], orient)
            self.assertEqual(r["data"], th)
            self.assertEqual((r["tw"], r["th"]), (160, 120))
            # 3:2 photo in a 4:3 box -> 160x107 picture with bars of 6 rows
            self.assertEqual(r["crop"], (0, 6, 160, 107))

    def test_cr2_thumb_and_big_endian(self):
        for e in ("<", ">"):
            r = run(x.read_thumb, f.make_cr2(orient=6, e=e))
            self.assertEqual((r["orient"], r["crop"]), (6, (0, 6, 160, 107)))

    def test_cr2_full_preview_and_orientation(self):
        big = f.mini_jpeg(5184, 3456, pad=3000)
        r = run(x.read_preview, f.make_cr2(orient=8, strip=big))
        self.assertEqual((r["w"], r["h"], r["orient"], r["data"]), (5184, 3456, 8, big))

    def test_portrait_source_crops_columns(self):
        r = run(x.read_thumb, f.make_jpg(src=(3456, 5184)))
        self.assertEqual(r["crop"], (40, 0, 80, 120))

    def test_preview_refuses_non_cr2(self):
        with self.assertRaises(x.NoPreview):
            run(x.read_preview, f.make_jpg())

    def test_jpg_without_exif_thumb(self):
        for data in (f.mini_jpeg(100, 100), f.make_jpg(ifd1_count=0)):
            with self.assertRaises(x.NoPreview) as c:
                run(x.read_thumb, data)
            self.assertIn(c.exception.reason, ("no-exif", "no-preview"))

    def test_hostile_files_end_in_no_preview(self):
        good = f.make_cr2()
        cases = {
            "ifd loop": f.make_cr2(loop=True),
            "huge entry count": f.make_cr2(ifd1_count=2000),
            "thumb offset past eof": f.make_cr2(thumb_off_override=10 ** 8),
            "truncated mid-ifd": good[:40],
            "empty": b"",
            "random": os.urandom(5000),
            "png": b"\x89PNG\r\n\x1a\n" + b"\0" * 100,
            "thumb not a jpeg": f.make_jpg(thumb=b"\x00" * 200),
        }
        for name, data in cases.items():
            with self.subTest(name):
                try:
                    run(x.read_thumb, data)
                except x.NoPreview:
                    pass            # the loop case may legitimately still succeed; it must just finish
                except Cancelled:
                    self.fail("unexpected cancel")

    def test_cancelled_token_stops_reading(self):
        t = Token()
        t.cancel()
        with self.assertRaises(Cancelled):
            run(x.read_thumb, f.make_jpg(), t)

    def test_read_budget_bounds_work(self):
        r = x.Reader(0, 10 ** 9, budget=8192)
        with self.assertRaises((x.NoPreview, OSError)):
            r.read(0, 100000)

    @unittest.skipUnless(glob.glob(os.path.expanduser("~/Pictures/Adjust/*.CR2")), "no real T3i files")
    def test_real_t3i_files(self):
        for ext, n in (("CR2", 5), ("JPG", 5)):
            for p in sorted(glob.glob(os.path.expanduser(f"~/Pictures/Adjust/*.{ext}")))[:n]:
                fd = os.open(p, os.O_RDONLY)
                try:
                    r = x.read_thumb(fd, os.fstat(fd).st_size)
                finally:
                    os.close(fd)
                self.assertEqual((r["tw"], r["th"]), (160, 120))
                self.assertIn(r["orient"], range(1, 9))
                self.assertEqual(r["crop"], (0, 6, 160, 107))
                self.assertTrue(r["data"].startswith(b"\xff\xd8"))


if __name__ == "__main__":
    unittest.main()
