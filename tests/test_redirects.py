import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from redirect_chain_checker import _extract_canonical, _norm, _variants

HTML = '<html><head><link rel="canonical" href="/final"></head></html>'


class TestRedirectHelpers(unittest.TestCase):
    def test_extract_canonical_resolves_relative(self):
        self.assertEqual(
            _extract_canonical(HTML, "https://example.com/x"),
            "https://example.com/final",
        )

    def test_norm_strips_slash_and_scheme_noise(self):
        self.assertEqual(_norm("https://Example.com/a/"), "https://example.com/a")

    def test_variants_cover_http_apex_www(self):
        got = set(_variants("https://example.com/x"))
        self.assertIn("http://example.com/x", got)
        self.assertIn("https://www.example.com/x", got)
        self.assertEqual(len(got), 4)


if __name__ == "__main__":
    unittest.main()
