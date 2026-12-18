import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from hreflang_checker import extract_from_html, validate

HTML = (
    '<link rel="alternate" hreflang="en" href="https://example.com/en">'
    '<link rel="alternate" hreflang="fr" href="https://example.com/fr">'
    '<link rel="alternate" hreflang="x-default" href="https://example.com/">'
)


class TestHreflang(unittest.TestCase):
    def test_extract(self):
        decls = extract_from_html(HTML, "https://example.com/en")
        langs = {d["lang"] for d in decls}
        self.assertEqual(langs, {"en", "fr", "x-default"})

    def test_validate_requires_self_reference(self):
        report = validate("https://example.com/de", extract_from_html(HTML, "https://example.com/de"), False)
        self.assertTrue(any("self" in issue.lower() for issue in report["issues"]))


if __name__ == "__main__":
    unittest.main()
