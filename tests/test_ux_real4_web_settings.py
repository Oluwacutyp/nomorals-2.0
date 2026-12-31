"""ux-real4: web Settings proxy door is savable and backed by a real rewrite.

First web-entry test (audit #3): proxy mode used to be a dead door --
static `required` on address+token blocked the submit before JS ran,
and no rewrite shipped behind the /api/... calls. Now required is
mode-aware in app.js and middleware.js rewrites /api/... to the
operator-set DEVON_API_ORIGIN (honest 503 when unset).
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
MIDDLEWARE = (ROOT / "middleware.js").read_text()


def input_tag(element_id):
    m = re.search(r'<input id="%s"[^>]*>' % re.escape(element_id), HTML)
    assert m, element_id
    return m.group(0)


class SettingsDoorTests(unittest.TestCase):
    def test_no_static_required_blocks_proxy_save(self):
        self.assertNotIn("required", input_tag("set-api-base"))
        self.assertNotIn("required", input_tag("set-token"))

    def test_required_is_mode_aware(self):
        self.assertIn("function syncSettingsMode()", JS)
        self.assertIn('$("set-api-base").required = !proxy;', JS)
        self.assertIn('$("set-token").required = !proxy;', JS)
        # Toggling the radio re-syncs; opening/clearing sync too.
        self.assertIn('r.addEventListener("change", syncSettingsMode)', JS)
        self.assertGreaterEqual(JS.count("syncSettingsMode()"), 4)

    def test_submit_gates_direct_only(self):
        self.assertIn('if (mode === "direct" && !apiBase)', JS)
        self.assertIn('if (mode === "direct" && !token)', JS)
        self.assertNotIn('mode === "proxy" && !', JS)

    def test_proxy_copy_names_real_mechanism(self):
        self.assertIn("DEVON_API_ORIGIN", HTML)
        self.assertNotIn("must add the proxy rule", HTML)
        self.assertIn('matcher: "/api/:path*"', MIDDLEWARE)
        self.assertIn("x-middleware-rewrite", MIDDLEWARE)


@unittest.skipUnless(shutil.which("node"), "node not available")
class MiddlewareExecutionTests(unittest.TestCase):
    def run_middleware(self, origin, url):
        script = """
import middleware from %s;
process.env.DEVON_API_ORIGIN = %s;
const resp = middleware(new Request(%s));
const body = await resp.text();
console.log(JSON.stringify({
  status: resp.status,
  rewrite: resp.headers.get("x-middleware-rewrite"),
  body: body,
}));
""" % (json.dumps(str(ROOT / "middleware.js")), json.dumps(origin), json.dumps(url))
        out = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_unset_origin_is_honest_503(self):
        r = self.run_middleware("", "https://site.example/api/live")
        self.assertEqual(r["status"], 503)
        self.assertIsNone(r["rewrite"])
        self.assertIn("DEVON_API_ORIGIN", json.loads(r["body"])["detail"])

    def test_invalid_origin_is_503_without_leaking_value(self):
        r = self.run_middleware("ftp://secret-host", "https://site.example/api/live")
        self.assertEqual(r["status"], 503)
        self.assertNotIn("secret-host", r["body"])

    def test_valid_origin_rewrites_path_and_query(self):
        r = self.run_middleware(
            "https://api.example:8731/", "https://site.example/api/pair/state?x=1")
        self.assertEqual(r["rewrite"], "https://api.example:8731/pair/state?x=1")

    def test_origin_path_prefix_is_kept(self):
        r = self.run_middleware(
            "https://api.example/devon", "https://site.example/api/live")
        self.assertEqual(r["rewrite"], "https://api.example/devon/live")


if __name__ == "__main__":
    unittest.main()
