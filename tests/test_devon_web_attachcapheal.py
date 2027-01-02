"""Devon web attachment cap-before-clean order tails.

copyAttachments and entryAttachmentList sliced the
raw attachments list to ten before cleaning it:
ten junk / bad-id / duplicate rows filled the cap,
the honest attachment past the cut was evicted,
and cleaning then dropped the junk into an empty
list -- its caption could not be copied and the
descriptor vanished from export/panels in both
UIs. A junk attachments list also suppressed the
honest single-media fallback in copy, unlike the
entry list.

After: both clean the whole list (dedupe by id in
the entry list), cap the survivors at ten in the
same order, and copy falls back to media when no
attachment survives; honest over-cap still caps.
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
NAMES = ("message-copy", "transcript-export")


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
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {copyAttachments: copyAttachments," +
    " copyEntryText: copyEntryText," +
    " entryAttachmentList: entryAttachmentList};")();
  const junk = Array.from({length: 10}, () => null);
  const honest = {id: "honest1", kind: "image",
    name: "honest.png", caption: "honest caption",
    mime: "image/png"};
  const badId = Array.from({length: 10}, (_, i) =>
    ({id: "bad id " + i, kind: "image",
      name: "bad.png", caption: "bad",
      mime: "image/png"}));
  const dup = Array.from({length: 10}, () =>
    ({id: "dup1", kind: "image", name: "dup.png",
      caption: "dup caption", mime: "image/png"}));
  const mode = process.argv[1];
  if (mode === "junkcap") {
    for (const rows of [junk, badId]) {
      assert.deepStrictEqual(
        p.entryAttachmentList(
          {attachments: rows.concat([honest])})
          .map(a => a.id), ["honest1"]);
    }
    assert.deepStrictEqual(
      p.copyAttachments(
        {attachments: junk.concat([honest])})
        .map(a => a.caption), ["honest caption"]);
    assert.deepStrictEqual(
      p.copyEntryText({role: "devon", text: "",
        attachments: junk.concat([honest])}),
      {ok: true, text: "honest caption", note: ""});
    // Junk list never suppresses honest media.
    assert.deepStrictEqual(
      p.copyAttachments(
        {attachments: junk, media: honest})
        .map(a => a.caption), ["honest caption"]);
  } else if (mode === "dupcap") {
    assert.deepStrictEqual(
      p.entryAttachmentList(
        {attachments: dup.concat([honest])})
        .map(a => a.id), ["dup1", "honest1"]);
    const copied = p.copyEntryText(
      {role: "devon", text: "",
       attachments: dup.concat([honest])});
    assert.strictEqual(copied.ok, true);
    assert.ok(copied.text.indexOf(
      "honest caption") >= 0, copied.text);
  } else if (mode === "honestcap") {
    const many = Array.from({length: 12}, (_, i) =>
      ({id: "att" + i, kind: "image",
        name: "a" + i + ".png", caption: "cap" + i,
        mime: "image/png"}));
    assert.deepStrictEqual(
      p.entryAttachmentList({attachments: many})
        .map(a => a.id),
      many.slice(0, 10).map(a => a.id));
    assert.deepStrictEqual(
      p.copyAttachments({attachments: many})
        .map(a => a.caption),
      many.slice(0, 10).map(a => a.caption));
    // Junk among honest rows keeps survivor order.
    assert.deepStrictEqual(
      p.entryAttachmentList({attachments:
        [many[0], null, many[1], many[0], honest]})
        .map(a => a.id),
      ["att0", "att1", "honest1"]);
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class AttachCapHealTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        self.assertEqual(blocks[0], blocks[1])
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_junk_rows_do_not_evict_honest(self):
        self._run("junkcap")

    def test_duplicate_rows_do_not_evict_honest(self):
        self._run("dupcap")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")


if __name__ == "__main__":
    unittest.main()
