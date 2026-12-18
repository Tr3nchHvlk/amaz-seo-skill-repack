import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from site_audit import aggregate_site


class TestSiteAudit(unittest.TestCase):
    def test_aggregate_site(self):
        pages = [
            {"url": "https://x/1", "score": 90, "issues": [{"severity": "P2", "text": "minor"}]},
            {"url": "https://x/2", "score": 40, "issues": [{"severity": "P0", "text": "redirect loop"},
                                                           {"severity": "P2", "text": "minor"}]},
            {"url": "https://x/3", "score": 70, "issues": [{"severity": "P2", "text": "minor"}]},
        ]
        summary = aggregate_site(pages)
        self.assertEqual(summary["pages_audited"], 3)
        self.assertAlmostEqual(summary["site_score"], 66.7, places=1)
        self.assertEqual(summary["underperformers"], ["https://x/2"])
        self.assertEqual(summary["recurring"][0]["text"], "minor")
        self.assertEqual(summary["recurring"][0]["count"], 3)


if __name__ == "__main__":
    unittest.main()
