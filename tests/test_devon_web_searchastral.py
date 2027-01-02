"""Devon web search-query astral cap.

Before: every search query copy capped the
query with slice(0, 200) in UTF-16 units and
nothing stripped a split surrogate pair. A
query of 199 letters plus an emoji kept only
the emoji's high surrogate: the deep-link
segment then threw URIError in
encodeURIComponent (the copied search link /
hash update died), and the transcript and
panel filters searched for a lone surrogate
that no message text contains, so the match
the owner typed for never showed.

After: every query copy (deep-link,
transcript, scheduled/pins/saved/reminders/
threads/reactions/links/code panels) drops
the split high surrogate at the cap, like
the caption/text caps already did. A whole
emoji inside the cap and honest short
queries stand. Landed not live.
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

EMOJI = "\U0001F600"
# 199 letters + emoji: slice(0, 200) keeps the
# high surrogate only.
SPLIT = "a" * 199 + EMOJI + "tail"
# 198 letters + emoji fits whole in 200 units.
WHOLE = "b" * 198 + EMOJI


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class SearchAstralTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_deeplink_query_never_throws(self):
        blocks = [_extract(source, "search-deeplink")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const split = %s, whole = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {clean: searchDeepLinkCleanQuery," +
    " segment: searchDeepLinkSegment," +
    " parse: searchDeepLinkParse};")();
  const seg = p.segment(split, null);
  return {
    cleanSplit: p.clean(split),
    seg: seg,
    roundTrip: p.parse("#/chat" + seg).query,
    cleanWhole: p.clean(whole),
    cleanShort: p.clean("  hello " + %s + " ")
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(SPLIT), json.dumps(WHOLE),
       json.dumps(EMOJI))
        for ui in self._run(script, blocks):
            self.assertEqual(ui["cleanSplit"],
                             "a" * 199)
            self.assertEqual(
                ui["seg"],
                "/search/" + "a" * 199)
            self.assertEqual(ui["roundTrip"],
                             "a" * 199)
            self.assertEqual(ui["cleanWhole"], WHOLE)
            self.assertEqual(ui["cleanShort"],
                             "hello " + EMOJI)

    def test_transcript_search_matches(self):
        blocks = [_extract(source,
                           "transcript-search")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const split = %s, whole = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {q: searchQuery," +
    " find: findTranscriptMatches};")();
  const entries = [
    {id: "t-1", role: "you",
     text: "a".repeat(199) + %s + "tail"},
    {id: "t-2", role: "you",
     text: "b".repeat(198) + %s}];
  return {
    qSplit: p.q(split),
    hitsSplit: p.find(entries, split)
      .map(function (h) { return h.id; }),
    qWhole: p.q(whole),
    hitsWhole: p.find(entries, whole)
      .map(function (h) { return h.id; })
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(SPLIT), json.dumps(WHOLE),
       json.dumps(EMOJI), json.dumps(EMOJI))
        for ui in self._run(script, blocks):
            self.assertEqual(ui["qSplit"], "a" * 199)
            self.assertEqual(ui["hitsSplit"], ["t-1"])
            self.assertEqual(ui["qWhole"], WHOLE)
            self.assertEqual(ui["hitsWhole"], ["t-2"])

    def test_no_unguarded_query_cap_remains(self):
        # The panel filter copies share the exact
        # query-cap shape; none may keep it
        # without the surrogate strip.
        shape = ('? "" : query).trim()'
                 '.toLowerCase().slice(0, 200);')
        for source in (JS, CONSOLE):
            self.assertFalse(shape in source)
            # capmodifier: query caps ride the
            # cluster-drop IIFE, guard replaces
            # still chained after it.
            self.assertEqual(
                source.count(
                    '.toLowerCase())'
                    '.replace(/[\\uD800-\\uDBFF'
                    '\\u200D]+$/, "")'
                    '.replace(/(^|[^\\uDDE6-\\uDDFF])'
                    '((?:\\uD83C[\\uDDE6-\\uDDFF]'
                    '\\uD83C[\\uDDE6-\\uDDFF])*)'
                    '\\uD83C[\\uDDE6-\\uDDFF]$/'
                    ', "$1$2");'),
                13)


if __name__ == "__main__":
    unittest.main()
