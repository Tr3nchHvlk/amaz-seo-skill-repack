import os
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from aeo_openrouter import extract_citations, probe, resolve_api_key


class FakeKeyFile:
    def __init__(self, content=None):
        self.content = content

    def exists(self):
        return self.content is not None

    def read_text(self, encoding="utf-8"):
        return self.content


class TestKeyResolution(unittest.TestCase):
    def test_env_wins(self):
        key = resolve_api_key(env={"OPENROUTER_API_KEY": "sk-env"}, key_file=None)
        self.assertEqual(key, "sk-env")

    def test_key_file_fallback(self):
        key = resolve_api_key(env={}, key_file=FakeKeyFile("sk-file\n"))
        self.assertEqual(key, "sk-file")

    def test_missing_returns_none(self):
        self.assertIsNone(resolve_api_key(env={}, key_file=None))


class TestCitations(unittest.TestCase):
    def test_extract_url_and_mention(self):
        text = "According to https://example.com/guide, and Example.com agrees."
        cites = extract_citations(text, "example.com")
        self.assertEqual(len(cites), 2)

    def test_no_citations(self):
        self.assertEqual(extract_citations("nothing here", "example.com"), [])


class TestProbe(unittest.TestCase):
    def test_probe_parses_model_answer(self):
        def fake_post(api_key, model, prompt):
            return {"choices": [{"message": {"content": "see https://example.com/a"}}]}

        out = probe("openai/test-model", "best tool?", "sk-x", "example.com", poster=fake_post)
        self.assertTrue(out["answered"])
        self.assertEqual(out["cited"], ["https://example.com/a"])

    def test_probe_failure_is_structured(self):
        def fake_post(api_key, model, prompt):
            raise OSError("boom")

        out = probe("m", "q", "sk-x", "example.com", poster=fake_post)
        self.assertFalse(out["answered"])
        self.assertIn("error", out)
        self.assertEqual(out["cited"], [])


if __name__ == "__main__":
    unittest.main()
