"""Devon web draft sync coherence.

Before: the composer draft lived in one
browser's localStorage only, under a
different key per UI, so a half-written
message started on one device was absent
on every other device. After: the draft
(text + pending reply quote + attachment
count only, never files) syncs through
Devon under a server revision, rides every
transcript sync, goes via POST
/console/draft in both UIs, queues offline
in the browser and flushes when Devon
answers, and a first sync seeds an unset
draft from this browser's legacy draft. An
edit lands only on the revision it was
based on: a stale device gets a 409 with
the current draft and can never silently
overwrite a newer one. A synced draft is
applied only over an empty composer or one
still showing the previous synced draft;
divergent typing is kept and named, never
clobbered, and a draft never sends itself.
The server re-validates, so junk refuses
and is never stored or echoed.
Clear-everywhere keeps the draft (unsent
words, not a message). Landed not live.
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


class DraftSyncHttpTests(unittest.TestCase):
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
            "/console/draft",
            body, {"X-Console-Token": token})

    def test_draft_syncs_conflicts_and_rides(self):
        adapter = self._started()
        # Unset is rev 0 with a null draft,
        # distinct from an explicit clear.
        self.assertEqual(
            adapter.transcript()["composer_draft"],
            {"rev": 0, "draft": None})
        quote = {"id": "e1", "role": "devon",
                 "text": "quoted words"}
        status, raw = self._set(adapter, {
            "draft": {"text": "half-written",
                      "quote": quote, "attach": 2,
                      "ts": 123,
                      "attachments": [
                          {"data_b64": "AAAA"}],
                      "token": "smuggled"},
            "base_rev": 0,
            "label": "Forged label"})
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        self.assertNotIn("smuggled", raw.decode())
        self.assertNotIn("AAAA", raw.decode())
        synced = json.loads(raw)["composer_draft"]
        self.assertEqual(synced["rev"], 1)
        self.assertEqual(
            synced["draft"]["text"], "half-written")
        self.assertEqual(
            synced["draft"]["quote"]["id"], "e1")
        self.assertEqual(synced["draft"]["attach"], 2)
        # Rides every transcript sync, any cursor.
        self.assertEqual(
            adapter.transcript()["composer_draft"],
            synced)
        self.assertEqual(
            adapter.transcript(after=99)
            ["composer_draft"], synced)
        # Idempotent re-send of the same draft.
        status, raw = self._set(adapter, {
            "draft": {"text": "half-written",
                      "quote": quote, "attach": 2,
                      "ts": 999},
            "base_rev": 1})
        self.assertEqual(status, 200, raw)
        self.assertTrue(
            json.loads(raw)["already_set"])
        # A stale device cannot overwrite: 409
        # carries the current draft, held draft
        # unchanged.
        status, raw = self._set(adapter, {
            "draft": {"text": "stale words",
                      "attach": 0},
            "base_rev": 0})
        self.assertEqual(status, 409, raw)
        payload = json.loads(raw)
        self.assertEqual(
            payload["code"], "draft_conflict")
        self.assertEqual(
            payload["composer_draft"]["draft"]
            ["text"], "half-written")
        self.assertEqual(
            adapter.transcript()["composer_draft"]
            ["rev"], 1)
        # Edit on the current revision lands.
        status, raw = self._set(adapter, {
            "draft": {"text": "half-written more",
                      "attach": 0},
            "base_rev": 1})
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            json.loads(raw)["composer_draft"]
            ["rev"], 2)
        # Explicit clear (sent/discarded) is a
        # revision of its own, not unset.
        status, raw = self._set(adapter, {
            "draft": None, "base_rev": 2})
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            json.loads(raw)["composer_draft"],
            {"rev": 3, "draft": None})

    def test_invalid_refusals(self):
        adapter = self._started()
        status, _raw = self._set(adapter, {
            "draft": {"text": "kept", "attach": 0},
            "base_rev": 0})
        self.assertEqual(status, 200)
        bad = [
            {"draft": "secretwords", "base_rev": 1},
            {"draft": {"text": 5}, "base_rev": 1},
            {"draft": {"text": "x" * 20001},
             "base_rev": 1},
            {"draft": {"text": "x", "attach": 99},
             "base_rev": 1},
            {"draft": {"text": "x", "attach": True},
             "base_rev": 1},
            {"draft": {"text": "x",
                       "quote": {"id": "bad id!",
                                 "role": "devon",
                                 "text": "y"}},
             "base_rev": 1},
            {"draft": {"text": "x",
                       "quote": {"id": "e1",
                                 "role": "mallory",
                                 "text": "y"}},
             "base_rev": 1},
            {"draft": {"text": "x"}},
            {"draft": {"text": "x"},
             "base_rev": "1"},
            {"draft": {"text": "x"},
             "base_rev": True},
            {"draft": {"text": "x"},
             "base_rev": -1},
        ]
        for body in bad:
            status, raw = self._set(adapter, body)
            self.assertEqual(status, 400, (body, raw))
            self.assertEqual(
                json.loads(raw)["code"],
                "invalid_draft")
            self.assertNotIn(
                "secretwords", raw.decode())
        # Nothing changed through any refusal.
        held = adapter.transcript()["composer_draft"]
        self.assertEqual(held["rev"], 1)
        self.assertEqual(held["draft"]["text"], "kept")
        # Bad token refuses too.
        status, _raw = self._set(
            adapter, {"draft": None, "base_rev": 1},
            token="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["composer_draft"]
            ["rev"], 1)

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._set(adapter, {
                "draft": {"text": "survive restart",
                          "attach": 1},
                "base_rev": 0})
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            held = again.transcript()["composer_draft"]
            self.assertEqual(held["rev"], 1)
            self.assertEqual(
                held["draft"]["text"],
                "survive restart")
            # Clear-everywhere keeps the draft:
            # unsent words are not a message.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["composer_draft"],
                held)
            # Corrupt persisted draft reads as
            # unset, never as a guess.
            path = pathlib.Path(tmp) / "transcript.json"
            data = json.loads(path.read_text())
            data["composer_draft"] = {
                "rev": "one",
                "draft": {"text": "junk"}}
            path.write_text(json.dumps(data))
            fourth = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            self.assertEqual(
                fourth.transcript()["composer_draft"],
                {"rev": 0, "draft": None})


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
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
            "POST", "/console/draft",
            {"draft": {"text": "via bridge",
                       "attach": 0},
             "base_rev": 0,
             "label": "Forged",
             "device": "secret device"},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["composer_draft"]["rev"], 1)
        self.assertNotIn("Forged", json.dumps(payload))
        self.assertNotIn("secret", json.dumps(payload))
        # Junk refuses through the bridge too,
        # un-echoed, nothing changed.
        status, payload = api.dispatch(
            "POST", "/console/draft",
            {"draft": "secretwords", "base_rev": 1},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_draft"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        self.assertEqual(
            adapter.transcript()["composer_draft"]
            ["rev"], 1)
        status, _payload = api.dispatch(
            "POST", "/console/draft",
            {"draft": None, "base_rev": 1}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        # The draft rides the bridge read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["composer_draft"]["draft"]
            ["text"], "via bridge")


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DraftSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append(
                _extract(source, "reply-quote") +
                "\n" + _extract(source, "draft") +
                "\n" + _extract(source, "draftsync"))
        self.assertEqual(
            _extract(JS, "draftsync"),
            _extract(CONSOLE, "draftsync"),
            "pure draftsync block must be identical")
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {rev: cleanDraftRev," +
    " synced: cleanSyncedDraft," +
    " equal: draftEqual," +
    " ops: cleanDraftOps," +
    " after: draftOpsAfterFlush," +
    " seed: draftSeedPlan," +
    " adopt: draftAdoptPlan," +
    " notice: draftSyncNotice," +
    " conflict: draftConflictNote," +
    " build: buildDraft};");
  const p = fn();
  const a = p.build("words", null, 1, 10);
  const b = p.build("words", null, 1, 99);
  const c = p.build("other", null, 0, 10);
  return {
    revZero: p.rev(0),
    revJunk: p.rev("1"),
    revBool: p.rev(true),
    revFrac: p.rev(1.5),
    syncedUnset: p.synced({rev: 0, draft: null}),
    syncedClear: p.synced({rev: 3, draft: null}),
    syncedJunk: p.synced({rev: "1", draft: a}),
    syncedBadDraft: p.synced(
      {rev: 1, draft: {text: 5}}),
    equalTsIgnored: p.equal(a, b),
    equalDiff: p.equal(a, c),
    equalNull: p.equal(null, null),
    equalOneNull: p.equal(a, null),
    opsLatest: p.ops([
      {draft: a, base_rev: 1}, "junk",
      {draft: c, base_rev: 1}]),
    opsClear: p.ops([{draft: null, base_rev: 2}]),
    opsJunk: p.ops([{draft: a, base_rev: "1"},
      {base_rev: 1}]),
    afterSame: p.after([{draft: a, base_rev: 1}],
      {draft: a, base_rev: 1}, 2),
    afterTyped: p.after([{draft: c, base_rev: 1}],
      {draft: a, base_rev: 1}, 2),
    seedUnset: p.seed({rev: 0, draft: null}, a),
    seedSet: p.seed({rev: 1, draft: c}, a),
    seedCleared: p.seed({rev: 2, draft: null}, a),
    seedNone: p.seed({rev: 0, draft: null}, null),
    adoptEmpty: p.adopt(null, undefined, a),
    adoptUntouched: p.adopt(a, a, c),
    adoptDivergent: p.adopt(c, a,
      p.build("third", null, 0, 1)),
    adoptFirstSyncLocal: p.adopt(a, undefined, c),
    adoptSame: p.adopt(a, undefined, b),
    adoptClearUntouched: p.adopt(a, a, null),
    notice: p.notice(a),
    noticeClear: p.notice(null),
    conflict: p.conflict()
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
        self.assertEqual(web["revZero"], 0)
        self.assertIsNone(web["revJunk"])
        self.assertIsNone(web["revBool"])
        self.assertIsNone(web["revFrac"])
        self.assertEqual(web["syncedUnset"],
                         {"rev": 0, "draft": None})
        self.assertEqual(web["syncedClear"],
                         {"rev": 3, "draft": None})
        self.assertIsNone(web["syncedJunk"])
        self.assertIsNone(web["syncedBadDraft"])
        self.assertTrue(web["equalTsIgnored"])
        self.assertFalse(web["equalDiff"])
        self.assertTrue(web["equalNull"])
        self.assertFalse(web["equalOneNull"])
        # Only the latest queued edit matters.
        self.assertEqual(
            web["opsLatest"][0]["draft"]["text"],
            "other")
        self.assertEqual(web["opsClear"],
                         [{"draft": None,
                           "base_rev": 2}])
        self.assertEqual(web["opsJunk"], [])
        self.assertEqual(web["afterSame"], [])
        # Typed further in flight: based on the
        # revision just landed.
        self.assertEqual(web["afterTyped"],
                         [{"draft": {
                             "text": "other",
                             "attach": 0, "ts": 10},
                           "base_rev": 2}])
        # Seed only an unset draft; a set or
        # explicitly cleared draft is adopted.
        self.assertEqual(
            web["seedUnset"][0]["base_rev"], 0)
        self.assertEqual(web["seedSet"], [])
        self.assertEqual(web["seedCleared"], [])
        self.assertEqual(web["seedNone"], [])
        # Apply only over empty/untouched;
        # divergent typing is a named conflict.
        self.assertEqual(web["adoptEmpty"], "apply")
        self.assertEqual(
            web["adoptUntouched"], "apply")
        self.assertEqual(
            web["adoptDivergent"], "conflict")
        self.assertEqual(
            web["adoptFirstSyncLocal"], "conflict")
        self.assertEqual(web["adoptSame"], "same")
        self.assertEqual(
            web["adoptClearUntouched"], "apply")
        self.assertIn("other device", web["notice"])
        self.assertIn("not been sent",
                      web["notice"])
        self.assertIn("nothing was sent",
                      web["noticeClear"])
        self.assertIn("kept", web["conflict"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn('"/console/draft"', source)
            self.assertIn("draftSyncNoteSync(",
                          source)
            self.assertIn("draftSyncFlush()",
                          source)
            self.assertIn("draftSyncRecord(",
                          source)
            self.assertIn(
                "draftSyncAppliers.push(", source)
            self.assertIn(
                '"devon.draft.sync.ops.v1"', source)
            self.assertIn(
                '"devon.web.draft.v1"', source)
            self.assertIn(
                '"devon.console.draft.v1"', source)
            self.assertIn("not synced",
                          source.lower())
            self.assertIn("409", source)
            # No flush before the first sync
            # that reports the draft.
            self.assertIn(
                "draftSyncBase === undefined",
                source)
            # A synced draft never sends itself:
            # the applier touches no send path.
            start = source.index(
                "draftSyncAppliers.push(")
            body = source[start:start + 2200]
            self.assertNotIn("/console/message",
                             body)
            self.assertNotIn("requestSubmit", body)
        self.assertIn("d.composer_draft", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.composer_draft", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
