"""Devon web attachment cap-before-clean tails, part 2.

Consol62 healed copyAttachments/entryAttachmentList,
but the remaining attachment consumers still sliced
the raw list to ten before cleaning: cleanSendingFiles
dropped the honest lost-file descriptor behind ten
junk rows, undeliveredMetadata synced ten fake "file"
descriptors instead of the honest one (and a junk
list suppressed the media/lost-files fallback),
panelCacheLiveIds never saw the honest attachment id
so its cached panel was pruned, the links/code panels
never searched the honest caption, and the embedded
console's cleanMediaList rendered "media unavailable"
for an honest attachment behind junk/duplicate rows.

After: every consumer cleans (and dedupes by valid
id where ids ride) the whole list and caps the
survivors at ten in the same order; honest over-cap
rows still cap. Landed not live.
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
NAMES = ("timestamps", "sending-recovery",
         "undelivered-panel", "links-panel",
         "code-render", "code-panel", "rich-render",
         "panelcache")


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
    "; return {cleanSendingFiles: cleanSendingFiles," +
    " undeliveredMetadata: undeliveredMetadata," +
    " panelCacheLiveIds: panelCacheLiveIds," +
    " panelCachePlan: panelCachePlan," +
    " buildLinksPanel: buildLinksPanel," +
    " buildCodePanel: buildCodePanel};")();
  const junk = Array.from({length: 10}, () => null);
  const honestFile = {name: "honest.pdf",
    mime: "application/pdf", voice: false};
  const honest = {id: "honest1", kind: "document",
    name: "honest.pdf",
    caption: "see https://example.com/honest\n" +
      "```sh\necho honest\n```",
    mime: "application/pdf"};
  const badId = Array.from({length: 10}, (_, i) =>
    ({id: "bad id " + i, name: "bad.pdf",
      caption: "bad"}));
  const dup = Array.from({length: 10}, () =>
    ({id: "dup1", name: "dup.pdf", caption: "dup"}));
  const entry = {role: "you", text: "hi", seq: 5,
    attachments: junk.concat([honest])};
  const mode = process.argv[1];
  if (mode === "junkcap") {
    assert.deepStrictEqual(
      p.cleanSendingFiles(junk.concat([honestFile])),
      [honestFile]);
    const meta = p.undeliveredMetadata(
      {role: "you", text: "lost", undelivered: true,
       client_id: "cid12345",
       attachments: junk.concat([honest]),
       lost_files: junk.concat([honestFile])},
      "device1234");
    assert.deepStrictEqual(meta.attachments,
      [honestFile]);
    // Junk list never suppresses media/lost fallback.
    const meta2 = p.undeliveredMetadata(
      {role: "you", text: "lost", undelivered: true,
       client_id: "cid12345", attachments: junk,
       media: honest,
       lost_files: [honestFile]}, "device1234");
    assert.deepStrictEqual(
      meta2.attachments.map(a => a.name),
      ["honest.pdf"]);
    const meta3 = p.undeliveredMetadata(
      {role: "you", text: "lost", undelivered: true,
       client_id: "cid12345", attachments: junk,
       lost_files: junk.concat([honestFile])},
      "device1234");
    assert.deepStrictEqual(meta3.attachments,
      [honestFile]);
    for (const rows of [junk, badId, dup]) {
      const e = {role: "you", seq: 5,
        attachments: rows.concat([honest])};
      assert.strictEqual(
        p.panelCacheLiveIds([e], 0).honest1, true);
      assert.deepStrictEqual(
        p.panelCachePlan(["honest1"], [e], 0).keep,
        ["honest1"]);
    }
    const links = p.buildLinksPanel(
      [entry], 0, "", "", null);
    assert.strictEqual(links.total, 1);
    assert.strictEqual(links.items[0].href,
      "https://example.com/honest");
    const code = p.buildCodePanel([entry], 0, "", "");
    assert.strictEqual(code.total, 1);
    assert.ok(code.items[0].code
      .indexOf("echo honest") >= 0);
  } else if (mode === "dupcap") {
    const e = {role: "you", text: "hi", seq: 5,
      attachments: dup.concat([honest])};
    assert.strictEqual(
      p.buildLinksPanel([e], 0, "", "", null).total, 1);
    assert.strictEqual(
      p.buildCodePanel([e], 0, "", "").total, 1);
    assert.deepStrictEqual(
      Object.keys(p.panelCacheLiveIds([e], 0)).sort(),
      ["dup1", "honest1"]);
  } else if (mode === "honestcap") {
    const manyFiles = Array.from({length: 12},
      (_, i) => ({name: "f" + i + ".pdf",
        mime: "application/pdf", voice: false}));
    assert.deepStrictEqual(
      p.cleanSendingFiles(manyFiles)
        .map(f => f.name),
      manyFiles.slice(0, 10).map(f => f.name));
    const many = Array.from({length: 12}, (_, i) =>
      ({id: "att" + i, name: "a" + i + ".pdf",
        caption: "https://example.com/" + i +
          "\n```sh\necho " + i + "\n```"}));
    assert.deepStrictEqual(
      Object.keys(p.panelCacheLiveIds(
        [{role: "you", seq: 5, attachments: many}], 0))
        .sort(),
      many.slice(0, 10).map(a => a.id).sort());
    const e = {role: "you", text: "", seq: 5,
      attachments: many};
    assert.strictEqual(
      p.buildLinksPanel([e], 0, "", "", null).total,
      10);
    assert.strictEqual(
      p.buildCodePanel([e], 0, "", "").total, 10);
    const meta = p.undeliveredMetadata(
      {role: "you", text: "lost", undelivered: true,
       client_id: "cid12345", attachments: many},
      "device1234");
    assert.deepStrictEqual(
      meta.attachments.map(a => a.name),
      many.slice(0, 10).map(a => a.name));
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""

MEDIA_SCRIPT = r"""
const block = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
const p = new Function(block +
  "; return {cleanMediaList: cleanMediaList};")();
const junk = Array.from({length: 10}, () => null);
const honest = {id: "honest1", kind: "image",
  name: "h.png", caption: "honest",
  mime: "image/png"};
const dup = Array.from({length: 10}, () =>
  ({id: "dup1", kind: "image", name: "d.png",
    caption: "dup", mime: "image/png"}));
const many = Array.from({length: 12}, (_, i) =>
  ({id: "att" + i, kind: "image",
    name: "a" + i + ".png", caption: "c" + i,
    mime: "image/png"}));
assert.deepStrictEqual(
  p.cleanMediaList(junk.concat([honest]))
    .map(a => a.id), ["honest1"]);
assert.deepStrictEqual(
  p.cleanMediaList(dup.concat([honest]))
    .map(a => a.id), ["dup1", "honest1"]);
assert.deepStrictEqual(
  p.cleanMediaList(many).map(a => a.id),
  many.slice(0, 10).map(a => a.id));
console.log("ok");
"""


class AttachCapHeal2Tests(unittest.TestCase):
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
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(
            r"function cleanMedia\(m\)\{.*?"
            r"function cleanMediaList\(raw\)\{.*?\}\n",
            CONSOLE, re.S)
        self.assertTrue(match)
        proc = subprocess.run(
            ["node", "-e", MEDIA_SCRIPT],
            input=json.dumps(match.group(0)),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)


if __name__ == "__main__":
    unittest.main()
