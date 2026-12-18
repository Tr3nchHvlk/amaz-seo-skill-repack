import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from security_headers_checker import _analyze_csp, _parse_hsts, _scan_mixed_content


class TestSecurityParsers(unittest.TestCase):
    def test_hsts_parses_max_age(self):
        parsed = _parse_hsts("max-age=63072000; includeSubDomains; preload")
        self.assertEqual(parsed["max_age"], 63072000)
        self.assertTrue(parsed["include_subdomains"])
        self.assertTrue(parsed["preload"])

    def test_csp_flags_unsafe_inline(self):
        analyzed = _analyze_csp("default-src 'self'; script-src 'unsafe-inline'")
        self.assertTrue(analyzed["has_unsafe_inline"])
        self.assertFalse(analyzed["has_nonce"])

    def test_mixed_content_found(self):
        hits = _scan_mixed_content(
            '<img src="http://evil.example/x.png"><script src="https://ok.example/a.js"></script>'
        )
        self.assertEqual(len(hits), 1)

    def test_hsts_missing(self):
        self.assertIsNone(_parse_hsts(None))


if __name__ == "__main__":
    unittest.main()
