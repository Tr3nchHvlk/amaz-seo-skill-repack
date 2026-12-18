import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from cms_detector import _detect


class TestCms(unittest.TestCase):
    def test_detects_wordpress(self):
        html = '<html><head><meta name="generator" content="WordPress 6.5"></head></html>'
        result = _detect(html, {}, "https://example.com/")
        self.assertEqual(result["platform"], "WordPress")
        self.assertTrue(result["tips"])

    def test_detects_shopify_from_header(self):
        result = _detect("<html></html>", {"x-shopify-stage": "production"}, "https://shop.example/")
        self.assertEqual(result["platform"], "Shopify")

    def test_unknown_platform(self):
        result = _detect("<html></html>", {}, "https://example.com/")
        self.assertIn(result["platform"].lower(), ("unknown", "custom"))


if __name__ == "__main__":
    unittest.main()
