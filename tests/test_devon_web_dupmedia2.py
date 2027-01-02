"""Devon web live-arrival duplicate media descriptor.

Consol74 healed duplicate descriptors in the server
media-list cleaner, the browser attachment list and
copy-attachments (later copy wins in place, whole
list read before the ten cap), but the embedded
console's live-arrival cleanMediaList still kept
the first copy and stopped reading at ten: a stale
name/caption/kind blocked the honest descriptor
under the same id when media arrived live, and an
honest duplicate behind ten distinct descriptors
was never read, so the rendered row and its saved
transcript copy kept the stale words.

After: cleanMediaList keeps the later duplicate
in place and reads the whole list before the ten
cap, like every other descriptor consumer.
Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

CONSOLE = web_mod._CONSOLE_PAGE

SCRIPT = r"""
const block = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
const p = new Function(block +
  "; return {cleanMediaList: cleanMediaList};")();
function desc(id, name, caption, kind) {
  return {id: id, kind: kind || "image",
    name: name, caption: caption,
    mime: "image/png"};
}
const mode = process.argv[1];
if (mode === "later") {
  const out = p.cleanMediaList([
    desc("m1", "stale.png", "stale words"),
    desc("m2", "two.png", "two"),
    desc("m1", "honest.png", "honest words",
      "document")]);
  assert.deepStrictEqual(
    out.map(function (d) { return d.id; }),
    ["m1", "m2"]);
  assert.strictEqual(out[0].name, "honest.png");
  assert.strictEqual(out[0].caption,
    "honest words");
  assert.strictEqual(out[0].kind, "document");
} else if (mode === "cap") {
  const rows = [desc("m1", "stale.png", "stale")];
  for (let i = 2; i <= 10; i++) {
    rows.push(desc("m" + i, "a" + i + ".png",
      "c" + i));
  }
  rows.push(desc("m1", "honest.png", "honest"));
  rows.push(desc("m11", "eleven.png", "eleven"));
  const out = p.cleanMediaList(rows);
  assert.strictEqual(out.length, 10);
  assert.strictEqual(out[0].name, "honest.png");
  assert.strictEqual(out[0].caption, "honest");
  assert.ok(!out.some(function (d) {
    return d.id === "m11";
  }));
} else if (mode === "junk") {
  const junk = Array.from({length: 10}, () => null);
  const honest = desc("honest1", "h.png", "honest");
  assert.deepStrictEqual(
    p.cleanMediaList(junk.concat([honest]))
      .map(function (d) { return d.id; }),
    ["honest1"]);
  const many = Array.from({length: 12}, (_, i) =>
    desc("att" + i, "a" + i + ".png", "c" + i));
  assert.deepStrictEqual(
    p.cleanMediaList(many).map(function (d) {
      return d.id;
    }),
    many.slice(0, 10).map(function (d) {
      return d.id;
    }));
} else if (mode === "proto") {
  // Prototype names are valid descriptor ids:
  // "constructor" must not read as already seen,
  // and a "__proto__" duplicate must collapse.
  const out = p.cleanMediaList([
    desc("constructor", "stale.png", "stale"),
    desc("__proto__", "stale2.png", "stale2"),
    desc("constructor", "honest.png", "honest"),
    desc("__proto__", "honest2.png", "honest2")]);
  assert.deepStrictEqual(
    out.map(function (d) { return d.id; }),
    ["constructor", "__proto__"]);
  assert.strictEqual(out[0].name, "honest.png");
  assert.strictEqual(out[1].name, "honest2.png");
} else {
  throw new Error("bad mode " + mode);
}
console.log("ok");
"""


class DupMedia2Tests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(
            r"function cleanMedia\(m\)\{.*?"
            r"function cleanMediaList\(raw\)\{.*?\}\n",
            CONSOLE, re.S)
        self.assertTrue(match)
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(match.group(0)),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_later_duplicate_wins_in_place(self):
        self._run("later")

    def test_honest_duplicate_behind_cap_read(self):
        self._run("cap")

    def test_junk_and_honest_cap_unchanged(self):
        self._run("junk")

    def test_prototype_name_ids_kept(self):
        self._run("proto")


if __name__ == "__main__":
    unittest.main()
