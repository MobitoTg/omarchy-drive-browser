import unittest

import support  # noqa: F401
import fixtures as fx
import imgsafe as ims

BOMBS = {
    "jpeg": fx.mini_jpeg(60000, 60000), "jpeg-wide": fx.mini_jpeg(60000, 100),
    "png": fx.png(60000, 60000), "gif": fx.gif(60000, 60000), "gif-frame": fx.gif(10, 10, frame=(60000, 60000)),
    "bmp": fx.bmp(60000, 60000), "bmp-neg": fx.bmp(60000, -60000),
    "webp-x": fx.webp(60000, 60000), "webp-l": fx.webp(16000, 16000, "VP8L") + b"", "webp-lossy": fx.webp(16383, 16383, "VP8 "),
}
OK = {"jpeg": fx.mini_jpeg(6000, 4000), "png": fx.png(4000, 3000), "gif": fx.gif(800, 600), "bmp": fx.bmp(1024, 768),
      "webp": fx.webp(4000, 3000), "webp-l": fx.webp(800, 600, "VP8L"), "webp-lossy": fx.webp(800, 600, "VP8 ")}


class Limits(unittest.TestCase):
    def test_ordinary_images_pass_and_are_named_by_content(self):
        for name, data in OK.items():
            with self.subTest(name):
                self.assertEqual(ims.check(data), name.split("-")[0])

    def test_pixel_bombs_with_tiny_files_are_refused_in_every_format(self):
        for name, data in BOMBS.items():
            with self.subTest(name):
                self.assertLess(len(data), 200)
                with self.assertRaises(ims.Refused) as c:
                    ims.check(data)
                self.assertEqual(c.exception.reason, "too-large")

    def test_thumbnail_limit_is_tighter(self):
        for big in (fx.png(8000, 6000), fx.mini_jpeg(10000, 9000)):     # fine for a preview, not for a grid decode
            ims.check(big)
            with self.assertRaises(ims.Refused):
                ims.check(big, ims.THUMB_PIXELS, ims.THUMB_SIDE)

    def test_common_camera_and_phone_sizes_get_a_thumbnail(self):
        for data in (fx.mini_jpeg(6024, 4024), fx.mini_jpeg(8064, 6048), fx.mini_jpeg(8688, 5792), fx.png(6024, 4024)):
            ims.check(data, ims.THUMB_PIXELS, ims.THUMB_SIDE)

    def test_formats_decoded_whole_get_the_tighter_preview_limit(self):
        with self.assertRaises(ims.Refused):
            ims.check(fx.png(11648, 8736))

    def test_a_102mp_medium_format_frame_passes(self):
        self.assertEqual(ims.check(fx.mini_jpeg(11648, 8736)), "jpeg")

    def test_unmeasurable_is_refused(self):
        for data, why in ((b"\xff\xd8\xff\xd9", "unreadable"), (fx.mini_jpeg(0, 10), "unreadable"), (fx.png(1, 1)[:20], "unreadable"),
                          (fx.two_sof_jpeg((10, 10), (60000, 60000)), "unreadable"),
                          (fx.two_sof_jpeg((60000, 60000), (10, 10)), "unreadable"),
                          (b"II*\0" + b"\0" * 40, "no-decoder"), (b"hello world", "no-preview")):
            with self.subTest(data[:8]), self.assertRaises(ims.Refused) as c:
                ims.check(data)
            self.assertEqual(c.exception.reason, why)

    def test_content_decides_not_the_file_name(self):
        self.assertEqual(ims.check(fx.png(10, 10), formats=("png",)), "png")
        with self.assertRaises(ims.Refused):
            ims.check(fx.png(10, 10), formats=("jpeg",))

    def test_read_capped_stops_at_the_limit_even_if_the_file_grows(self):
        import os, tempfile
        with tempfile.TemporaryFile() as f:
            f.write(b"x" * 5000)
            f.flush()
            self.assertEqual(len(ims.read_capped(f.fileno(), 5000, 6000)), 5000)
            with self.assertRaises(ims.Refused):
                ims.read_capped(f.fileno(), 5000, 4000)         # stat said too big
            with self.assertRaises(ims.Refused):
                ims.read_capped(f.fileno(), 10, 4000)           # stat said small, file is bigger than the cap

    def test_read_honours_cancellation(self):
        import tempfile
        from jobs import Cancelled, Token
        t = Token()
        t.cancel()
        with tempfile.TemporaryFile() as f:
            f.write(b"x" * 100)
            f.flush()
            with self.assertRaises(Cancelled):
                ims.read_capped(f.fileno(), 100, 1000, t)


if __name__ == "__main__":
    unittest.main()
