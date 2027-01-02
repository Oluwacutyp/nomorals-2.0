"""Devon web place-ops queue poison guard.

The favourites and recents sync queues flush
one op at a time from the head. The server
terminally refuses a pin or visit naming a
message that does not exist yet or a pending
send (400 invalid_favourite / invalid_recent:
the place-identity squat refusal), but the
favourites flush dropped an op only on
409-full and the recents flush dropped
nothing. A refused op stayed at the head
forever, retried on every flush, and every
honest unpin, visit or clear behind it never
reached Devon -- undoing consol75's promise
that a real unpin is never lost.

After: a pure terminal-refusal helper per
queue names the deterministic server refusal;
the flush drops such an op (a refused pin
stays local-only, like a full-list pin,
naming the server's words) and moves on.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class PlaceOpsPoisonTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_favourite_terminal_refusal_both_uis(self):
        blocks = [_extract(source, "favourites")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {terminal: (typeof" +
    " favouriteOpTerminalRefusal ===" +
    " 'function' ?" +
    " favouriteOpTerminalRefusal : null)};");
  const p = fn();
  return {
    invalid: p.terminal
      ? p.terminal(400, "invalid_favourite")
      : null,
    transient: p.terminal ? [
      p.terminal(500, "invalid_favourite"),
      p.terminal(0, ""),
      p.terminal(409,
        "favourites_limit_reached"),
      p.terminal(403, "invalid_favourite"),
      p.terminal(400, "invalid_recent")]
      : null
  };
});
process.stdout.write(JSON.stringify(out));
"""
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        self.assertTrue(web["invalid"])
        self.assertEqual(web["transient"],
                         [False] * 5)

    def test_recent_terminal_refusal_both_uis(self):
        blocks = [_extract(source, "recents")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {terminal: (typeof" +
    " recentOpTerminalRefusal ===" +
    " 'function' ?" +
    " recentOpTerminalRefusal : null)};");
  const p = fn();
  return {
    invalid: p.terminal
      ? p.terminal(400, "invalid_recent")
      : null,
    transient: p.terminal ? [
      p.terminal(500, "invalid_recent"),
      p.terminal(0, ""),
      p.terminal(409, "something_new"),
      p.terminal(403, "invalid_recent"),
      p.terminal(400, "invalid_favourite")]
      : null
  };
});
process.stdout.write(JSON.stringify(out));
"""
        web, console = self._run(script, blocks)
        self.assertEqual(web, console)
        self.assertTrue(web["invalid"])
        self.assertEqual(web["transient"],
                         [False] * 5)

    def test_flush_drops_terminal_ops_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue(
                re.search(
                    r"favouriteOpTerminalRefusal\(\s*"
                    r"err\.status, code\)", source),
                "favourites flush drops "
                "terminal ops")
            self.assertTrue(
                re.search(
                    r"recentOpTerminalRefusal\(\s*"
                    r"err\.status, code\)", source),
                "recents flush drops "
                "terminal ops")

    def test_pure_blocks_identical(self):
        for marker in ("favourites", "recents"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)


if __name__ == "__main__":
    unittest.main()
