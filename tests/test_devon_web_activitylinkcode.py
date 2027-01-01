"""Devon web activity/link/code origin-device naming.

Before: sent/edited/deleted/saved/pinned/scheduled/
reaction/draft/quoted/thread/attachment rows named
their origin device, but Activity overview rows,
Links panel rows, Code panel rows and Content
link/code rows were anonymous - they never composed
the entry's sending tag, and their searches could
not find a row by device name. After: both UIs
compose the owner-chosen label already synced with
presence for owner entries only; claimed names never
ride (only the random tag already on the entry is
read), junk tags/labels name none, Devon/deleted/
queued/undelivered rows name none, legacy rows read
as before. Landed not live.
"""
import json
import pathlib
import re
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


class ActivityLinkCodeNameTests(unittest.TestCase):
    def test_pure_rows_both_uis(self):
        markers = ("activity-overview", "links-panel",
                   "code-panel", "content-overview")
        for marker in markers:
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("timestamps", "reply-quote",
                 "placevisibility",
                 "transcript-export", "rich-render",
                 "links-panel", "code-render",
                 "code-panel", "media-gallery",
                 "activity-overview",
                 "content-overview")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m)
                      for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {a: buildActivityOverview," +
    " al: activityRowLabel, l: buildLinksPanel," +
    " ll: linkItemLabel, c: buildCodePanel," +
    " cl: codeItemLabel, o: buildContentOverview};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const body = function (word) {
    return word + " https://example.com/" + word +
      "\n```js\nvar " + word + " = 1;\n```";
  };
  const entries = [
    {id: "e1", role: "you", text: body("alpha"),
     ts: now, seq: 1,
     sent_device: "phone-tag-1",
     name: "Claimed Name"},
    {id: "e2", role: "devon", text: body("bravo"),
     ts: now, seq: 2,
     sent_device: "phone-tag-1"},
    {id: "e3", role: "you", text: body("legacy"),
     ts: now, seq: 3},
    {id: "e4", role: "you", text: body("junk"),
     ts: now, seq: 4,
     sent_device: "me@secretplace.example"},
    {id: "e5", role: "you", text: body("junklabel"),
     ts: now, seq: 5,
     sent_device: "tablet-tag-3"},
    {id: "e6", role: "you", text: body("gone"),
     ts: now, seq: 6, deleted: true,
     sent_device: "phone-tag-1"},
    {id: "e7", role: "you", text: body("queued"),
     ts: now, seq: 7, queued: true,
     sent_device: "phone-tag-1"},
    {id: "e8", role: "you", text: body("failed"),
     ts: now, seq: 8, undelivered: true,
     sent_device: "phone-tag-1"}];
  const act = function (q) {
    return p.a(entries, 0, "UTC", now, q,
      "all", "all", presence);
  };
  const byWord = function (items, word) {
    return items.filter(function (i) {
      return JSON.stringify(i).indexOf(word) >= 0;
    })[0];
  };
  return {
    activity: p.al(act("").items[0]),
    activitySearch: act("my phone").items.length,
    activityLatest: act("").latest.you.deviceName,
    link: p.ll(p.l(entries, 0, "", "UTC",
      presence).items[0]),
    linkSearch: p.l(entries, 0, "my phone", "UTC",
      presence).items.length,
    code: p.cl(p.c(entries, 0, "", "UTC",
      presence).items[0]),
    codeSearch: p.c(entries, 0, "my phone", "UTC",
      presence).items.length,
    contentLink: p.o(entries, 0, "my phone",
      "link", "UTC", presence).items.length,
    contentCode: p.o(entries, 0, "my phone",
      "code", "UTC", presence).items.length,
    content: p.o(entries, 0, "", "all", "UTC",
      presence).items.map(function (r) {
        return r.preview;
      }),
    devonLink: p.ll(byWord(
      p.l(entries, 0, "", "UTC", presence).items,
      "bravo")),
    legacyLink: p.ll(byWord(
      p.l(entries, 0, "", "UTC", presence).items,
      "legacy")),
    junkCode: p.cl(byWord(
      p.c(entries, 0, "", "UTC", presence).items,
      "junk")),
    junkLabelAct: p.al(byWord(act("").items,
      "junklabel")),
    queuedLink: p.ll(byWord(
      p.l(entries, 0, "", "UTC", presence).items,
      "queued")),
    failedCode: p.cl(byWord(
      p.c(entries, 0, "", "UTC", presence).items,
      "failed")),
    totals: [act("").total,
      p.l(entries, 0, "", "UTC", presence).total,
      p.c(entries, 0, "", "UTC", presence).total]
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretplace", json.dumps(web))
        self.assertNotIn("Claimed", json.dumps(web))
        self.assertIn("from you (sent on My Phone)",
                      web["activity"])
        self.assertIn("from You (sent on My Phone)",
                      web["link"])
        self.assertIn("from You (sent on My Phone)",
                      web["code"])
        for key in ("activitySearch", "linkSearch",
                    "codeSearch", "contentLink",
                    "contentCode"):
            self.assertEqual(web[key], 1, key)
        self.assertEqual(web["activityLatest"], "")
        named = [x for x in web["content"]
                 if "sent on My Phone" in x]
        self.assertEqual(len(named), 2)
        for key in ("devonLink", "legacyLink",
                    "junkCode", "junkLabelAct",
                    "queuedLink", "failedCode"):
            self.assertNotIn("sent on", web[key], key)
        self.assertEqual(web["totals"], [6, 7, 7])

    def test_wiring_both_uis(self):
        self.assertIn(
            'search?search.value:"",tzName,'
            "presenceSynced)", CONSOLE)
        self.assertIn(
            'sender?sender.value:"all",\n'
            "presenceSynced)", CONSOLE)
        self.assertIn(
            '(row.deviceName?" (sent on "'
            '+row.deviceName+")":"")', CONSOLE)
        self.assertIn(
            'search ? search.value : "", chatTimezone,\n'
            "      presenceSynced)", JS)
        self.assertIn(
            'sender ? sender.value : "all", '
            "presenceSynced)", JS)
        self.assertIn(
            '" (sent on " + row.deviceName + ")"', JS)


if __name__ == "__main__":
    unittest.main()
