"""Devon web ops-queue poison guard.

The outbox and undelivered sync queues flush
one op at a time from the head. The flush
dropped an op only on three 409 codes each,
but the server terminally refuses more:
outbox register/cancel can 409
send_id_entry, send_id_reserved,
undelivered_resolved or undelivered_exists,
undelivered resolve can 409
undelivered_not_failed, register can 409
outbox_exists / send_id_*, and either can
400 invalid_* (e.g. an undelivered register
quoting a future entry). A refused op stayed
at the head forever, retried on every flush,
and every honest op behind it never reached
Devon. Stored ops naming the entry
namespace (t-<seq>) also survived the op
cleaners, though every other send-id
cleaner refuses them.

After: the op cleaners refuse entry-
namespace ids, and a pure terminal-refusal
helper per queue names every deterministic
server refusal; the flush drops such an op
(naming the server's words) and moves on.
Transient failures still keep the op.
Landed not live.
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

OUTBOX_TERMINAL = (
    "outbox_already_delivered", "outbox_cancelled",
    "outbox_limit", "undelivered_exists",
    "undelivered_resolved", "send_id_entry",
    "send_id_reserved")
UNDELIVERED_TERMINAL = (
    "undelivered_resolved",
    "undelivered_already_delivered",
    "undelivered_limit", "undelivered_not_failed",
    "outbox_exists", "send_id_entry",
    "send_id_reserved")


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class OpsPoisonTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_outbox_ops_poison_both_uis(self):
        blocks = [
            _extract(source, "reply-quote") + "\n" +
            _extract(source, "outbox") + "\n" +
            _extract(source, "outbox-panel") + "\n" +
            _extract(source, "outboxsync")
            for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const codes = %s;
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {ops: cleanOutboxOps," +
    " queue: outboxOpsQueue," +
    " terminal: (typeof" +
    " outboxOpTerminalRefusal === 'function'" +
    " ? outboxOpTerminalRefusal : null)};");
  const p = fn();
  return {
    stored: p.ops([
      {action: "cancel", client_id: "t-999"},
      {action: "remove", client_id: "t-1"},
      {action: "ack", client_id: "t-42"},
      {action: "cancel", client_id: "c-1"}])
      .map(function (o) {
        return o.action + ":" + o.client_id; }),
    queued: p.queue([], {action: "cancel",
      client_id: "t-999"}),
    terminal: p.terminal ? codes.map(
      function (c) {
        return p.terminal(409, c); }) : null,
    invalid: p.terminal
      ? p.terminal(400, "invalid_outbox") : null,
    transient: p.terminal ? [
      p.terminal(500, "outbox_cancelled"),
      p.terminal(0, ""),
      p.terminal(409, "something_new"),
      p.terminal(403, "invalid_outbox")] : null
  };
});
process.stdout.write(JSON.stringify(out));
""" % json.dumps(list(OUTBOX_TERMINAL))
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        # Entry-namespace ops never queue; the
        # honest cancel behind them survives.
        self.assertEqual(web["stored"], ["cancel:c-1"])
        self.assertEqual(web["queued"], [])
        self.assertEqual(
            web["terminal"],
            [True] * len(OUTBOX_TERMINAL))
        self.assertTrue(web["invalid"])
        self.assertEqual(web["transient"],
                         [False, False, False, False])

    def test_undelivered_ops_poison_both_uis(self):
        blocks = [
            _extract(source, "undelivered-panel")
            for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const codes = %s;
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {ops: cleanUndeliveredOps," +
    " queue: undeliveredOpsQueue," +
    " terminal: (typeof" +
    " undeliveredOpTerminalRefusal ===" +
    " 'function'" +
    " ? undeliveredOpTerminalRefusal : null)};");
  const p = fn();
  return {
    stored: p.ops([
      {action: "resolve", client_id: "t-999"},
      {action: "ack", client_id: "t-1"},
      {action: "resolve", client_id: "c-1"}])
      .map(function (o) {
        return o.action + ":" + o.client_id; }),
    queued: p.queue([], {action: "resolve",
      client_id: "t-999"}),
    terminal: p.terminal ? codes.map(
      function (c) {
        return p.terminal(409, c); }) : null,
    invalid: p.terminal
      ? p.terminal(400, "invalid_undelivered")
      : null,
    transient: p.terminal ? [
      p.terminal(500, "undelivered_resolved"),
      p.terminal(0, ""),
      p.terminal(409, "something_new"),
      p.terminal(403, "invalid_undelivered")]
      : null
  };
});
process.stdout.write(JSON.stringify(out));
""" % json.dumps(list(UNDELIVERED_TERMINAL))
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        self.assertEqual(web["stored"],
                         ["resolve:c-1"])
        self.assertEqual(web["queued"], [])
        self.assertEqual(
            web["terminal"],
            [True] * len(UNDELIVERED_TERMINAL))
        self.assertTrue(web["invalid"])
        self.assertEqual(web["transient"],
                         [False, False, False, False])

    def test_flush_drops_terminal_ops_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue(
                re.search(
                    r"outboxOpTerminalRefusal\(\s*"
                    r"err\.status, code\)", source),
                "outbox flush drops terminal ops")
            self.assertTrue(
                re.search(
                    r"undeliveredOpTerminalRefusal"
                    r"\(\s*err\.status, code\)",
                    source),
                "undelivered flush drops "
                "terminal ops")

    def test_pure_blocks_identical(self):
        for marker in ("outboxsync",
                       "undelivered-panel"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)


if __name__ == "__main__":
    unittest.main()
