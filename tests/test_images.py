import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from images_audit import _extract_images, _format_from_url

BROKEN = (pathlib.Path(__file__).resolve().parent / "fixtures" / "broken.html").read_text()


class TestImages(unittest.TestCase):
    def test_format_from_url(self):
        self.assertEqual(_format_from_url("https://x/a.webp"), "webp")
        self.assertEqual(_format_from_url("https://x/a.png?cache=1"), "png")
        self.assertIsNone(_format_from_url("https://x/a"))

    def test_extract_images_flags_missing_alt(self):
        imgs = _extract_images(BROKEN, "https://example.com/")
        self.assertTrue(any(not i["alt"] for i in imgs))
        self.assertTrue(any(i["src"].startswith("http://") for i in imgs))


if __name__ == "__main__":
    unittest.main()
