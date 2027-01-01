"""Devon web transcript reactions.

Before: no way to react to a message in either web UI. After:
any synced entry (yours or Devon's) carries the owner seat's
one reaction from a bounded emoji set — same emoji toggles
off, another replaces — held server-side and riding every
transcript sync across devices. Forged ids and emoji outside
the set refuse; deleted entries cannot be newly reacted to
(deleting clears its reaction); clear-everywhere wipes
reactions, a this-browser clear hides them under its floor.
Devon receives the Telegram group-reaction service shape
(meta.service == "reaction") on a real change only.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import types
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SECRET = "console-test-" + "token"


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class ReactionHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)
        self.seen = []

        def handler(message):
            self.seen.append(message)
            if (message.meta or {}).get("service"):
                return
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, path, body, token=SECRET):
        return _http("POST",
                     f"http://127.0.0.1:{adapter.port}{path}",
                     body, {"X-Console-Token": token})

    def _send(self, adapter, text, **extra):
        status, raw = self._post(
            adapter, "/console/message",
            {"text": text, "session_id": "tab-1", **extra})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def _react(self, adapter, entry_id, emoji, **extra):
        return self._post(adapter, "/console/transcript/react",
                          {"id": entry_id, "emoji": emoji,
                           **extra})

    def _reactions(self, adapter):
        return {r["id"]: r["emoji"]
                for r in adapter.transcript()["reactions"]}

    def test_react_both_roles_sync_toggle_replace(self):
        adapter = self._started()
        self._send(adapter, "nice work")
        # t-1 is yours, t-2 is Devon's reply — both reactable.
        status, raw = self._react(adapter, "t-1", "👍")
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw)["emoji"], "👍")
        status, raw = self._react(adapter, "t-2", "❤️")
        self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter),
                         {"t-1": "👍", "t-2": "❤️"})
        # A device syncing from any cursor still gets reactions.
        self.assertEqual(
            adapter.transcript(after=99)["reactions"],
            adapter.transcript()["reactions"])
        # Replace: another emoji swaps the one reaction.
        status, raw = self._react(adapter, "t-1", "🔥")
        self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter)["t-1"], "🔥")
        # Toggle: same emoji again clears it.
        status, raw = self._react(adapter, "t-1", "🔥")
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw)["emoji"], "")
        self.assertNotIn("t-1", self._reactions(adapter))
        # Empty emoji clears; clearing again is idempotent.
        status, raw = self._react(adapter, "t-2", "")
        self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter), {})
        status, raw = self._react(adapter, "t-2", "")
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_cleared"])

    def test_runtime_sees_reaction_service_shape(self):
        adapter = self._started()
        self._send(adapter, "look at this")
        self.seen.clear()
        self._react(adapter, "t-2", "🎉")
        self.assertEqual(len(self.seen), 1)
        msg = self.seen[0]
        self.assertEqual(msg.meta["service"], "reaction")
        self.assertEqual(msg.meta["reaction_new"], ["🎉"])
        self.assertEqual(msg.meta["reaction_old"], [])
        self.assertEqual(msg.meta["reacted_message_id"], "t-2")
        self.assertEqual(msg.meta["reacted_role"], "devon")
        self.assertEqual(msg.text, "")
        # Replace carries old + new; toggle-off carries old only.
        self._react(adapter, "t-2", "👀")
        self.assertEqual(self.seen[-1].meta["reaction_new"],
                         ["👀"])
        self.assertEqual(self.seen[-1].meta["reaction_old"],
                         ["🎉"])
        self._react(adapter, "t-2", "👀")
        self.assertEqual(self.seen[-1].meta["reaction_new"], [])
        self.assertEqual(self.seen[-1].meta["reaction_old"],
                         ["👀"])
        # Idempotent no-change delivers nothing (no spam).
        count = len(self.seen)
        self._react(adapter, "t-2", "")
        self.assertEqual(len(self.seen), count)
        # Reactions never enter the transcript as entries.
        texts = [e["text"]
                 for e in adapter.transcript()["entries"]]
        self.assertEqual(texts, ["look at this",
                                 "reply to look at this"])

    def test_forged_invalid_deleted_and_cap_refusals(self):
        adapter = self._started()
        self._send(adapter, "one")
        self._send(adapter, "two")
        # Forged id refuses, nothing reacted.
        status, raw = self._react(adapter, "t-999", "👍")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (404, "entry_unknown"))
        status, raw = self._react(adapter, "t-999", "")
        self.assertEqual(status, 404)
        # Bad id / emoji outside the set / non-string / bad token.
        status, raw = self._react(adapter, "bad id!", "👍")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_entry_id"))
        for bad in ("🦄", "👍👍", "like", "<script>"):
            status, raw = self._react(adapter, "t-1", bad)
            self.assertEqual((status, json.loads(raw)["code"]),
                             (400, "invalid_emoji"), bad)
        status, raw = self._post(
            adapter, "/console/transcript/react",
            {"id": "t-1", "emoji": 7})
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_emoji"))
        status, _raw = self._post(
            adapter, "/console/transcript/react",
            {"id": "t-1", "emoji": "👍"}, token="wrong-" + "token")
        self.assertEqual(status, 403)
        self.assertEqual(self._reactions(adapter), {})
        # Client-claimed words/identity never ride along.
        status, raw = self._react(
            adapter, "t-1", "👍", text="forged", role="devon",
            person_id="forged")
        self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter), {"t-1": "👍"})
        # Deleted entry cannot be newly reacted to, and deleting
        # an entry clears its reaction.
        self._react(adapter, "t-3", "😂")
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-3"})
        self.assertNotIn("t-3", self._reactions(adapter))
        status, raw = self._react(adapter, "t-3", "👍")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "entry_deleted"))
        # Cap refusal names the bound, evicts nothing; replacing
        # an existing reaction still works at the cap.
        with mock.patch.object(web_mod, "_MAX_REACTIONS", 1):
            status, raw = self._react(adapter, "t-2", "👍")
            self.assertEqual((status, json.loads(raw)["code"]),
                             (409, "reaction_limit_reached"))
            self.assertIn("at most 1", json.loads(raw)["error"])
            status, raw = self._react(adapter, "t-1", "🔥")
            self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter), {"t-1": "🔥"})

    def test_aged_out_reaction_rides_and_clears(self):
        adapter = self._started()
        self._send(adapter, "keep me")
        self._react(adapter, "t-1", "🤔")
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 4):
            for i in range(4):
                self._send(adapter, f"filler {i}")
        ids = [e["id"] for e in adapter.transcript()["entries"]]
        self.assertNotIn("t-1", ids)
        # Reaction still rides (id + emoji + seq, no words) so a
        # device that kept the entry renders it.
        reactions = adapter.transcript()["reactions"]
        self.assertEqual(
            [(r["id"], r["emoji"], r["seq"]) for r in reactions],
            [("t-1", "🤔", 1)])
        # Clearing an aged-out reaction still works; placing a
        # new one on the aged-out id refuses honestly.
        status, raw = self._react(adapter, "t-1", "🔥")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (404, "entry_unknown"))
        self.assertEqual(self._reactions(adapter), {"t-1": "🤔"})
        status, raw = self._react(adapter, "t-1", "")
        self.assertEqual(status, 200, raw)
        self.assertEqual(self._reactions(adapter), {})

    def test_persistence_restart_and_clear_wipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            self._send(adapter, "survive restart")
            self._react(adapter, "t-2", "❤️")
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            self.assertEqual(
                {r["id"]: r["emoji"]
                 for r in again.transcript()["reactions"]},
                {"t-2": "❤️"})
            again.clear_transcript()
            self.assertEqual(again.transcript()["reactions"], [])
            third = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            self.assertEqual(third.transcript()["reactions"], [])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET)
        self.assertTrue(adapter.start(
            lambda m: None if (m.meta or {}).get("service")
            else adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="api-" + "token",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/transcript/react",
            {"id": "t-1", "emoji": "👍", "text": "forged",
             "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["emoji"], "👍")
        status, payload = api.dispatch(
            "POST", "/console/transcript/react",
            {"id": "t-1", "emoji": "🦄"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_emoji"))
        status, _payload = api.dispatch(
            "POST", "/console/transcript/react",
            {"id": "t-1", "emoji": ""}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            {r["id"]: r["emoji"]
             for r in adapter.transcript()["reactions"]},
            {"t-1": "👍"})
        # Reactions ride the bridge transcript read too.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            {r["id"]: r["emoji"] for r in payload["reactions"]},
            {"t-1": "👍"})


class UiLogicTests(unittest.TestCase):
    def _extract(self, source, marker):
        m = re.search(
            r"/\* " + marker + r":start.*?/\* " + marker +
            r":end \*/", source, re.S)
        self.assertIsNotNone(m, marker)
        return m.group(0)

    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = self._extract(JS, "reactions")
        block_con = self._extract(web_mod._CONSOLE_PAGE,
                                  "reactions")
        self.assertEqual(block_app, block_con)
        script = block_app + """
const assert = require("assert");
assert.strictEqual(REACTION_EMOJIS.length, 8);
assert.strictEqual(canReactEntry({id:"t-1",role:"devon"}), true);
assert.strictEqual(canReactEntry({id:"t-1",deleted:true}), false);
assert.strictEqual(
  canReactEntry({id:"t-1",undelivered:true}), false);
assert.strictEqual(canReactEntry({role:"you"}), false);
let reactions = cleanReactions([
  {id:"t-1",emoji:"👍",seq:1},
  {id:"t-1",emoji:"🔥",seq:1},
  {id:"t-2",emoji:"🦄",seq:2},
  {id:"bad id!",emoji:"👍"},
  {id:"t-3",emoji:"❤️",seq:3},
  "junk",
]);
assert.deepStrictEqual(reactions.map(r => r.id), ["t-1","t-3"]);
assert.strictEqual(reactionFor(reactions, "t-1"), "👍");
assert.strictEqual(reactionFor(reactions, "t-9"), "");
assert.strictEqual(nextReaction("", "👍"), "👍");
assert.strictEqual(nextReaction("👍", "👍"), "");
assert.strictEqual(nextReaction("👍", "🔥"), "🔥");
assert.strictEqual(nextReaction("👍", "🦄"), "👍");
assert.deepStrictEqual(
  visibleReactions(reactions, 1).map(r => r.id), ["t-3"]);
assert.deepStrictEqual(
  visibleReactions(reactions, 0).map(r => r.id),
  ["t-1","t-3"]);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("/console/transcript/react", source)
            self.assertIn("reactionBar(", source)
            self.assertIn("visibleReactions(", source)
            self.assertIn("canReactEntry", source)
            self.assertIn("refreshReactions()", source)
            self.assertIn("data-react-id", source)
        self.assertIn("chat-react-bar", JS)
        self.assertIn("chat-react-on",
                      (ROOT / "web/vercel/styles.css").read_text())
        self.assertIn("reactbar", web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
