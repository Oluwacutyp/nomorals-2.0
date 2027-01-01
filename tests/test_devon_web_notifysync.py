"""Devon web notification-want sync coherence.

Before: the notify opt-in lived in one
browser's localStorage only, under a different
key per UI, so ticking on one device wanted
nothing anywhere else and unticking silenced
only that browser. After: the want syncs
through Devon as a boolean only, rides every
transcript sync, goes via
POST /console/notify-preference in both UIs,
queues offline in the browser and flushes
when Devon answers, and a first sync seeds an
unset synced want only from a browser that
had it on. Unset stays distinct from an
explicit off. Browser permission never
syncs: it is per-browser, granted only from
an explicit tap there, and a browser that has
not allowed it says so (with an Allow button)
instead of claiming to notify. The server
re-validates, so junk refuses and is never
stored. Clear-everywhere keeps the want.
Landed not live.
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
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
SECRET = "notify-sync-secret"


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


class NotifySyncHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=SECRET,
            **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _set(self, adapter, body, token=SECRET):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/notify-preference",
            body, {"X-Console-Token": token})

    def test_want_syncs_and_rides_transcript(self):
        adapter = self._started()
        # Unset is null, distinct from explicit off.
        self.assertIsNone(
            adapter.transcript()["notify_want"])
        status, raw = self._set(
            adapter, {"notify": True,
                      "label": "Forged label",
                      "permission": "granted"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        self.assertIs(json.loads(raw)["notify_want"],
                      True)
        # Rides every transcript sync, any cursor.
        self.assertIs(
            adapter.transcript()["notify_want"], True)
        self.assertIs(
            adapter.transcript(after=99)["notify_want"],
            True)
        # Re-setting the same want is idempotent.
        status, raw = self._set(
            adapter, {"notify": True})
        self.assertTrue(
            json.loads(raw)["already_set"])
        # Explicit off is a real choice, not unset.
        status, raw = self._set(
            adapter, {"notify": False})
        self.assertEqual(status, 200, raw)
        self.assertIs(
            adapter.transcript()["notify_want"], False)

    def test_invalid_refusals(self):
        adapter = self._started()
        status, _raw = self._set(
            adapter, {"notify": True})
        self.assertEqual(status, 200)
        for bad in (
                {"notify": "yes"},
                {"notify": 1},
                {"notify": 0},
                {"notify": None},
                {},
                {"label": "only a label"},
                {"notify": "token:abc"}):
            status, raw = self._set(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_notify_want"), bad)
            self.assertNotIn("token:abc",
                             raw.decode())
            # Nothing changed.
            self.assertIs(
                adapter.transcript()["notify_want"],
                True, bad)
        status, _raw = self._set(
            adapter, {"notify": False},
            token="wrong")
        self.assertEqual(status, 403)
        self.assertIs(
            adapter.transcript()["notify_want"], True)

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._set(
                adapter, {"notify": True})
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertIs(
                again.transcript()["notify_want"], True)
            # A choice is not a message: clearing
            # the transcript everywhere keeps it.
            again.clear_transcript()
            self.assertIs(
                again.transcript()["notify_want"], True)
            third = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertIs(
                third.transcript()["notify_want"], True)
            # Corrupt persisted want reads as
            # unset, never as a guess.
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["notify_want"] = "yes"
            path.write_text(json.dumps(data))
            fourth = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertIsNone(
                fourth.transcript()["notify_want"])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_field(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=SECRET)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="api-secret",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/notify-preference",
            {"notify": True, "label": "Forged",
             "permission": "granted"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["notify_want"], True)
        self.assertNotIn("Forged", json.dumps(payload))
        # Junk refuses through the bridge too,
        # un-echoed, nothing changed.
        status, payload = api.dispatch(
            "POST", "/console/notify-preference",
            {"notify": "secretwords"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_notify_want"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        self.assertIs(
            adapter.transcript()["notify_want"], True)
        status, _payload = api.dispatch(
            "POST", "/console/notify-preference",
            {"notify": False}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # The want rides the bridge transcript read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertIs(payload["notify_want"], True)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class NotifySyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "notifysync"),
                  _extract(CONSOLE, "notifysync")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanNotifyWant," +
    " ops: cleanNotifyOps," +
    " apply: applyNotifyOps," +
    " after: notifyOpsAfterFlush," +
    " seed: notifySeedPlan," +
    " status: notifySyncStatus};");
  const p = fn();
  return {
    cleanTrue: p.clean(true),
    cleanFalse: p.clean(false),
    cleanNull: p.clean(null),
    cleanJunk: p.clean("yes"),
    cleanOne: p.clean(1),
    ops: p.ops([{notify: true}, "junk",
      {notify: "yes"}, {notify: false}, null]),
    opsJunk: p.ops([{notify: "yes"}]),
    applied: p.apply(true, [{notify: false}]),
    appliedUnset: p.apply(null, []),
    appliedBase: p.apply(false, []),
    afterSame: p.after([{notify: true}],
      {notify: true}),
    afterNewer: p.after([{notify: false}],
      {notify: true}),
    seedUnsetOn: p.seed(null, true),
    seedUnsetOff: p.seed(null, false),
    seedAdoptOff: p.seed(false, true),
    seedAdoptOn: p.seed(true, false),
    statusOn: p.status(true, true, "granted"),
    statusWantAsk: p.status(true, true, "default"),
    statusWantDenied: p.status(true, true, "denied"),
    statusWantUnsupported: p.status(true, false,
      "unsupported"),
    statusOff: p.status(false, true, "granted"),
    statusOffUnsupported: p.status(false, false,
      "unsupported")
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
        self.assertIs(web["cleanTrue"], True)
        self.assertIs(web["cleanFalse"], False)
        self.assertIsNone(web["cleanNull"])
        self.assertIsNone(web["cleanJunk"])
        self.assertIsNone(web["cleanOne"])
        # Pending changes merge last-wins; junk
        # never queues.
        self.assertEqual(web["ops"],
                         [{"notify": False}])
        self.assertEqual(web["opsJunk"], [])
        self.assertIs(web["applied"], False)
        self.assertIsNone(web["appliedUnset"])
        self.assertIs(web["appliedBase"], False)
        # A change made mid-flight stays queued.
        self.assertEqual(web["afterSame"], [])
        self.assertEqual(web["afterNewer"],
                         [{"notify": False}])
        # Seed only from a browser that had it
        # on; a synced want is adopted.
        self.assertEqual(web["seedUnsetOn"],
                         [{"notify": True}])
        self.assertEqual(web["seedUnsetOff"], [])
        self.assertEqual(web["seedAdoptOff"], [])
        self.assertEqual(web["seedAdoptOn"], [])
        # Status tells the per-browser truth:
        # wanted is never claimed as notifying
        # here without permission.
        self.assertIn("On", web["statusOn"])
        self.assertIn("has not allowed",
                      web["statusWantAsk"])
        self.assertIn("blocked",
                      web["statusWantDenied"])
        self.assertIn("not supported",
                      web["statusWantUnsupported"])
        self.assertIn("Untick to turn off everywhere",
                      web["statusWantDenied"])
        self.assertIn("Off everywhere",
                      web["statusOff"])
        self.assertIn("syncs the choice",
                      web["statusOffUnsupported"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/notify-preference"', source)
            self.assertIn("notifyWantNoteSync(",
                          source)
            self.assertIn("notifyWantFlush()",
                          source)
            self.assertIn("notifyWantRecord(", source)
            self.assertIn(
                "notifyWantAppliers.push(", source)
            self.assertIn(
                '"devon.web.notify.want.ops.v1"',
                source)
            self.assertIn(
                '"devon.web.chat.notify"', source)
            self.assertIn(
                '"devon.console.chat.notify"', source)
            self.assertIn("Not synced yet", source)
            self.assertIn("notifySyncStatus(",
                          source)
            # No flush before the first sync that
            # reports the want (stale browser
            # adopts, never overwrites).
            self.assertIn(
                "notifyWantBase === undefined",
                source)
            # Permission only from explicit taps:
            # the toggle and the Allow button.
            self.assertEqual(
                source.count(
                    "Notification.requestPermission"),
                2)
        self.assertIn("d.notify_want", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.notify_want", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)
        self.assertIn('id="chat-notify-allow"', HTML)
        self.assertIn('id="notifyallow"', CONSOLE)
        self.assertIn("Allow in this browser", HTML)
        self.assertIn("Allow in this browser",
                      CONSOLE)


if __name__ == "__main__":
    unittest.main()
