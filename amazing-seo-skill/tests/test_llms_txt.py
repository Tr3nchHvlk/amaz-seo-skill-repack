import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from llms_txt_checker import analyze, score_file

GOOD = "# Example\n\n> Docs for example.\n\n## Docs\n- [Guide](https://example.com/guide)\n"


class TestLlmsTxt(unittest.TestCase):
    def test_analyze_structure(self):
        stats = analyze(GOOD)
        self.assertTrue(stats["has_h1"])
        self.assertEqual(stats["links"], 1)

    def test_score_full_marks(self):
        score, issues = score_file(analyze(GOOD))
        self.assertGreaterEqual(score, 80)
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
