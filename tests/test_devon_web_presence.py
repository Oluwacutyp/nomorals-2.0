"""Devon web presence coherence.

Before: current place said where the owner
last arrived on one device; nothing said
which devices are online now or when each
was last seen, and its age was arrival, not
heartbeat. After: each browser heartbeats a
random tag plus a whitelisted UI kind via
POST /console/presence in both UIs (web
through the owner-only bridge), the registry
rides every transcript sync, and every
device shows online (beat inside ninety
seconds) or honest last-seen — no device
name, browser, location, address or claimed
label ever rides. Landed not live.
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
TOKEN = "presence-test-token"
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents",
        "placevisibility", "presence"]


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
        "name": "Forged Phone",
        "location": "secretplace"}


class PresenceHttpTests(unittest.TestCase):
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

    def _post(self, adapter, path, body, token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}{path}",
            body, {"X-Console-Token": token})

    def test_beat_rides_and_updates(self):
        adapter = self._started()
        self.assertEqual(
            adapter.transcript()["presence"], [])
        status, raw = self._post(
            adapter, "/console/presence", BEAT)
        self.assertEqual(status, 200, raw)
        for secret in ("Forged", "secretplace",
                       "name", "location"):
            self.assertNotIn(secret, raw.decode())
        rows = json.loads(raw)["presence"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["device"],
                         "phone-tag-1")
        self.assertEqual(rows[0]["ui"], "web")
        self.assertGreater(rows[0]["last_seen"], 0)
        self.assertEqual(
            adapter.transcript(after=99)["presence"],
            rows)
        # Second device joins; first stays.
        status, raw = self._post(
            adapter, "/console/presence",
            {"device": "desk-tag-2",
             "ui": "console"})
        self.assertEqual(status, 200, raw)
        rows = json.loads(raw)["presence"]
        self.assertEqual(
            [r["device"] for r in rows],
            ["desk-tag-2", "phone-tag-1"])
        # Re-beat moves to front, no duplicate.
        status, raw = self._post(
            adapter, "/console/presence",
            {"device": "phone-tag-1", "ui": "web"})
        rows = json.loads(raw)["presence"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["device"],
                         "phone-tag-1")

    def test_junk_refuses_unstored_unechoed(self):
        adapter = self._started()
        for body in (
                {"device": "bad device!",
                 "ui": "web"},
                {"device": "short", "ui": "web"},
                {"device": "phone-tag-1",
                 "ui": "secretplace"},
                {"device": "phone-tag-1"},
                {"ui": "web"},
                {"device": 7, "ui": "web"}):
            status, raw = self._post(
                adapter, "/console/presence", body)
            self.assertEqual(status, 400, raw)
            self.assertEqual(
                json.loads(raw)["code"],
                "invalid_presence")
            self.assertNotIn("secretplace",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["presence"], [])
        status, _raw = self._post(
            adapter, "/console/presence", BEAT,
            token="wrong-token")
        self.assertEqual(status, 403)

    def test_cap_evicts_oldest(self):
        adapter = self._started()
        for i in range(14):
            status, _payload = adapter.set_presence(
                f"device-tag-{i}", "web")
            self.assertEqual(status, 200)
        rows = adapter.transcript()["presence"]
        self.assertEqual(len(rows), 12)
        devices = [r["device"] for r in rows]
        self.assertIn("device-tag-13", devices)
        self.assertNotIn("device-tag-0", devices)
        self.assertNotIn("device-tag-1", devices)

    def test_persist_restart_clear_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            adapter.set_presence(
                "phone-tag-1", "web")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            rows = again.transcript()["presence"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["device"],
                             "phone-tag-1")
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["presence"], rows)
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["presence"] = [
                {"device": "bad device!",
                 "ui": "web", "last_seen": "junk",
                 "name": "Forged"},
                {"device": "stale-tag-9",
                 "ui": "web",
                 "last_seen": time.time()
                 - 31 * 86400},
                {"device": "future-tag-9",
                 "ui": "console",
                 "last_seen": time.time() + 3600},
                "junk"]
            path.write_text(json.dumps(data))
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["presence"], [])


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
            "POST", "/console/presence", BEAT,
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["presence"][0]["device"],
            "phone-tag-1")
        for secret in ("Forged", "secretplace"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        status, payload = api.dispatch(
            "POST", "/console/presence",
            {"device": "phone-tag-1",
             "ui": "secretplace"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_presence"))
        self.assertNotIn("secretplace",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/presence", BEAT,
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["presence"][0]["device"],
            "phone-tag-1")


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class PresenceLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "presence"),
            _extract(CONSOLE, "presence"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanPresence," +
    " rows: presenceRows," +
    " summary: presenceSummaryText," +
    " note: presenceNoteText};");
  const p = fn();
  const now = 1700000000;
  const raw = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, name: "Forged"},
    {device: "desk-tag-2", ui: "console",
     last_seen: now - 7200},
    {device: "phone-tag-1", ui: "console",
     last_seen: now - 600},
    {device: "bad device!", ui: "web",
     last_seen: now},
    {device: "junk-ui-1", ui: "secretplace",
     last_seen: now},
    {device: "stale-tag-9", ui: "web",
     last_seen: now - 31 * 86400},
    {device: "future-tag-9", ui: "web",
     last_seen: now + 3600},
    "junk", null];
  return {
    clean: p.clean(raw),
    rows: p.rows(raw, "phone-tag-1", now),
    summary: p.summary(raw, "phone-tag-1", now),
    onlyOwn: p.summary(
      [{device: "phone-tag-1", ui: "web",
        last_seen: now - 10}],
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
        self.assertNotIn("Forged",
                         json.dumps(web["clean"]))
        self.assertNotIn("secretplace",
                         json.dumps(web))
        rows = web["rows"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["own"])
        self.assertTrue(rows[0]["online"])
        self.assertFalse(rows[1]["own"])
        self.assertFalse(rows[1]["online"])
        self.assertEqual(rows[1]["age"], "2h ago")
        self.assertEqual(
            web["summary"],
            "This device online · Console "
            "last seen 2h ago")
        self.assertIn("no other device seen yet",
                      web["onlyOwn"])
        self.assertEqual(web["empty"], "")
        self.assertEqual(web["junk"], "")
        self.assertIn("90 seconds", web["note"])
        self.assertIn("name you choose", web["note"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "/console/presence",
                    "presenceNoteSync",
                    "presenceBeat",
                    "presence",
                    "Devices"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        self.assertIn('ui: "web"', JS)
        self.assertIn('ui:"console"', CONSOLE)
        self.assertIn('id="presence"', INDEX)
        self.assertIn('id="presence"', CONSOLE)

        def state(source):
            start = source.index(
                "var PLACE_DEVICE_KEY")
            end = source.index(
                "var EMOJI_RECENTS_KEY", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
