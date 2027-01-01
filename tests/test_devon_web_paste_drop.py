"""Devon web paste-and-drag attachments.

Before: files could only enter a web/console message through the
Attach picker — a screenshot on the clipboard or a file dragged
from the desktop had nowhere to land (and dropping it on the page
risked the browser navigating away to the file). After: paste and
drag-drop feed the same multi-attachment picks as the picker in
both UIs, with the same per-file remove, per-audio voice flag and
atomic server batch. Every pasted/dropped file is either attached
or refused in words naming it (empty, over 20 MB, over the
10-file count, over the 50 MB total) — never silently dropped.
Text paste/drop stays untouched: only a transfer carrying files
is intercepted.
"""
import base64
import json
import pathlib
import shutil
import subprocess
import unittest

from nomorals.social.chat.web import _CONSOLE_PAGE, _decode_attachments

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"

NODE_SCENARIO = r"""
const caps = {maxCount: 10, maxEach: 20000000, maxTotal: 50000000};
function f(name, type, size) { return {name, type, size}; }
const out = {};
// unnamed pasted screenshot gets a real name from its mime
let p = planPickedAdd(0, 0, [f("", "image/png", 1234)], "paste", caps);
out.pastedName = p.accept[0].name;
// clipboard "blob" name is replaced too
p = planPickedAdd(0, 0, [f("blob", "image/jpeg", 10)], "paste", caps);
out.blobName = p.accept[0].name;
// named dropped file keeps its name
p = planPickedAdd(0, 0, [f("report.pdf", "application/pdf", 10)],
  "drop", caps);
out.keptName = p.accept[0].name;
// empty, oversize and unreadable are refused naming the file,
// the good file in the same batch is still attached
p = planPickedAdd(0, 0, [
  f("empty.png", "image/png", 0),
  f("huge.mp4", "video/mp4", 20000001),
  f("good.png", "image/png", 100),
  {name: "weird.bin", type: "application/octet-stream"},
], "drop", caps);
out.mixedAccept = p.accept.map(a => a.name);
out.mixedRefused = p.refused;
// count cap: 9 already picked (+recording counted by caller),
// three pasted -> one in, two refused in words
p = planPickedAdd(9, 900, [
  f("a.png", "image/png", 10), f("b.png", "image/png", 10),
  f("c.png", "image/png", 10)], "paste", caps);
out.countAccept = p.accept.map(a => a.name);
out.countRefused = p.refused;
// total cap: existing bytes count against the batch
p = planPickedAdd(1, 45000000, [
  f("x.bin", "application/octet-stream", 4000000),
  f("y.bin", "application/octet-stream", 2000000)], "drop", caps);
out.totalAccept = p.accept.map(a => a.name);
out.totalRefused = p.refused;
console.log(JSON.stringify(out));
"""


def _plan_block(source):
    start = source.index("paste-drop:start")
    start = source.rindex("/*", 0, start)
    end = source.index("paste-drop:end")
    end = source.index("*/", end) + 2
    return source[start:end]


@unittest.skipUnless(shutil.which("node"), "node not available")
class PasteDropPlanTests(unittest.TestCase):
    def _run_plan(self, source):
        proc = subprocess.run(
            ["node", "-e", _plan_block(source) + NODE_SCENARIO],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr[:2000])
        return json.loads(proc.stdout)

    def _assert_plan(self, out):
        self.assertEqual(out["pastedName"], "pasted-file.png")
        self.assertEqual(out["blobName"], "pasted-file.jpg")
        self.assertEqual(out["keptName"], "report.pdf")
        self.assertEqual(out["mixedAccept"], ["good.png"])
        refused = " ".join(out["mixedRefused"])
        self.assertIn("empty.png is empty", refused)
        self.assertIn("huge.mp4 is over the 20 MB", refused)
        self.assertIn("weird.bin could not be read", refused)
        self.assertEqual(out["countAccept"], ["a.png"])
        self.assertEqual(len(out["countRefused"]), 2)
        self.assertIn("b.png was not attached — at most 10",
                      out["countRefused"][0])
        self.assertEqual(out["totalAccept"], ["x.bin"])
        self.assertIn("y.bin was not attached", out["totalRefused"][0])
        self.assertIn("50 MB total", out["totalRefused"][0])

    def test_vercel_plan_logic(self):
        self._assert_plan(self._run_plan(JS))

    def test_console_plan_logic(self):
        self._assert_plan(self._run_plan(_CONSOLE_PAGE))


class PasteDropWiringTests(unittest.TestCase):
    def test_vercel_ui_wiring(self):
        # paste intercepts only file-carrying clipboards, never
        # another field, so text paste stays normal
        self.assertIn('document.addEventListener("paste"', JS)
        self.assertIn("transferFiles(ev.clipboardData)", JS)
        self.assertIn("t.isContentEditable", JS)
        # drop on composer + drag highlight + window guard so a
        # stray drop cannot navigate the browser to the file
        self.assertIn('chatForm.addEventListener("drop"', JS)
        self.assertIn('chatForm.classList.add("drag-over")', JS)
        self.assertIn('window.addEventListener("drop"', JS)
        self.assertIn("Drop files on the message box", JS)
        self.assertIn("No file in that ", JS)
        # picker, paste and drop share one picks path
        self.assertIn('addPickedFiles(chatAttach.files, "selection")',
                      JS)
        self.assertIn('addPickedFiles(files, "paste")', JS)
        self.assertIn('addPickedFiles(files, "drop")', JS)
        self.assertIn("paste or drop", HTML)
        self.assertIn(".chat-form.drag-over", CSS)

    def test_console_page_wiring(self):
        self.assertIn('document.addEventListener("paste"', _CONSOLE_PAGE)
        self.assertIn("transferFiles(ev.clipboardData)", _CONSOLE_PAGE)
        self.assertIn('composerForm.addEventListener("drop"',
                      _CONSOLE_PAGE)
        self.assertIn('composerForm.classList.add("dragover")',
                      _CONSOLE_PAGE)
        self.assertIn('window.addEventListener("drop"', _CONSOLE_PAGE)
        self.assertIn("Drop files on the message box", _CONSOLE_PAGE)
        self.assertIn('addPickedFiles(attachInput.files,"selection")',
                      _CONSOLE_PAGE)
        self.assertIn('addPickedFiles(files,"paste")', _CONSOLE_PAGE)
        self.assertIn('addPickedFiles(files,"drop")', _CONSOLE_PAGE)
        self.assertIn("paste or drop", _CONSOLE_PAGE)

    def test_pasted_name_shape_decodes_server_side(self):
        # the generated pasted-file name rides the landed atomic
        # batch unchanged and decodes as an image attachment
        batch = _decode_attachments({"attachments": [{
            "name": "pasted-file.png", "mime": "image/png",
            "data_b64": base64.b64encode(PNG).decode()}]})
        self.assertEqual(len(batch), 1)
        body, name, mime, kind, voice = batch[0][0]
        self.assertEqual((name, mime, kind, voice),
                         ("pasted-file.png", "image/png", "image",
                          False))


if __name__ == "__main__":
    unittest.main()
