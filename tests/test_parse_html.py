import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from parse_html import extract_paragraphs, parse_html

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


class TestParseHtml(unittest.TestCase):
    def setUp(self):
        self.html = (FIXTURES / "healthy.html").read_text(encoding="utf-8")
        self.parsed = parse_html(self.html, base_url="https://example.com/")

    def test_head_elements(self):
        self.assertEqual(self.parsed["title"], "Example Healthy Page")
        self.assertEqual(self.parsed["meta_description"], "A healthy fixture page")
        self.assertEqual(self.parsed["canonical"], "https://example.com/healthy")
        self.assertEqual(self.parsed["h1"], ["Example Healthy Page"])

    def test_links_split_internal_external(self):
        self.assertIn("https://example.com/about", self.parsed["links"]["internal"])
        self.assertIn("https://other.org/x", self.parsed["links"]["external"])

    def test_images_and_hreflang(self):
        img = self.parsed["images"][0]
        self.assertEqual(img["alt"], "chart")
        self.assertEqual(img["width"], "600")
        self.assertEqual(self.parsed["hreflang"][0]["lang"], "en")

    def test_schema_and_word_count(self):
        self.assertEqual(self.parsed["schema"][0]["@type"], "Article")
        self.assertGreater(self.parsed["word_count"], 50)

    def test_extract_paragraphs(self):
        paras = extract_paragraphs(self.html)
        self.assertTrue(any("healthy body" in p for p in paras))


if __name__ == "__main__":
    unittest.main()
