import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from sitemap_validator import _parse_sitemap, _validate_entries

URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://example.com/a</loc><lastmod>2025-06-01</lastmod></url>
<url><loc>http://example.com/insecure</loc></url>
</urlset>"""

INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://example.com/sitemap-1.xml</loc></sitemap>
</sitemapindex>"""


class TestSitemap(unittest.TestCase):
    def test_parse_urlset(self):
        parsed = _parse_sitemap(URLSET)
        self.assertEqual(parsed["kind"], "urlset")
        self.assertEqual(len(parsed["entries"]), 2)

    def test_parse_index(self):
        self.assertEqual(_parse_sitemap(INDEX)["kind"], "sitemapindex")

    def test_validate_flags_insecure(self):
        report = _validate_entries(_parse_sitemap(URLSET)["entries"])
        self.assertTrue(any("https" in issue.lower() for issue in report["issues"]))


if __name__ == "__main__":
    unittest.main()
