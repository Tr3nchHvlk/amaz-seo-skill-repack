import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from broken_links_checker import _classify, _extract_all_links

BROKEN = (pathlib.Path(__file__).resolve().parent / "fixtures" / "broken.html").read_text()


class TestLinks(unittest.TestCase):
    def test_extract_all_links_kinds(self):
        links = _extract_all_links(BROKEN, "https://example.com/")
        kinds = {lnk["kind"] for lnk in links}
        self.assertIn("a", kinds)
        urls = {lnk["url"] for lnk in links}
        self.assertIn("https://example.com/missing-a", urls)

    def test_classify_buckets(self):
        self.assertEqual(_classify(404, 0), "4xx")
        self.assertEqual(_classify(500, 0), "5xx")
        self.assertEqual(_classify(401, 0), "auth_gated")
        self.assertEqual(_classify(200, 0), "ok")


if __name__ == "__main__":
    unittest.main()
