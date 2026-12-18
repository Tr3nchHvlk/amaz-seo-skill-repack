import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from robots_checker import detect_issues, effective_for, is_path_blocked, parse_robots

ROBOTS = """
User-agent: GPTBot
Disallow: /private/

User-agent: *
Allow: /
Disallow: /tmp/
Sitemap: https://example.com/sitemap.xml
"""


class TestRobots(unittest.TestCase):
    def setUp(self):
        self.parsed = parse_robots(ROBOTS)

    def test_groups_and_sitemaps(self):
        self.assertIn("GPTBot", self.parsed["groups"])
        self.assertEqual(self.parsed["sitemaps"], ["https://example.com/sitemap.xml"])

    def test_effective_for_ai_crawler(self):
        rules = effective_for(self.parsed["groups"], "GPTBot")
        self.assertTrue(is_path_blocked(rules, "/private/x"))
        self.assertFalse(is_path_blocked(rules, "/public"))

    def test_detect_issues_flags_missing_sitemap(self):
        issues = detect_issues(parse_robots("User-agent: *\nAllow: /\n"), "User-agent: *\nAllow: /\n")
        self.assertTrue(any("sitemap" in i.lower() for i in issues))


if __name__ == "__main__":
    unittest.main()
