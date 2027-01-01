"""Devon web read-state sync coherence.

Before: the read seq lived in one browser's
localStorage only, under a different key per
UI, so reading on one device left every
other device showing the same messages as
unread (and notifying about them). After:
the read seq syncs through Devon as a
number only, rides every transcript sync,
goes via POST /console/read-state in both
UIs, queues offline in the browser and
flushes when Devon answers, and a first
sync seeds/merges this browser's legacy
read forward. It only ever moves forward
(max-merge): a stale device can never make
a read message unread again. Unset stays
distinct from 0. The server re-validates,
so junk or a seq past the latest synced
message refuses and is never stored.
Clear-everywhere keeps it (seq keeps
climbing); clearing in one browser only
never records a read. Landed not live.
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
TOKEN = "test-token"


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


class ReadSyncHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN,
            **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _set(self, adapter, body, token=TOKEN):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/read-state",
            body, {"X-Console-Token": token})

    def test_read_syncs_max_merges_and_rides(self):
        adapter = self._started()
        for i in range(5):
            adapter.record_transcript(
                "devon", f"message {i}")
        # Unset is null, distinct from 0.
        self.assertIsNone(
            adapter.transcript()["read_seq"])
        status, raw = self._set(
            adapter, {"read_seq": 3,
                      "label": "Forged label",
                      "words": "secret words"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        self.assertNotIn("secret", raw.decode())
        self.assertEqual(
            json.loads(raw)["read_seq"], 3)
        # Rides every transcript sync, any cursor.
        self.assertEqual(
            adapter.transcript()["read_seq"], 3)
        self.assertEqual(
            adapter.transcript(after=99)["read_seq"],
            3)
        # A stale device cannot unread: lower
        # is idempotent, never a move back.
        status, raw = self._set(
            adapter, {"read_seq": 1})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertTrue(payload["already_set"])
        self.assertEqual(payload["read_seq"], 3)
        self.assertEqual(
            adapter.transcript()["read_seq"], 3)
        # Further read advances.
        status, raw = self._set(
            adapter, {"read_seq": 5})
        self.assertEqual(
            json.loads(raw)["read_seq"], 5)
        # Past the latest synced message refuses.
        status, raw = self._set(
            adapter, {"read_seq": 6})
        self.assertEqual(
            (status, json.loads(raw)["code"]),
            (400, "invalid_read_seq"))
        self.assertEqual(
            adapter.transcript()["read_seq"], 5)

    def test_invalid_refusals(self):
        adapter = self._started()
        adapter.record_transcript("devon", "hi")
        status, _raw = self._set(
            adapter, {"read_seq": 1})
        self.assertEqual(status, 200)
        for bad in (
                {"read_seq": "1"},
                {"read_seq": 1.5},
                {"read_seq": True},
                {"read_seq": -1},
                {"read_seq": None},
                {},
                {"label": "only a label"},
                {"read_seq": "token:abc"}):
            status, raw = self._set(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_read_seq"), bad)
            self.assertNotIn("token:abc",
                             raw.decode())
            self.assertEqual(
                adapter.transcript()["read_seq"],
                1, bad)
        status, _raw = self._set(
            adapter, {"read_seq": 0},
            token="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["read_seq"], 1)

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            adapter.record_transcript("devon", "hi")
            adapter.record_transcript("devon", "yo")
            status, _raw = self._set(
                adapter, {"read_seq": 2})
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()["read_seq"], 2)
            # Seq keeps climbing across a clear,
            # so keeping the read seq can never
            # wrongly read a new message.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["read_seq"], 2)
            entry = again.record_transcript(
                "devon", "fresh")
            self.assertGreater(entry["seq"], 2)
            third = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["read_seq"], 2)
            # Corrupt persisted seq reads as
            # unset, never as a guess.
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["read_seq"] = "two"
            path.write_text(json.dumps(data))
            fourth = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertIsNone(
                fourth.transcript()["read_seq"])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_field(self):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        adapter.record_transcript("devon", "hi")
        adapter.record_transcript("devon", "yo")
        api = APIServer(
            types.SimpleNamespace(), token="api-token",
            console_origin=(
                f"http://127.0.0.1:{adapter.port}"),
            console_token=TOKEN)
        status, payload = api.dispatch(
            "POST", "/console/read-state",
            {"read_seq": 2, "label": "Forged",
             "words": "secret words"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["read_seq"], 2)
        self.assertNotIn("Forged", json.dumps(payload))
        self.assertNotIn("secret", json.dumps(payload))
        # Junk refuses through the bridge too,
        # un-echoed, nothing changed.
        status, payload = api.dispatch(
            "POST", "/console/read-state",
            {"read_seq": "secretwords"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_read_seq"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        self.assertEqual(
            adapter.transcript()["read_seq"], 2)
        status, _payload = api.dispatch(
            "POST", "/console/read-state",
            {"read_seq": 0}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # The read seq rides the bridge read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["read_seq"], 2)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class ReadSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "readsync"),
                  _extract(CONSOLE, "readsync")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanReadSeq," +
    " ops: cleanReadOps," +
    " apply: applyReadOps," +
    " after: readOpsAfterFlush," +
    " seed: readSeedPlan};");
  const p = fn();
  return {
    cleanZero: p.clean(0),
    cleanFive: p.clean(5),
    cleanNull: p.clean(null),
    cleanJunk: p.clean("5"),
    cleanBool: p.clean(true),
    cleanFrac: p.clean(1.5),
    cleanNeg: p.clean(-1),
    ops: p.ops([{read_seq: 3}, "junk",
      {read_seq: "9"}, {read_seq: 7},
      {read_seq: 0}, null]),
    opsJunk: p.ops([{read_seq: "9"}]),
    applied: p.apply(3, [{read_seq: 7}]),
    appliedStale: p.apply(7, [{read_seq: 3}]),
    appliedUnset: p.apply(null, []),
    afterSame: p.after([{read_seq: 5}],
      {read_seq: 5}),
    afterFurther: p.after([{read_seq: 9}],
      {read_seq: 5}),
    seedUnset: p.seed(null, 4),
    seedUnsetZero: p.seed(null, 0),
    seedFurther: p.seed(2, 6),
    seedBehind: p.seed(6, 2)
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
        self.assertEqual(web["cleanZero"], 0)
        self.assertEqual(web["cleanFive"], 5)
        self.assertIsNone(web["cleanNull"])
        self.assertIsNone(web["cleanJunk"])
        self.assertIsNone(web["cleanBool"])
        self.assertIsNone(web["cleanFrac"])
        self.assertIsNone(web["cleanNeg"])
        # Pending advances merge to the
        # furthest read; junk never queues.
        self.assertEqual(web["ops"],
                         [{"read_seq": 7}])
        self.assertEqual(web["opsJunk"], [])
        self.assertEqual(web["applied"], 7)
        # Max-merge: a stale op never unreads.
        self.assertEqual(web["appliedStale"], 7)
        self.assertEqual(web["appliedUnset"], 0)
        # A further advance in flight stays.
        self.assertEqual(web["afterSame"], [])
        self.assertEqual(web["afterFurther"],
                         [{"read_seq": 9}])
        # Seed unset, merge a further legacy
        # read forward, never pull back.
        self.assertEqual(web["seedUnset"],
                         [{"read_seq": 4}])
        self.assertEqual(web["seedUnsetZero"], [])
        self.assertEqual(web["seedFurther"],
                         [{"read_seq": 6}])
        self.assertEqual(web["seedBehind"], [])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/read-state"', source)
            self.assertIn("readSeqNoteSync(",
                          source)
            self.assertIn("readSeqFlush()",
                          source)
            self.assertIn("readSeqRecord(",
                          source)
            self.assertIn(
                "readSeqAppliers.push(", source)
            self.assertIn(
                '"devon.web.read.seq.ops.v1"',
                source)
            self.assertIn(
                '"devon.web.chat.readseq"',
                source)
            self.assertIn(
                '"devon.console.chat.readseq"',
                source)
            self.assertIn("not synced yet",
                          source.lower())
            # No flush before the first sync
            # that reports the read seq.
            self.assertIn(
                "readSeqBase === undefined",
                source)
        self.assertIn("d.read_seq", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.read_seq", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
