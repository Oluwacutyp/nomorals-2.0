"""Devon web duplicate media descriptor newest wins.

Consol69-72 healed duplicate snapshot, transcript
and pending rows (later/newer copy wins), but a
duplicate media descriptor still kept the first
copy everywhere: the server media-list cleaner,
the browser attachment list (panels, lightbox,
search, export) and copy-attachments all dropped
the later descriptor, so a stale name/caption/
kind blocked the honest one under the same id
forever -- and once ten descriptors filled the
cap, the honest duplicate behind the cap was
never even read.

After: duplicate descriptor ids keep the later
copy in place (first position, honest fields)
on the server and in both UIs, and the whole
list is read before the ten cap. Landed not
live.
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


SCRIPT = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
function desc(id, name, caption, kind) {
  return {id: id, kind: kind || "image",
    name: name, caption: caption,
    mime: "image/png"};
}
blocks.forEach(function (pair) {
  const p = new Function(pair[0] + pair[1] +
    "; return {copyAttachments: copyAttachments," +
    " entryAttachmentList: entryAttachmentList};")();
  const mode = process.argv[1];
  if (mode === "list") {
    // Later duplicate wins in place: honest
    // name/caption/kind, first position kept.
    const out = p.entryAttachmentList({
      role: "devon", text: "hi",
      attachments: [
        desc("m1", "stale.png", "stale words"),
        desc("m2", "two.png", "two"),
        desc("m1", "honest.png", "honest words",
          "document")]});
    assert.deepStrictEqual(
      out.map(function (d) { return d.id; }),
      ["m1", "m2"]);
    assert.strictEqual(out[0].name, "honest.png");
    assert.strictEqual(out[0].caption,
      "honest words");
    assert.strictEqual(out[0].kind, "document");
  } else if (mode === "cap") {
    // Ten descriptors fill the cap, then the
    // honest duplicate of the first arrives:
    // it must still replace the stale copy,
    // and an eleventh distinct id stays capped.
    const rows = [desc("m1", "stale.png", "stale")];
    for (let i = 2; i <= 10; i++)
      rows.push(desc("m" + i, i + ".png", "" + i));
    rows.push(desc("m1", "honest.png", "honest"));
    rows.push(desc("m11", "eleven.png", "11"));
    const entry = {role: "devon", text: "hi",
      attachments: rows};
    const out = p.entryAttachmentList(entry);
    assert.strictEqual(out.length, 10);
    assert.strictEqual(out[0].name, "honest.png");
    assert.strictEqual(out[0].caption, "honest");
    assert.strictEqual(
      out.some(function (d) {
        return d.id === "m11";
      }), false);
    const copied = p.copyAttachments(entry);
    assert.strictEqual(copied.length, 10);
    assert.strictEqual(copied[0].name,
      "honest.png");
    assert.strictEqual(copied[0].caption,
      "honest");
  } else if (mode === "copy") {
    // Copy carries the honest later caption,
    // never the stale first one; an edited
    // owner entry still mirrors its edited
    // words over the winning first caption.
    const out = p.copyAttachments({
      role: "devon", text: "hi",
      attachments: [
        desc("m1", "stale.png", "stale words"),
        desc("m1", "honest.png", "honest words")]});
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].caption,
      "honest words");
    const edited = p.entryAttachmentList({
      role: "you", edited: true,
      text: "edited words",
      attachments: [
        desc("m1", "stale.png", "stale words"),
        desc("m1", "honest.png", "honest words")]});
    assert.strictEqual(edited.length, 1);
    assert.strictEqual(edited[0].name,
      "honest.png");
    assert.strictEqual(edited[0].caption,
      "edited words");
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class DupMediaTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        for marker in ("message-copy",
                       "transcript-export"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker))
        blocks = [[_extract(JS, "message-copy"),
                   _extract(JS, "transcript-export")],
                  [_extract(CONSOLE, "message-copy"),
                   _extract(CONSOLE,
                            "transcript-export")]]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_server_later_duplicate_wins(self):
        def desc(mid, name, caption):
            return {"id": mid, "kind": "image",
                    "name": name, "caption": caption,
                    "mime": "image/png"}
        rows = [desc("m1", "stale.png", "stale")]
        rows += [desc("m%d" % i, "%d.png" % i, str(i))
                 for i in range(2, 11)]
        rows.append(desc("m1", "honest.png", "honest"))
        rows.append(desc("m11", "eleven.png", "11"))
        out = web_mod._clean_media_list(rows)
        self.assertEqual(len(out), 10)
        self.assertEqual(out[0]["name"], "honest.png")
        self.assertEqual(out[0]["caption"], "honest")
        self.assertNotIn("m11",
                         [d["id"] for d in out])

    def test_list_later_duplicate_wins(self):
        self._run("list")

    def test_cap_honest_duplicate_replaces(self):
        self._run("cap")

    def test_copy_later_duplicate_wins(self):
        self._run("copy")


if __name__ == "__main__":
    unittest.main()
