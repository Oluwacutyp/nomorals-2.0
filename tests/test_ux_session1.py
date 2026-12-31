"""ux-session1: live-session registry survives restart; web Browser card.

Audit #6: LiveSessionRegistry was in-memory by design -- a restart
forgot the live menu message and the next render posted fresh,
orphaning the stale (still tappable) menu above it. And the web UI
had no browser view at all (nav = Chat/Status/Pairing).

Now the registry optionally persists to one bounded, expiring,
atomically-written JSON store (runtime wires
<home>/state/live_sessions.json), and the web UI has a Browser
card backed by the real owner-gated GET /browser/sessions route
over the process session registry. Landed is not live.
"""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_registry_module():
    spec = importlib.util.spec_from_file_location(
        "live_session_ux_session1",
        ROOT / "nomorals/social/chat/live_session.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LS = load_registry_module()


class RegistryPersistenceTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "state" / "live_sessions.json"
        self.now = [1_800_000_000.0]
        self.clock = lambda: self.now[0]

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, **kw):
        return LS.LiveSessionRegistry(self.path, clock=self.clock, **kw)

    def test_restart_edits_same_live_message(self):
        reg = self.make()
        reg.record("telegram:1", "menu", "42", media=True)
        reg.record("whatsapp:2", "riddle", "w-7")
        restarted = self.make()  # simulated process restart
        self.assertEqual(restarted.lookup("telegram:1", "menu"), "42")
        self.assertTrue(restarted.is_media("telegram:1", "menu"))
        self.assertEqual(restarted.lookup("whatsapp:2", "riddle"), "w-7")
        self.assertFalse(restarted.is_media("whatsapp:2", "riddle"))

    def test_forget_persists(self):
        reg = self.make()
        reg.record("telegram:1", "menu", "42")
        reg.forget("telegram:1", "menu")
        self.assertEqual(self.make().lookup("telegram:1", "menu"), "")

    def test_expired_record_never_returned(self):
        reg = self.make(max_age_s=3600)
        reg.record("telegram:1", "menu", "42")
        self.now[0] += 3601
        self.assertEqual(reg.lookup("telegram:1", "menu"), "")
        self.assertEqual(self.make(max_age_s=3600).lookup(
            "telegram:1", "menu"), "")

    def test_cap_keeps_newest(self):
        reg = self.make(max_entries=3)
        for i in range(5):
            self.now[0] += 1
            reg.record("chat:%d" % i, "menu", str(i))
        restarted = self.make(max_entries=3)
        self.assertEqual(restarted.lookup("chat:0", "menu"), "")
        self.assertEqual(restarted.lookup("chat:4", "menu"), "4")
        self.assertEqual(len(restarted.snapshot()), 3)

    def test_corrupt_store_degrades_to_memory(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        reg = self.make()  # never raises
        self.assertEqual(reg.lookup("telegram:1", "menu"), "")
        reg.record("telegram:1", "menu", "42")  # rewrites cleanly
        self.assertEqual(self.make().lookup("telegram:1", "menu"), "42")

    def test_hostile_rows_skipped(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"version": 1, "sessions": [
            {"chat": "telegram:1", "session": "menu",
             "message_id": "42", "media": False,
             "updated_at": self.now[0]},
            {"chat": "x" * 9999, "session": "menu",
             "message_id": "1", "updated_at": self.now[0]},
            {"chat": "telegram:2", "session": "menu",
             "message_id": "2", "updated_at": "not-a-number"},
            "garbage",
        ]}), encoding="utf-8")
        reg = self.make()
        self.assertEqual(reg.lookup("telegram:1", "menu"), "42")
        self.assertEqual(len(reg.snapshot()), 1)

    def test_in_memory_default_unchanged(self):
        reg = LS.LiveSessionRegistry()
        reg.record("telegram:1", "menu", "42")
        self.assertEqual(reg.lookup("telegram:1", "menu"), "42")
        self.assertEqual(
            LS.LiveSessionRegistry().lookup("telegram:1", "menu"), "")


class BrowserCardTests(unittest.TestCase):
    HTML = (ROOT / "web/vercel/index.html").read_text()
    JS = (ROOT / "web/vercel/app.js").read_text()
    SERVER = (ROOT / "nomorals/api/server.py").read_text()
    RUNTIME = (ROOT / "nomorals/agents/partner/runtime.py").read_text()

    def test_runtime_wires_persisted_registry(self):
        self.assertIn('"live_sessions.json"', self.RUNTIME)
        self.assertIn("LiveSessionRegistry(path)", self.RUNTIME)

    def test_sessions_route_owner_gated_real_registry(self):
        self.assertIn('@self.route("GET", "/browser/sessions"', self.SERVER)
        block = self.SERVER.split('"/browser/sessions"', 1)[1][:900]
        self.assertIn("Capability.SYS_CONFIG", block)
        self.assertIn("from ..browser.sessions import live_view", block)
        # fix94: scope is dynamic since cross-process live_view;
        # api-process is only the fallback, not the claim.
        self.assertIn('"scope": view.get("scope", "api-process")',
                      block)
        self.assertIn("cross-process", self.JS)

    def test_web_browser_door_wired(self):
        self.assertIn('data-view="browser"', self.HTML)
        self.assertIn('id="view-browser"', self.HTML)
        self.assertIn('id="browser-cards"', self.HTML)
        self.assertIn('var VIEWS = ["chat", "status", "browser", "pair"];',
                      self.JS)
        self.assertIn('if (hash === "browser") refreshBrowser();', self.JS)
        self.assertIn('api("/browser/sessions")', self.JS)
        # Honest scope, not an invented runtime view.
        self.assertIn("/browser watch", self.HTML)
        self.assertIn("owner token", self.JS)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_only_http_urls_become_links(self):
        script = (
            "const src = require('fs').readFileSync(%s, 'utf8');"
            "const m = src.match(/function safeBrowserUrl[\\s\\S]*?\\n  \\}/);"
            "eval(m[0]);"
            "console.log(JSON.stringify(["
            "safeBrowserUrl('https://example.com/x'),"
            "safeBrowserUrl('http://example.com'),"
            "safeBrowserUrl('javascript:alert(1)'),"
            "safeBrowserUrl('file:///etc/passwd'),"
            "safeBrowserUrl('about:blank'),"
            "safeBrowserUrl('')]));"
        ) % json.dumps(str(ROOT / "web/vercel/app.js"))
        out = subprocess.run(["node", "-e", script], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout.strip()), [
            "https://example.com/x", "http://example.com", "", "", "", ""])


if __name__ == "__main__":
    unittest.main()
