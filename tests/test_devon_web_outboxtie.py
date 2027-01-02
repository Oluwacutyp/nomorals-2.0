"""Devon web outbox attempts-tie parity.

Before: duplicate outbox rows with equal
attempts kept the first copy even when the
later row was queued newer (or at the same
millisecond), so a stale payload/preview
first in the list blocked the honest later
row in both UIs; the server synced-outbox
loader tied the same way.

After: equal attempts lets a present,
not-older queued_ts later row win; higher
attempts still wins (backoff never resets),
and a missing-time later row does not
displace the first. Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
Q = 1700000000000


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class OutboxTieTests(unittest.TestCase):
    def test_equal_attempts_newer_queued_wins(self):
        blocks = [
            _extract(s, "reply-quote") + "\n" +
            _extract(s, "outbox") + "\n" +
            _extract(s, "outboxsync")
            for s in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const Q = 1700000000000;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {local: cleanOutbox," +
    " synced: cleanSyncedOutbox};")();
  const local = p.local([
    {client_id: "ob1", attempts: 2, queued_ts: Q,
     payload: {text: "stale"}},
    {client_id: "ob1", attempts: 2,
     queued_ts: Q + 5000,
     payload: {text: "fresh"}}])[0];
  const localTie = p.local([
    {client_id: "ob1", attempts: 2, queued_ts: Q,
     payload: {text: "stale"}},
    {client_id: "ob1", attempts: 2, queued_ts: Q,
     payload: {text: "fresh"}}])[0];
  const localBackoff = p.local([
    {client_id: "ob1", attempts: 5, queued_ts: Q,
     payload: {text: "retried"}},
    {client_id: "ob1", attempts: 2,
     queued_ts: Q + 5000,
     payload: {text: "reset"}}])[0];
  const localNoTime = p.local([
    {client_id: "ob1", attempts: 2, queued_ts: Q,
     payload: {text: "first"}},
    {client_id: "ob1", attempts: 2,
     payload: {text: "timeless"}}])[0];
  const synced = p.synced([
    {client_id: "ob2", preview: "stale",
     attempts: 1, queued_ts: Q},
    {client_id: "ob2", preview: "fresh",
     attempts: 1, queued_ts: Q + 5000}])[0];
  return [local.payload.text, localTie.payload.text,
          localBackoff.payload.text,
          localNoTime.payload.text, synced.preview];
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        for ui in json.loads(result.stdout):
            self.assertEqual(
                ui, ["fresh", "fresh", "retried",
                     "first", "fresh"])

    def test_server_synced_outbox_tie(self):
        rows = web_mod._clean_synced_outbox([
            {"client_id": "ob2", "preview": "stale",
             "attempts": 1, "queued_ts": Q},
            {"client_id": "ob2", "preview": "fresh",
             "attempts": 1, "queued_ts": Q + 5000}])
        self.assertEqual(rows[0]["preview"], "fresh")
        rows = web_mod._clean_synced_outbox([
            {"client_id": "ob2", "preview": "retried",
             "attempts": 5, "queued_ts": Q},
            {"client_id": "ob2", "preview": "reset",
             "attempts": 1, "queued_ts": Q + 5000}])
        self.assertEqual(rows[0]["preview"], "retried")
