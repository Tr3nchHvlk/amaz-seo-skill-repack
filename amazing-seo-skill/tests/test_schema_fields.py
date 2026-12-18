import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from schema_recommended_fields import evaluate, flatten_items

BLOCKS = [
    {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": "Hi",
        "datePublished": "2025-01-01",
        "author": {"@type": "Person", "name": "Jane"},
    }
]


class TestSchemaFields(unittest.TestCase):
    def test_flatten_and_evaluate(self):
        items = flatten_items(BLOCKS)
        self.assertEqual(len(items), 1)
        report = evaluate(items[0])
        self.assertEqual(report["type"], "Article")
        self.assertGreater(report["completeness"], 0)
        self.assertLessEqual(report["completeness"], 100)


if __name__ == "__main__":
    unittest.main()
