"""ux-real5: Merlin seam on ux-real4 -- token-transit copy + 503 surfacing.

Proxy mode forwards Authorization through the Vercel edge, so copy
claiming the token is "never sent anywhere else" was false. And the
proxy's honest 503 only reached the conn bar behind the Settings
modal. Now copy discloses transit everywhere, and one generic
describeApiError classification surfaces proxy_not_configured as an
operator setup gap on every surface, distinct from an API 503.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / "web/vercel/index.html").read_text()
JS = (ROOT / "web/vercel/app.js").read_text()
README = (ROOT / "web/vercel/README.md").read_text()


class TokenTransitCopyTests(unittest.TestCase):
    def test_no_false_never_sent_claims(self):
        for text in (HTML, JS, README):
            self.assertNotIn("never sent anywhere", text)
            self.assertNotIn("never leave your machine", text)

    def test_transit_disclosed_everywhere(self):
        for text in (HTML, JS, README):
            self.assertIn("transits", text)
            self.assertIn("trust and control", text)
        self.assertIn("including your token", HTML)
        self.assertIn("Authorization", README)


class Proxy503SurfacingTests(unittest.TestCase):
    def test_generic_classifier_wired(self):
        self.assertIn("function describeApiError(", JS)
        self.assertIn("err.proxyNotConfigured = described.proxyNotConfigured", JS)
        self.assertIn('code === "proxy_not_configured"', JS)

    def test_settings_result_surfaces_verdict(self):
        self.assertIn("var lastConnText", JS)
        self.assertIn('$("settings-result").textContent = ok ?', JS)


@unittest.skipUnless(shutil.which("node"), "node not available")
class DescribeApiErrorExecutionTests(unittest.TestCase):
    def run_cases(self):
        m = re.search(r"  function describeApiError\(.*?\n  \}\n", JS, re.S)
        self.assertIsNotNone(m)
        script = m.group(0) + """
const cases = [
  describeApiError(503, {error:"proxy_not_configured", detail:"x"}, "GET", "/live", "proxy"),
  describeApiError(503, {detail:"database down"}, "GET", "/ready", "proxy"),
  describeApiError(401, {detail:"bad token", code:"unauthorized"}, "GET", "/health", "direct"),
  describeApiError(500, null, "POST", "/chat", "direct"),
];
console.log(JSON.stringify(cases));
"""
        out = subprocess.run(["node", "-e", script],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_proxy_503_is_operator_gap_not_devon_down(self):
        c = self.run_cases()[0]
        self.assertTrue(c["proxyNotConfigured"])
        self.assertIn("DEVON_API_ORIGIN", c["message"])
        self.assertIn("may be fine", c["message"])

    def test_api_503_is_not_proxy_gap(self):
        c = self.run_cases()[1]
        self.assertFalse(c["proxyNotConfigured"])
        self.assertEqual(c["message"], "database down")

    def test_other_errors_keep_detail_and_code(self):
        cases = self.run_cases()
        self.assertEqual(cases[2]["message"], "bad token (unauthorized)")
        self.assertIn("answered 500", cases[3]["message"])


if __name__ == "__main__":
    unittest.main()
