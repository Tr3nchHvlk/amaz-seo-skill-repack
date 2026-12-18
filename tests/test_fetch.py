import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

from _fetch import SSRFBlocked, fetch, finding, result_envelope


class FakeResponse:
    url = "https://example.com/final"
    status_code = 200
    headers = {"content-type": "text/html"}
    text = "<html></html>"


class TestFetch(unittest.TestCase):
    def test_ssrf_blocks_loopback(self):
        with self.assertRaises(SSRFBlocked):
            fetch("http://127.0.0.1/x", allow_private=False)

    def test_ssrf_blocks_private_ip(self):
        with self.assertRaises(SSRFBlocked):
            fetch("http://10.0.0.5/x", allow_private=False)

    def test_allow_private_passes_guard(self):
        # Only the guard is exercised here — connection errors are fine to raise.
        try:
            fetch("http://127.0.0.1:9/x", allow_private=True, timeout=1, max_retries=0)
        except SSRFBlocked:
            self.fail("SSRFBlocked raised despite allow_private=True")
        except Exception:
            pass  # connection refused etc. — guard already passed

    def test_envelope_shape(self):
        env = result_envelope("https://example.com", FakeResponse(), "demo.py",
                              issues=[finding("P1", "missing canonical")])
        for key in ("target", "final_url", "http_status", "checker",
                    "skill_version", "generated_at", "issues"):
            self.assertIn(key, env)
        self.assertEqual(env["final_url"], "https://example.com/final")

    def test_finding_rejects_bad_severity(self):
        with self.assertRaises(ValueError):
            finding("P9", "nope")

    def test_finding_optional_evidence(self):
        f = finding("P0", "blocked", evidence={"urls": ["a"]})
        self.assertEqual(f["evidence"], {"urls": ["a"]})
        self.assertNotIn("evidence", finding("P2", "minor"))


if __name__ == "__main__":
    unittest.main()
