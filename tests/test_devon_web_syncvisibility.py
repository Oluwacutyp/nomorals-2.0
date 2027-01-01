"""Devon web sync-visibility coherence.

Before: panels, an open thread, a message, a
view or a Settings section lived only in one
tab's address — another device could see the
place in Recents but never knew it was where
the owner currently is, or how fresh that was;
and nothing said search state stays in one
tab. After: the current place syncs through
Devon as the canonical search-free hash plus a
random per-browser device tag and arrival time
via POST /console/current-place in both UIs
(web through the owner-only bridge), rides
every transcript sync, and shows on another
device as Elsewhere with its age and an Open
link — never an automatic jump, never your own
device, never the place you are already in,
never stale or junk. Merely opening a plain
view does not claim the place away from the
device in a panel/thread. Search words stay in
this tab, unstored, and both search bars say
so. Landed not live.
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
        "placevisibility"]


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


PLACE = {"hash": "#/chat/panel/home,pending",
         "device": "phone-tag-1",
         "label": "Forged Words",
         "search": "secretwords"}


class SyncVisibilityHttpTests(unittest.TestCase):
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

    def test_record_rides_and_idempotent(self):
        adapter = self._started()
        self.assertIsNone(
            adapter.transcript()["current_place"])
        status, raw = self._post(
            adapter, "/console/current-place", PLACE)
        self.assertEqual(status, 200, raw)
        for secret in ("Forged", "secretwords",
                       "label", "search"):
            self.assertNotIn(secret, raw.decode())
        place = json.loads(raw)["current_place"]
        self.assertEqual(place["hash"], PLACE["hash"])
        self.assertEqual(place["device"],
                         "phone-tag-1")
        self.assertGreater(place["ts"], 0)
        self.assertEqual(
            adapter.transcript()["current_place"],
            place)
        self.assertEqual(
            adapter.transcript(after=99)
            ["current_place"], place)
        # Same place + device: arrival time stands.
        status, raw = self._post(
            adapter, "/console/current-place",
            {"hash": PLACE["hash"],
             "device": "phone-tag-1"})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertTrue(payload["already_current"])
        self.assertEqual(payload["current_place"],
                         place)
        # Another device elsewhere replaces it.
        status, raw = self._post(
            adapter, "/console/current-place",
            {"hash": "#/status/part/tools",
             "device": "desk-tag-2"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            json.loads(raw)["current_place"]["hash"],
            "#/status/part/tools")

    def test_junk_refuses_unstored_unechoed(self):
        adapter = self._started()
        for body in (
                {"hash": "#/chat/search/secretwords",
                 "device": "phone-tag-1"},
                {"hash": "#/bogus",
                 "device": "phone-tag-1"},
                {"hash": "#/chat/panel/bogus",
                 "device": "phone-tag-1"},
                {"hash": "#/chat",
                 "device": "bad device!"},
                {"hash": "#/chat", "device": "short"},
                {"hash": 7, "device": "phone-tag-1"},
                {"device": "phone-tag-1"},
                {"hash": "#/chat"}):
            status, raw = self._post(
                adapter, "/console/current-place", body)
            self.assertEqual(status, 400, raw)
            self.assertEqual(
                json.loads(raw)["code"],
                "invalid_current_place")
            self.assertNotIn("secretwords",
                             raw.decode())
        self.assertIsNone(
            adapter.transcript()["current_place"])
        status, _raw = self._post(
            adapter, "/console/current-place", PLACE,
            token="wrong")
        self.assertEqual(status, 403)

    def test_persist_restart_clear_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            adapter.set_current_place(
                "#/chat/panel/home", "phone-tag-1")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            place = again.transcript()[
                "current_place"]
            self.assertEqual(place["hash"],
                             "#/chat/panel/home")
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["current_place"],
                place)
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["current_place"] = {
                "hash": "#/chat/search/secretwords",
                "device": "bad device!",
                "ts": "junk", "label": "Forged"}
            path.write_text(json.dumps(data))
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertIsNone(
                third.transcript()["current_place"])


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
            "POST", "/console/current-place", PLACE,
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["current_place"]["hash"],
            PLACE["hash"])
        for secret in ("Forged", "secretwords"):
            self.assertNotIn(secret,
                             json.dumps(payload))
        status, payload = api.dispatch(
            "POST", "/console/current-place",
            {"hash": "#/chat/search/secretwords",
             "device": "phone-tag-1"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_current_place"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/current-place", PLACE,
            {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["current_place"]["device"],
            "phone-tag-1")


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class SyncVisibilityLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "placevisibility"),
            _extract(CONSOLE, "placevisibility"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanCurrentPlace," +
    " elsewhere: elsewherePlace," +
    " should: placeShouldRecord," +
    " age: placeAgeText," +
    " note: placeVisibilityNoteText," +
    " searchNote: searchVisibilityNoteText};");
  const p = fn();
  const now = 1700000000;
  const phone = {hash: "#/chat/panel/home,pending",
    device: "phone-tag-1", ts: now - 300,
    label: "Forged"};
  return {
    clean: p.clean(phone),
    cleanSearch: p.clean({hash:
      "#/chat/search/secretwords",
      device: "phone-tag-1", ts: now}),
    cleanDevice: p.clean({hash: "#/chat",
      device: "bad device!", ts: now}),
    cleanTs: p.clean({hash: "#/chat",
      device: "phone-tag-1", ts: -5}),
    elsewhere: p.elsewhere(phone, "desk-tag-2",
      "#/chat", now),
    ownDevice: p.elsewhere(phone, "phone-tag-1",
      "#/chat", now),
    samePlace: p.elsewhere(phone, "desk-tag-2",
      "#/chat/panel/home,pending", now),
    stale: p.elsewhere({hash: "#/chat/panel/home",
      device: "phone-tag-1",
      ts: now - 8 * 86400}, "desk-tag-2",
      "#/chat", now),
    future: p.elsewhere({hash: "#/chat/panel/home",
      device: "phone-tag-1", ts: now + 3600},
      "desk-tag-2", "#/chat", now),
    junk: p.elsewhere("junk", "desk-tag-2",
      "#/chat", now),
    plainOther: p.should(phone, "desk-tag-2",
      "#/chat"),
    plainOwn: p.should(phone, "phone-tag-1",
      "#/chat"),
    plainUnset: p.should(null, "desk-tag-2",
      "#/chat"),
    deepOther: p.should(phone, "desk-tag-2",
      "#/status/part/tools"),
    ages: [p.age(now - 5, now),
      p.age(now - 300, now),
      p.age(now - 7200, now),
      p.age(now - 172800, now)],
    note: p.note(),
    searchNote: p.searchNote()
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
        self.assertEqual(web["clean"]["hash"],
                         "#/chat/panel/home,pending")
        self.assertNotIn("Forged",
                         json.dumps(web["clean"]))
        self.assertIsNone(web["cleanSearch"])
        self.assertIsNone(web["cleanDevice"])
        self.assertIsNone(web["cleanTs"])
        self.assertEqual(web["elsewhere"]["age"],
                         "5m ago")
        self.assertIn("Home", web["elsewhere"]["label"])
        self.assertIsNone(web["ownDevice"])
        self.assertIsNone(web["samePlace"])
        self.assertIsNone(web["stale"])
        self.assertIsNone(web["future"])
        self.assertIsNone(web["junk"])
        self.assertFalse(web["plainOther"])
        self.assertTrue(web["plainOwn"])
        self.assertTrue(web["plainUnset"])
        self.assertTrue(web["deepOther"])
        self.assertEqual(web["ages"],
                         ["just now", "5m ago",
                          "2h ago", "2d ago"])
        self.assertIn("never jumps", web["note"])
        self.assertIn("never sync", web["searchNote"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "/console/current-place",
                    "placeNoteSync",
                    "placeVisibilitySync",
                    "current_place",
                    "Elsewhere",
                    "never sync or store"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")
        self.assertIn('id="elsewhere"', INDEX)
        self.assertIn('id="elsewhere"', CONSOLE)
        self.assertIn("Search stays in this tab",
                      INDEX)
        self.assertIn("Search stays in this tab",
                      CONSOLE)

        def state(source):
            start = source.index(
                "var PLACE_DEVICE_KEY")
            end = source.index(
                "var EMOJI_RECENTS_KEY", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
