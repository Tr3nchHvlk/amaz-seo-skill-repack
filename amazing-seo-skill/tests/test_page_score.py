import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from page_score import CHECKERS, aggregate


def result(key, category, issues=None, measured=True):
    return {
        "key": key, "category": category, "skipped": False,
        "measured": measured, "issues": issues or [],
        "envelope": {"checker": key + ".py", "http_status": 200},
    }


class TestAggregate(unittest.TestCase):
    def test_weights_sum_and_cwv_drop(self):
        self.assertEqual(sum(w for _, _, _, w, _ in CHECKERS), 100)
        results = [
            result("redirects", "technical"),
            result("security", "technical"),
            result("schema", "schema"),
            result("images", "images"),
            result("links", "links"),
            result("psi", "cwv", measured=False),
            result("content", "content"),
            result("hreflang", "geo"),
            result("llms", "geo"),
        ]
        summary = aggregate(results)
        self.assertIn("score", summary)
        self.assertGreaterEqual(summary["score"], 0)
        self.assertLessEqual(summary["score"], 100)
        # cwv unmeasured: denominator excludes its 15 weight
        self.assertNotIn("cwv", summary["categories"])

    def test_issues_roll_up_with_priority(self):
        results = [
            result("redirects", "technical", issues=[
                {"severity": "P0", "text": "redirect loop"},
                {"severity": "P2", "text": "302 chain"},
            ]),
        ]
        summary = aggregate(results)
        self.assertEqual(summary["counts"]["P0"], 1)
        self.assertEqual(summary["prioritized"][0]["severity"], "P0")


if __name__ == "__main__":
    unittest.main()
