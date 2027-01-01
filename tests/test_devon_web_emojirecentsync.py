"""Devon web emoji-recents sync coherence.

Before: recent emoji lived in one browser's
localStorage only, under a different key in
each UI — a second device (or the other UI)
started its own recent row.
After: picks sync through Devon as catalog
emoji only, ride every transcript sync, go
via POST /console/emoji-recents in both UIs,
queue offline in the browser and flush when
Devon answers, and a first sync seeds an
empty synced list from the browser's picks
without a stale browser evicting another
device's recents. The server re-validates
against the picker catalog, so claimed names
or junk refuse and are never stored. Cap
sixteen, oldest evicted; clear-everywhere
keeps picks. Landed not live.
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
from unittest import mock

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
SECRET = "emoji-sync-secret"
FIRE = "\U0001F525"
HEART = "❤️"
PARTY = "\U0001F389"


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


class EmojiSyncHttpTests(unittest.TestCase):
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

    def _pick(self, adapter, emoji, **extra):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/emoji-recents",
            {"emoji": emoji, **extra},
            {"X-Console-Token": SECRET})

    def test_pick_syncs_newest_first_evicts(self):
        adapter = self._started()
        for emoji in (HEART, FIRE, HEART):
            status, raw = self._pick(adapter, emoji)
            self.assertEqual(status, 200, raw)
        # Most recent first, re-pick moved to the
        # front without duplicating, rides every
        # transcript sync at any cursor.
        self.assertEqual(
            adapter.transcript()["emoji_recents"],
            [HEART, FIRE])
        self.assertEqual(
            adapter.transcript(after=99)["emoji_recents"],
            [HEART, FIRE])
        # Re-picking the head is idempotent.
        status, raw = self._pick(adapter, HEART)
        self.assertTrue(
            json.loads(raw)["already_recent"])
        # A claimed name never rides along.
        status, raw = self._pick(
            adapter, PARTY, name="Forged name")
        self.assertEqual(status, 200, raw)
        self.assertNotIn("Forged", raw.decode())
        self.assertEqual(
            adapter.transcript()["emoji_recents"],
            [PARTY, HEART, FIRE])
        # Cap evicts the oldest, never the newest.
        with mock.patch.object(
                web_mod, "_MAX_EMOJI_RECENTS", 2):
            self._pick(adapter, FIRE)
            self._pick(adapter, HEART)
            self.assertEqual(
                adapter.transcript()["emoji_recents"],
                [HEART, FIRE])

    def test_invalid_refusals(self):
        adapter = self._started()
        for bad in ("fire", "junk", "", "🔥🔥",
                    "token:abc", 7, None, [FIRE]):
            status, raw = self._pick(adapter, bad)
            self.assertEqual(
                (status, json.loads(raw)["code"]),
                (400, "invalid_emoji_recent"), bad)
            self.assertNotIn("token:abc",
                             raw.decode())
        self.assertEqual(
            adapter.transcript()["emoji_recents"], [])
        status, _raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            "/console/emoji-recents",
            {"emoji": FIRE},
            {"X-Console-Token": "wrong"})
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["emoji_recents"], [])

    def test_persist_restart_and_clear_keeps(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, _raw = self._pick(adapter, FIRE)
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                again.transcript()["emoji_recents"],
                [FIRE])
            # Picks are not messages: clearing the
            # transcript everywhere keeps them.
            again.clear_transcript()
            self.assertEqual(
                again.transcript()["emoji_recents"],
                [FIRE])
            third = WebAdapter(
                host="127.0.0.1", port=0, token=SECRET,
                transcript_dir=tmp)
            self.assertEqual(
                third.transcript()["emoji_recents"],
                [FIRE])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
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
            "POST", "/console/emoji-recents",
            {"emoji": FIRE, "name": "Forged",
             "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["emoji_recents"],
                         [FIRE])
        self.assertNotIn("Forged", json.dumps(payload))
        # Non-catalog picks refuse through the
        # bridge too, un-echoed.
        status, payload = api.dispatch(
            "POST", "/console/emoji-recents",
            {"emoji": "secretwords"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_emoji_recent"))
        self.assertNotIn("secretwords",
                         json.dumps(payload))
        status, _payload = api.dispatch(
            "POST", "/console/emoji-recents",
            {"emoji": HEART}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["emoji_recents"],
            [FIRE])
        # Picks ride the bridge transcript read.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {},
            {"after": "0"}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["emoji_recents"],
                         [FIRE])


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class EmojiSyncLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "emoji"),
                  _extract(CONSOLE, "emoji")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {catalog: EMOJI_CATALOG," +
    " clean: cleanEmojiRecents," +
    " ops: cleanEmojiOps," +
    " apply: applyEmojiOps," +
    " seed: emojiSeedPlan," +
    " note: emojiRecentsNoteText};");
  const p = fn();
  const ops = p.ops([
    {emoji: "❤️"}, {emoji: "junk"},
    {emoji: "\u{1F525}"}, {emoji: "❤️"},
    "junk", {emoji: 7}, null]);
  return {
    catalog: p.catalog.map(e => e[0]),
    ops: ops,
    applied: p.apply(["❤️", "\u{1F525}"], ops),
    seedEmpty: p.seed([], ["\u{1F389}", "❤️",
      "\u{1F525}"]),
    seedAdopt: p.seed(["\u{1F525}"], ["❤️"]),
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
        # Server whitelist mirrors the catalog.
        self.assertEqual(set(web["catalog"]),
                         set(web_mod._EMOJI_CATALOG))
        # A repeat pick keeps only its last place.
        self.assertEqual(web["ops"], [
            {"emoji": FIRE}, {"emoji": HEART}])
        self.assertEqual(web["applied"],
                         [HEART, FIRE])
        # Seed queues local picks oldest first so
        # the latest ends first; a non-empty
        # synced list is adopted, never evicted
        # by a stale browser.
        self.assertEqual(web["seedEmpty"], [
            {"emoji": FIRE}, {"emoji": HEART},
            {"emoji": PARTY}])
        self.assertEqual(web["seedAdopt"], [])
        self.assertIn("synced through Devon",
                      web["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                '"/console/emoji-recents"', source)
            self.assertIn("emojiRecentsNoteSync(",
                          source)
            self.assertIn("emojiRecentsFlush()",
                          source)
            self.assertIn("emojiRecentsRecord(",
                          source)
            self.assertIn(
                '"devon.web.emoji.recents.ops.v1"',
                source)
            self.assertIn(
                '"devon.web.emoji.recent.v1"', source)
            self.assertIn(
                '"devon.console.emoji.recent.v1"',
                source)
            self.assertIn("Not synced yet", source)
            # Picks no longer write the legacy
            # per-UI key directly.
            self.assertNotIn(
                'setItem("devon.web.emoji.recent.v1"',
                source)
            self.assertNotIn(
                'setItem("devon.console.emoji.recent.v1"',
                source)
        self.assertIn("d.emoji_recents", JS)
        self.assertIn("fetchTranscriptPages(0)", JS)
        self.assertIn("d.emoji_recents", CONSOLE)
        self.assertIn("fetchTranscriptPages(0)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
