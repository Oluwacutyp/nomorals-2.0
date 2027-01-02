"""Devon web single-op sync poison guard.

Consol79/80 healed the multi-op queues, but
the merged single ops -- read state, composer
draft, current place -- still kept a
terminally refused op forever. The server
refuses a read seq past the latest synced
message, a draft quote naming a message that
does not exist yet or a pending send, and a
current-place hash naming the same (400
invalid_read_seq / invalid_draft /
invalid_current_place): identities the
browser cleaners cannot judge. The flushes
kept the op and named Devon unreachable, so
an honest read advance merged under a future
seq never synced (and the future seq, applied
locally and written to the legacy read keys,
cleared unread forever), a quoted draft never
reached another device, and the current
place never showed as Elsewhere.

After: a pure terminal-refusal helper per op
names the deterministic refusal; the flush
drops such an op, names the server's words,
and moves on (the draft words stay in this
composer, the place stays this tab's, the
legacy read keys heal back to the synced
seq). Transient failures still keep the op.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class SingleOpsPoisonTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def _terminal(self, marker, fn_name, code):
        blocks = [_extract(source, marker)
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const name = %s;
const code = %s;
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return (typeof " + name +
    " === 'function' ? " + name +
    " : null);");
  const terminal = fn();
  return {
    invalid: terminal
      ? terminal(400, code) : null,
    transient: terminal ? [
      terminal(500, code),
      terminal(0, ""),
      terminal(409, code),
      terminal(403, code),
      terminal(400, "something_else")]
      : null
  };
});
process.stdout.write(JSON.stringify(out));
""" % (json.dumps(fn_name), json.dumps(code))
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        self.assertTrue(web["invalid"])
        self.assertEqual(web["transient"],
                         [False] * 5)

    def test_read_terminal_refusal_both_uis(self):
        self._terminal("readsync",
                       "readOpTerminalRefusal",
                       "invalid_read_seq")

    def test_draft_terminal_refusal_both_uis(self):
        self._terminal("draftsync",
                       "draftOpTerminalRefusal",
                       "invalid_draft")

    def test_place_terminal_refusal_both_uis(self):
        self._terminal("placevisibility",
                       "placeOpTerminalRefusal",
                       "invalid_current_place")

    def test_read_legacy_heal_both_uis(self):
        blocks = [_extract(source, "readsync")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return (typeof readSeqLegacyHeal" +
    " === 'function' ? readSeqLegacyHeal" +
    " : null);");
  const heal = fn();
  return heal ? [
    heal(999, 10),
    heal(5, 10),
    heal(10, 10),
    heal(999, null),
    heal("junk", 10),
    heal(999, "junk")]
    : null;
});
process.stdout.write(JSON.stringify(out));
"""
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        self.assertEqual(
            web, [10, None, None, 0, None, 0])

    def test_flushes_drop_terminal_ops_both_uis(self):
        for source in (JS, CONSOLE):
            for fn_name in (
                    "readOpTerminalRefusal",
                    "draftOpTerminalRefusal",
                    "placeOpTerminalRefusal"):
                self.assertTrue(
                    re.search(
                        fn_name + r"\(\s*"
                        r"err\.status, code\)",
                        source),
                    fn_name + " flush drops "
                    "terminal ops")

    def test_pure_blocks_identical(self):
        for marker in ("readsync", "draftsync",
                       "placevisibility"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)


if __name__ == "__main__":
    unittest.main()
