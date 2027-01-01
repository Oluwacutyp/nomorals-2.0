"""Devon web owner-dictation coherence.

Before: recording said a voice note is
being captured on another device; nothing
said the owner is dictating into the
composer there. After: each browser beats
dictation activity (random tag +
whitelisted UI kind + boolean only, never
words) via POST /console/owner-dictating
in both UIs (web through the owner-only
bridge), it rides every transcript sync
with a twelve-second server expiry, in
memory only, and other devices show
dictating now. Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
INDEX = (ROOT / "web/vercel/index.html").read_text()
TOKEN = "test-token"
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents",
        "placevisibility", "presence",
        "ownertyping",
        "ownerrecording",
        "ownerdictating"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() \
        if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(
                req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


BEAT = {"device": "phone-tag-1", "ui": "web",
        "dictating": True,
        "words": "secretwords",
        "name": "Forged Phone"}


class OwnerDictatingHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN, **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, body, token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/owner-dictating",
            body, {"X-Console-Token": token})

    def test_beat_rides_and_stop_removes(self):
        adapter = self._started()
        self.assertEqual(
            adapter.transcript()["owner_dictating"], [])
        status, raw = self._post(adapter, BEAT)
        self.assertEqual(status, 200, raw)
        for secret in ("secretwords", "Forged",
                       "words", "name"):
            self.assertNotIn(secret, raw.decode())
        rows = json.loads(raw)["owner_dictating"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["device"],
                         "phone-tag-1")
        self.assertGreater(rows[0]["until"],
                           time.time())
        self.assertLessEqual(
            rows[0]["until"] - time.time(), 12)
        self.assertEqual(
            adapter.transcript(after=99)
            ["owner_dictating"], rows)
        status, raw = self._post(adapter, {
            "device": "desk-tag-2",
            "ui": "console", "dictating": True})
        rows = json.loads(raw)["owner_dictating"]
        self.assertEqual(
            [r["device"] for r in rows],
            ["desk-tag-2", "phone-tag-1"])
        status, raw = self._post(adapter, {
            "device": "phone-tag-1",
            "ui": "web", "dictating": False})
        rows = json.loads(raw)["owner_dictating"]
        self.assertEqual(
            [r["device"] for r in rows],
            ["desk-tag-2"])

    def test_junk_refuses_unstored_unechoed(self):
        adapter = self._started()
        for body in (
                {"device": "bad device!",
                 "ui": "web", "dictating": True},
                {"device": "phone-tag-1",
                 "ui": "secretplace",
                 "dictating": True},
                {"device": "phone-tag-1",
                 "ui": "web", "dictating": "yes"},
                {"device": "phone-tag-1",
                 "ui": "web"},
                {"device": "phone-tag-1",
                 "dictating": True}):
            status, raw = self._post(adapter, body)
            self.assertEqual(status, 400, raw)
            self.assertEqual(
                json.loads(raw)["code"],
                "invalid_owner_dictating")
            self.assertNotIn("secretplace",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["owner_dictating"], [])
        status, _raw = self._post(
            adapter, BEAT, token="wrong")
        self.assertEqual(status, 403)

    def test_cap_and_expiry(self):
        adapter = self._started()
        for i in range(14):
            status, _payload = \
                adapter.set_owner_dictating(
                    f"device-tag-{i}", "web", True)
            self.assertEqual(status, 200)
        rows = adapter.transcript()["owner_dictating"]
        self.assertEqual(len(rows), 12)
        adapter._owner_dictating = [
            {"device": "stale-tag-9", "ui": "web",
             "until": time.time() - 1},
            {"device": "future-tag-9", "ui": "web",
             "until": time.time() + 3600},
            {"device": "live-tag-9", "ui": "console",
             "until": time.time() + 5,
             "words": "secretwords"}]
        rows = adapter.transcript()["owner_dictating"]
        self.assertEqual(
            [r["device"] for r in rows],
            ["live-tag-9"])
        self.assertNotIn("secretwords",
                         json.dumps(rows))

    def test_never_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            adapter.set_owner_dictating(
                "phone-tag-1", "web", True)
            adapter.clear_transcript()
            path = pathlib.Path(tmp) / "transcript.json"
            if path.exists():
                self.assertNotIn(
                    "owner_dictating", path.read_text())
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()["owner_dictating"],
                [])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_known_fields(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="api-token",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=TOKEN)
        status, payload = api.dispatch(
            "POST", "/console/owner-dictating", BEAT,
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["owner_dictating"][0]["device"],
            "phone-tag-1")
        for secret in ("secretwords", "Forged"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        status, payload = api.dispatch(
            "POST", "/console/owner-dictating",
            {"device": "phone-tag-1", "ui": "web",
             "dictating": "secretplace"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_owner_dictating"))
        self.assertNotIn("secretplace",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/owner-dictating", BEAT,
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["owner_dictating"][0]["device"],
            "phone-tag-1")


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class OwnerDictatingLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "ownerdictating"),
            _extract(CONSOLE, "ownerdictating"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanOwnerDictating," +
    " rows: ownerDictatingRows," +
    " summary: ownerDictatingSummaryText," +
    " note: ownerDictatingNoteText};");
  const p = fn();
  const now = 1700000000;
  const raw = [
    {device: "phone-tag-1", ui: "web",
     until: now + 10, words: "secretwords"},
    {device: "desk-tag-2", ui: "console",
     until: now + 8},
    {device: "stale-tag-9", ui: "web",
     until: now - 1},
    {device: "future-tag-9", ui: "web",
     until: now + 3600},
    {device: "junk-ui-1", ui: "secretplace",
     until: now + 5},
    "junk", null];
  return {
    clean: p.clean(raw),
    rows: p.rows(raw, "phone-tag-1", now),
    summary: p.summary(raw, "phone-tag-1", now),
    onlyOwn: p.summary(
      [{device: "phone-tag-1", ui: "web",
        until: now + 10}],
      "phone-tag-1", now),
    empty: p.summary([], "phone-tag-1", now),
    junk: p.summary("junk", "phone-tag-1", now),
    note: p.note()
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretwords",
                         json.dumps(web))
        self.assertNotIn("secretplace",
                         json.dumps(web))
        self.assertEqual(
            [r["device"] for r in web["rows"]],
            ["desk-tag-2"])
        self.assertEqual(web["summary"],
                         "Dictating on Console now")
        self.assertEqual(web["onlyOwn"], "")
        self.assertEqual(web["empty"], "")
        self.assertEqual(web["junk"], "")
        self.assertIn("No words", web["note"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "/console/owner-dictating",
                    "ownerDictatingNoteSync",
                    "ownerDictatingActivity",
                    "owner-dictating",
                    "Activity"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn(
                "rec.start();", source, name)
            self.assertGreaterEqual(
                source.count(
                    "ownerDictatingActivity(true)"),
                1, name)
            self.assertGreaterEqual(
                source.count(
                    "ownerDictatingActivity(false)"),
                2, name)
        self.assertIn('ui: "web"', JS)
        self.assertIn('ui:"console"', CONSOLE)
        self.assertIn('id="owner-dictating"', INDEX)
        self.assertIn('id="owner-dictating"', CONSOLE)

        def state(source):
            start = source.index(
                "var PLACE_DEVICE_KEY")
            end = source.index(
                "var EMOJI_RECENTS_KEY", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
