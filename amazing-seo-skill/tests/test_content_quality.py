import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from content_quality import (
    _detect_byline,
    _detect_dates,
    _extract_passages,
    _flesch_reading_ease,
    _keyword_density,
    _sentences,
)

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
BLOG = (FIXTURES / "blog.html").read_text(encoding="utf-8")


class TestContentQuality(unittest.TestCase):
    def test_flesch_easy_text(self):
        words = ("the quick brown fox jumps over the lazy dog " * 10).split()
        self.assertGreater(_flesch_reading_ease(words, 5), 60)

    def test_keyword_density_flags_stuffing(self):
        words = ["seo"] * 60 + ["other"] * 40
        top = _keyword_density(words, top_n=3)
        self.assertAlmostEqual(top[0]["density"], 60.0)

    def test_sentences_split(self):
        self.assertEqual(len(_sentences("One. Two! Three?")), 3)

    def test_byline_and_dates_from_blog_fixture(self):
        self.assertIsNotNone(_detect_byline(BLOG))
        self.assertTrue(_detect_dates(BLOG)["has_visible_date"])

    def test_citable_passage_length(self):
        passages = _extract_passages(BLOG, min_w=100, max_w=200)
        for p in passages:
            self.assertGreaterEqual(p["word_count"], 100)
            self.assertLessEqual(p["word_count"], 200)


if __name__ == "__main__":
    unittest.main()
