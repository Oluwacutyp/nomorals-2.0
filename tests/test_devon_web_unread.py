"""Devon web unread awareness: replies arriving while hidden or
scrolled up.

Before: neither web UI tracked unread replies — new Devon parts
always yanked the scroll to the bottom, the tab title never
changed, and there was no jump-to-new or notification option, so
a reply landing while you read history or another tab was easy
to miss and disruptive when it arrived.

After: both UIs keep a per-browser last-read seq in localStorage;
Devon entries past it (and past any clear floor) show an unread
count on a jump-to-new button and a tab-title badge, autoscroll
only happens when already near the bottom (or for your own
message), and browser notifications are opt-in via an explicit
toggle — permission requested only from that toggle, never
unasked, with honest denied/unsupported states and count-only
notification text. Deleted/own/seq-less entries never count, so
clears leave no fake badge.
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
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class UnreadLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* unread-awareness:start.*?"
            r"/\* unread-awareness:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure unread block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {unreadCount, unreadMaxSeq, unreadNearBottom," +
    " unreadViewing, unreadTitle, unreadJumpLabel," +
    " unreadNotifyDecision, unreadNotifyStatus};")();
  const entries = [
    {id: "e-1", seq: 5, role: "devon", text: "old"},
    {id: "e-2", seq: 6, role: "you", text: "mine"},
    {id: "e-3", seq: 7, role: "devon", text: "new one"},
    {id: "e-4", seq: 8, role: "devon", text: "gone",
     deleted: true},
    {id: "e-5", seq: 9, role: "devon", text: "new two"},
    {role: "devon", text: "seq-less local note"},
    {id: "e-6", seq: "10", role: "devon", text: "forged seq"},
    "garbage", null,
  ];
  return {
    countFrom5: f.unreadCount(entries, 5, 0),
    countFloor7: f.unreadCount(entries, 5, 7),
    countReadAll: f.unreadCount(entries, 9, 0),
    countGarbage: f.unreadCount("nope", "x", null),
    maxSeq: f.unreadMaxSeq(entries, 0),
    maxSeqFloor: f.unreadMaxSeq([], 42),
    nearExact: f.unreadNearBottom(900, 100, 1000),
    nearSlack: f.unreadNearBottom(830, 100, 1000),
    farUp: f.unreadNearBottom(0, 100, 1000),
    shortLog: f.unreadNearBottom(0, 500, 300),
    viewing: f.unreadViewing(false, true),
    hidden: f.unreadViewing(true, true),
    scrolled: f.unreadViewing(false, false),
    title0: f.unreadTitle("Devon — Web", 0),
    title3: f.unreadTitle("Devon — Web", 3),
    titleBig: f.unreadTitle("Devon — Web", 250),
    jump1: f.unreadJumpLabel(1),
    jump4: f.unreadJumpLabel(4),
    notifyShow: f.unreadNotifyDecision(
      true, true, "granted", true, 2),
    notifyVisible: f.unreadNotifyDecision(
      true, true, "granted", false, 2),
    notifyOff: f.unreadNotifyDecision(
      false, true, "granted", true, 2),
    notifyZero: f.unreadNotifyDecision(
      true, true, "granted", true, 0),
    notifyDenied: f.unreadNotifyDecision(
      true, true, "denied", true, 2),
    notifyAsk: f.unreadNotifyDecision(
      true, true, "default", true, 2),
    notifyUnsupported: f.unreadNotifyDecision(
      true, false, "unsupported", true, 2),
    statusUnsupported: f.unreadNotifyStatus(
      false, false, "unsupported"),
    statusDenied: f.unreadNotifyStatus(true, true, "denied"),
    statusOn: f.unreadNotifyStatus(true, true, "granted"),
    statusOff: f.unreadNotifyStatus(false, true, "default"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["countFrom5"], 2)   # seq 7 + 9 only
        self.assertEqual(r["countFloor7"], 1)  # clear floor wins
        self.assertEqual(r["countReadAll"], 0)
        self.assertEqual(r["countGarbage"], 0)
        self.assertEqual(r["maxSeq"], 9)
        self.assertEqual(r["maxSeqFloor"], 42)
        self.assertTrue(r["nearExact"])
        self.assertTrue(r["nearSlack"])
        self.assertFalse(r["farUp"])
        self.assertTrue(r["shortLog"])
        self.assertTrue(r["viewing"])
        self.assertFalse(r["hidden"])
        self.assertFalse(r["scrolled"])
        self.assertEqual(r["title0"], "Devon — Web")
        self.assertEqual(r["title3"], "(3) Devon — Web")
        self.assertEqual(r["titleBig"], "(99+) Devon — Web")
        self.assertIn("1 new message", r["jump1"])
        self.assertIn("4 new messages", r["jump4"])
        self.assertEqual(r["notifyShow"], "show")
        self.assertEqual(r["notifyVisible"], "visible")
        self.assertEqual(r["notifyOff"], "off")
        self.assertEqual(r["notifyZero"], "off")
        self.assertEqual(r["notifyDenied"], "denied")
        self.assertEqual(r["notifyAsk"], "ask")
        self.assertEqual(r["notifyUnsupported"], "unsupported")
        self.assertIn("not supported", r["statusUnsupported"])
        self.assertIn("blocked", r["statusDenied"])
        self.assertIn("On", r["statusOn"])
        self.assertIn("Off", r["statusOff"])

    def test_wiring_both_uis(self):
        # Vercel UI: jump button, notify toggle, persisted keys,
        # permission requested only from explicit taps
        # (the toggle handler and the Allow button).
        for needle in ('id="chat-jump-new"', 'id="chat-notify"',
                       'id="chat-notify-status"',
                       'id="chat-notify-allow"'):
            self.assertIn(needle, HTML)
        self.assertIn(".chat-jump-new", CSS)
        for needle in ("devon.web.chat.readseq",
                       "devon.web.chat.notify",
                       "function refreshUnread",
                       "function jumpToNew",
                       "function wireUnread",
                       "visibilitychange",
                       "document.title = unreadTitle",
                       "new Notification"):
            self.assertIn(needle, JS)
        self.assertEqual(JS.count("Notification.requestPermission"),
                         2)
        # Autoscroll is guarded, never unconditional in chatAdd.
        self.assertIn("if (wasNearAdd || role === \"user\")", JS)
        self.assertIn("refreshUnread(true)", JS)
        # Console page twin.
        for needle in ('id="jumpnew"', 'id="notify"',
                       'id="notifystatus"', 'id="notifyallow"',
                       "devon.console.chat.readseq",
                       "devon.console.chat.notify",
                       "function refreshUnread",
                       "function jumpToNew",
                       "function wireUnread",
                       "visibilitychange",
                       "document.title=unreadTitle",
                       "new Notification"):
            self.assertIn(needle, CONSOLE)
        self.assertEqual(
            CONSOLE.count("Notification.requestPermission"), 2)
        self.assertIn('if(wasNearText||e.role==="you")', CONSOLE)
        # Notification text is count-only, never message words.
        for source in (JS, CONSOLE):
            self.assertNotIn("body: part", source)
            self.assertNotIn("body:text", source)
            self.assertNotIn("body: text", source)

    def test_console_script_parses(self):
        match = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
