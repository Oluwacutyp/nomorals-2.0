"""Devon web home overview.

Before: pending, marks, activity, attachments,
conversation and content each had their own
button and count; nothing answered "what needs
attention, what is marked, what happened today
and what is in this conversation" in one place.

After: both UIs gain a Home overview tying the
existing overviews together — one card per
overview with its count, detail and stated scope,
an attention count on the toggle, search with
scope filter, and per-card Open jumping to that
overview. Cards build only from the existing
builders' counts: no message words, previews,
descriptors or credentials are copied, and the
next pending item is named by kind and time
only. Panel counts overlap and are never added
into a grand total. Identical pure logic both
UIs; textContent-only; no server change.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class HomeOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "home-overview"),
                  _extract(web_mod._CONSOLE_PAGE,
                           "home-overview")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const parts = {
  pending: {total: 999,
    counts: {scheduled: 2, reminder: 1, queued: 1,
      undelivered: 1},
    synced: 999, browser: 999, overdue: 1,
    next: {kind: "reminder", when: "tomorrow 9am",
      preview: "SECRETNEXTWORDS",
      token: "SMUGGLEDTOKEN"}},
  marks: {total: 999,
    counts: {saved: 2, pinned: 1, reaction: 3},
    distinct: 4, retained: 5, outside: 1},
  activity: {total: 999, queued: 1, undelivered: 1,
    buckets: {today: {total: 3, you: 1, devon: 2},
      yesterday: {total: 2, you: 1, devon: 1},
      earlier: {total: 4}, future: {total: 0},
      notime: {total: 1}}},
  attachments: {total: 999,
    counts: {image: 2, audio: 2, video: 1,
      document: 1},
    voice: 1, messages: 5, queued: 1,
    undelivered: 0},
  conversation: {total: 999,
    counts: {thread: 1, quoted: 2, edited: 1,
      deleted: 1},
    threadMessages: 3, partialThreads: 1},
  content: {total: 999,
    counts: {link: 3, code: 2, media: 3},
    distinctLinks: 2, distinctMessages: 3,
    codeLines: 5}
};
const forged = {
  pending: {counts: {scheduled: -2, reminder: "9",
      queued: 1e12, undelivered: null},
    overdue: 50,
    next: {kind: "bogus", when: "SECRETWHEN",
      preview: "SECRETPREVIEW"}},
  marks: {counts: {saved: "x", pinned: -1,
      reaction: 2}, distinct: 99, retained: 99,
    outside: 99},
  activity: {buckets: {today: {total: "3"}}},
  attachments: {counts: {image: 1}, voice: 9,
    messages: 99},
  conversation: {counts: {thread: 1},
    threadMessages: -3},
  content: {counts: {link: 1}, distinctLinks: 99,
    distinctMessages: 99, codeLines: "x"}
};
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildHomeOverview," +
    " homeOverviewLines, homeCardLabel," +
    " homeScopeFilter};")();
  const all = fns.buildHomeOverview(parts, "", "all");
  const attention = fns.buildHomeOverview(
    parts, "", "attention");
  const synced = fns.buildHomeOverview(
    parts, "", "synced");
  const retained = fns.buildHomeOverview(
    parts, "", "retained");
  const browser = fns.buildHomeOverview(
    parts, "", "browser");
  const search = fns.buildHomeOverview(
    parts, "voice", "all");
  const none = fns.buildHomeOverview(
    parts, "nomatchzz", "all");
  const junk = fns.buildHomeOverview(
    parts, "", "bogus");
  const empty = fns.buildHomeOverview({}, "", "all");
  const bad = fns.buildHomeOverview(forged, "", "all");
  const nul = fns.buildHomeOverview(null, "", "all");
  return {all: all, attention: attention,
    synced: synced, retained: retained,
    browser: browser, search: search, none: none,
    junk: junk, empty: empty, bad: bad, nul: nul,
    lines: fns.homeOverviewLines(all),
    noneLines: fns.homeOverviewLines(none),
    emptyLines: fns.homeOverviewLines(empty),
    labels: all.items.map(fns.homeCardLabel)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["all"]["attention"], 3)
        self.assertEqual(
            [c["key"] for c in r["all"]["items"]],
            ["pending", "marks", "activity",
             "attachments", "conversation", "content"])
        self.assertEqual(
            [c["count"] for c in r["all"]["items"]],
            [5, 6, 3, 6, 5, 8])
        self.assertEqual(
            [c["key"] for c in r["attention"]["items"]],
            ["pending"])
        self.assertEqual(
            [c["key"] for c in r["synced"]["items"]],
            ["pending", "marks"])
        self.assertEqual(
            [c["key"] for c in r["retained"]["items"]],
            ["activity", "attachments",
             "conversation", "content"])
        self.assertEqual(
            [c["key"] for c in r["browser"]["items"]],
            ["pending"])
        self.assertEqual(
            [c["key"] for c in r["search"]["items"]],
            ["attachments"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["scope"], "all")
        self.assertEqual(len(r["junk"]["items"]), 6)
        self.assertEqual(r["empty"]["attention"], 0)
        self.assertEqual(
            [c["count"] for c in r["empty"]["items"]],
            [0, 0, 0, 0, 0, 0])
        self.assertEqual(r["nul"]["attention"], 0)
        # Forged counts are sanitised and capped:
        # queued 1e12 caps at 1000000, overdue caps
        # at timed items (0), distinct/retained cap
        # at the marks total, voice caps at audio.
        bad = {c["key"]: c for c in r["bad"]["items"]}
        self.assertEqual(bad["pending"]["count"],
                         1000000)
        self.assertEqual(r["bad"]["attention"], 1000000)
        self.assertEqual(bad["marks"]["count"], 2)
        self.assertIn("across 2 distinct",
                      bad["marks"]["detail"])
        self.assertIn("2 in this window, 2 outside",
                      bad["marks"]["detail"])
        self.assertEqual(bad["activity"]["count"], 0)
        self.assertIn("including 0 voice",
                      bad["attachments"]["detail"])
        self.assertIn("across 1 message(s)",
                      bad["attachments"]["detail"])
        self.assertIn("1 distinct",
                      bad["content"]["detail"])
        blob = json.dumps(r)
        for secret in ("SECRETNEXTWORDS",
                       "SMUGGLEDTOKEN", "SECRETWHEN",
                       "SECRETPREVIEW", "999"):
            self.assertNotIn(secret, blob)
        lines = "\n".join(r["lines"])
        self.assertIn("3 item(s) need attention", lines)
        self.assertIn("never added into a grand total",
                      lines)
        self.assertIn("No home card matches",
                      "\n".join(r["noneLines"]))
        self.assertIn("nothing needs attention",
                      "\n".join(r["emptyLines"]))
        labels = "\n".join(r["labels"])
        self.assertIn("Pending (5)", labels)
        self.assertIn("next reminder tomorrow 9am",
                      labels)
        self.assertIn("held by Devon and synced",
                      labels)
        self.assertIn("Marks (6)", labels)
        self.assertIn("Activity (3)", labels)
        self.assertIn("3 today (1 yours, 2 Devon's)",
                      labels)
        self.assertIn("Attachments (6)", labels)
        self.assertIn("including 1 voice", labels)
        self.assertIn("Conversation (5)", labels)
        self.assertIn("Content (8)", labels)


class HomeOverviewWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-home-toggle"',
                'id="chat-home-bar"',
                'id="chat-home-head"',
                'id="chat-home-search"',
                'id="chat-home-scope"',
                'id="chat-home-list"',
                'id="chat-home-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderHomeOverview",
                       "buildHomeOverview(homeParts()",
                       "homeOverviewLines(ov)",
                       "homeCardLabel(card)",
                       "homeCardAction(c)",
                       '"Open "',
                       "chatPendingOpen = true",
                       "chatMarksOpen = true",
                       "chatActivityOpen = true",
                       "chatAttachmentsOpen = true",
                       "chatConversationOpen = true",
                       "chatContentOpen = true",
                       "attention)\""):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="hometoggle"',
                       'id="homebar"',
                       'id="homehead"',
                       'id="homesearch"',
                       'id="homescope"',
                       'id="homelist"',
                       'id="homeclose"',
                       "renderHomeOverview",
                       "buildHomeOverview(homeParts()",
                       "homeOverviewLines(ov)",
                       "homeCardLabel(card)",
                       "homeCardAction(c)",
                       '"Open "+card.title',
                       "pendingOpen=true",
                       "marksOpen=true",
                       "activityOpen=true",
                       "attachmentsOpen=true",
                       "conversationOpen=true",
                       "contentOpen=true"):
            self.assertIn(needle, page)
        self.assertNotIn('homelist").innerHTML', page)
        self.assertNotIn(
            'chat-home-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
